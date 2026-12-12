"""
Pasarela del baston inteligente: el portatil hace de "movil".

  M5 (baston) --BLE--> pasarela --HTTP--> ThingsBoard
  M5 (baston) <--BLE-- pasarela <--RPC (long polling HTTP)-- ThingsBoard

Hace lo que en el diseno hace la app del movil:
  - Recibe por BLE los eventos del baston (choque, caida, aviso de via, ayuda).
  - Les anade la ubicacion (simulada: un paseo por 4 sitios del centro de Murcia), la zona,
    un usuario anonimo y un identificador de evento.
  - Avisa al familiar (SMS simulado en la consola) si una caida no se cancela o
    si se pide ayuda. La peticion de ayuda no se envia a la nube.
  - Envia choques, caidas y avisos de via a ThingsBoard con un POST HTTP. Si no
    hay conexion, los guarda en una cola en disco (maximo MAX_COLA) y los
    reintenta en orden, con su hora original (ts). Si ThingsBoard recibiera un
    evento y se perdiera su confirmacion, ese evento podria llegar repetido.
  - No cuenta nada por zona: los usuarios distintos de cada zona los cuenta
    ThingsBoard (rule chain "Zonas"), que recibe los eventos de todos los usuarios.
  - "Botones de la app": por teclado se puede escribir PITA,1 / PITA,0 / UMB,60.
  - Atiende tambien los RPC del dashboard ("buscar_baston" y "set_umbral") y se
    los pasa al baston por BLE.

Modos (para ir montandolo por pasos):
  python pasarela.py --sin-tb     solo BLE: imprime los eventos del M5 (paso 2)
  python pasarela.py --sin-ble    solo HTTP: escribes los mensajes a mano (paso 3)
  python pasarela.py              todo junto (paso 4)

El token del dispositivo de ThingsBoard se lee de la variable de entorno
TB_TOKEN o del archivo token.txt junto a este script (no se sube a git).
"""
import argparse
import asyncio
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

# --------------------------------------------------------------------------
# Configuracion
# --------------------------------------------------------------------------
TB_HOST = os.environ.get('TB_HOST', 'https://eu.thingsboard.cloud')
NOMBRE_BLE = 'Baston-JJ'
UUID_EVENTOS = 'BA570001-1234-5678-9ABC-0123456789AB'
UUID_ORDENES = 'BA570002-1234-5678-9ABC-0123456789AB'
USUARIO = 'u-jj01'                 # identificador anonimo de la persona
CONTACTO_EMERGENCIA = 'familiar (+34 600 000 000)'   # en el diseno, guardado solo en el movil
CARPETA = Path(__file__).resolve().parent
ARCHIVO_COLA = CARPETA / 'cola_eventos.json'
ARCHIVO_TOKEN = CARPETA / 'token.txt'

TAM_ZONA_GRADOS = 0.001            # cuadricula de ~110 m x 90 m en Murcia
SEGUNDOS_POR_PUNTO = 15            # la persona avanza un punto de la ruta cada 15 s
TIMEOUT_RPC_MS = 20000
PERIODO_REINTENTO_S = 15
MAX_COLA = 500                     # eventos pendientes en disco; si hay mas, se descarta el mas antiguo
UMBRAL_MIN_CM, UMBRAL_MAX_CM = 20, 200    # rango que acepta el baston (igual que en el M5)
UMBRAL_DEFECTO_CM = 100

# Recorrido simulado de la persona: 4 sitios del casco antiguo de Murcia, separados entre
# 400 y 900 m. En cada uno da un paseo corto (un minuto) y luego va al siguiente (en
# tranvia, por ejemplo); al llegar al ultimo vuelve por el mismo orden. Cada sitio es el
# centro de una celda de la cuadricula y su paseo no sale de ella: asi los eventos del
# baston real caen siempre en las mismas 4 zonas que usa el simulador de usuarios. El plan
# gratuito de ThingsBoard permite 5 assets y cada zona es uno, asi que nunca se pasa del limite.
SITIOS = [
    ('Plaza Circular', 37.992, -1.131),
    ('Campus de La Merced', 37.989, -1.128),
    ('Plaza de las Flores', 37.986, -1.133),
    ('Catedral', 37.984, -1.129),
]
# Paseo por cada sitio: desplazamientos (lat, lon) desde su centro, unos 70 m en total.
# La celda mide 0.001 grados, asi que hay que quedarse a menos de 0.0005 del centro.
PASEO = [(-0.0003, -0.0002), (-0.0001, 0.0001), (0.0001, -0.0001), (0.0003, 0.0002)]

TIPOS = {
    'CH': 'choque',
    'CA': 'caida',
    'AV': 'aviso_via',
    'AY': 'ayuda',
}
RESULTADOS_CAIDA = {'C': 'cancelada', 'F': 'aviso_familiar'}


# --------------------------------------------------------------------------
# Ubicacion y zonas
# --------------------------------------------------------------------------
def recorrido(sitios=SITIOS, paseo=PASEO):
    """Puntos del recorrido: el paseo de cada sitio, uno detras de otro."""
    return [(round(lat + dlat, 6), round(lon + dlon, 6))
            for _, lat, lon in sitios for dlat, dlon in paseo]


def sitio_de(lat, lon, sitios=SITIOS):
    """Nombre del sitio cuya celda contiene el punto, o '' si no es ninguno."""
    zona = zona_de(lat, lon)
    for nombre, la, lo in sitios:
        if zona_de(la, lo) == zona:
            return nombre
    return ''


class Ruta:
    """Posicion simulada que avanza con el tiempo (ida y vuelta)."""

    def __init__(self, sitios=SITIOS, segundos_por_punto=SEGUNDOS_POR_PUNTO, inicio=None):
        self.ruta = recorrido(sitios)
        self.segundos_por_punto = segundos_por_punto
        self.inicio = time.time() if inicio is None else inicio

    def posicion(self, instante=None):
        instante = time.time() if instante is None else instante
        paso = int((instante - self.inicio) // self.segundos_por_punto)
        ciclo = 2 * (len(self.ruta) - 1)
        i = paso % ciclo if ciclo else 0
        if i >= len(self.ruta):
            i = ciclo - i
        return self.ruta[i]


def zona_de(lat, lon, tam=TAM_ZONA_GRADOS):
    """Celda de la cuadricula que contiene el punto, como texto 'lat,lon' de su centro.

    ThingsBoard usa este texto para crear o buscar el asset de la zona ("Zona <texto>").
    """
    fila = int(round(lat / tam))
    col = int(round((lon + 180) / tam))
    return '{:.3f},{:.3f}'.format(fila * tam, col * tam - 180)


# --------------------------------------------------------------------------
# Mensajes del baston
# --------------------------------------------------------------------------
def parsear_mensaje(texto):
    """'CH,7,0,3.1,25' -> dict con el evento, o None si el mensaje no es valido."""
    partes = texto.strip().split(',')
    if len(partes) < 3 or partes[0] not in TIPOS:
        return None
    try:
        seq = int(partes[1])
        edad_s = int(partes[2])
    except ValueError:
        return None
    evento = {'tipo': TIPOS[partes[0]], 'seq': seq, 'edad_s': edad_s}
    extra = partes[3:]
    try:
        if partes[0] == 'CH':
            evento['intensidad_g'] = float(extra[0])
            evento['distancia_cm'] = int(float(extra[1]))
        elif partes[0] == 'CA':
            evento['resultado'] = RESULTADOS_CAIDA[extra[0]]
    except (IndexError, ValueError, KeyError):
        return None
    return evento


def construir_telemetria(evento, ruta, usuario=USUARIO, ahora_ms=None):
    """Evento del baston -> mensaje de telemetria de ThingsBoard ({ts, values})."""
    ahora_ms = int(time.time() * 1000) if ahora_ms is None else ahora_ms
    ts = ahora_ms - evento['edad_s'] * 1000
    lat, lon = ruta.posicion(ts / 1000)
    valores = {
        'evento': evento['tipo'],
        'usuario': usuario,
        'id_evento': '{}-{}-{}'.format(usuario, evento['seq'], ts),
        'latitude': lat,
        'longitude': lon,
        'zona': zona_de(lat, lon),
    }
    for clave in ('intensidad_g', 'distancia_cm', 'resultado'):
        if clave in evento:
            valores[clave] = evento[clave]
    return {'ts': ts, 'values': valores}


# --------------------------------------------------------------------------
# Cola persistente
# --------------------------------------------------------------------------
class Cola:
    """Eventos pendientes de enviar, guardados en disco por si se corta la red.

    Guarda como mucho `maximo` eventos: si se llena, descarta el mas antiguo.
    """

    def __init__(self, archivo=ARCHIVO_COLA, maximo=MAX_COLA):
        self.archivo = Path(archivo)
        self.maximo = maximo
        self.items = []
        if self.archivo.exists():
            try:
                self.items = json.loads(self.archivo.read_text(encoding='utf-8'))
            except (ValueError, OSError):
                self.items = []

    def _guardar(self):
        # Escritura atomica: archivo temporal en la misma carpeta y os.replace
        temporal = self.archivo.with_name(self.archivo.name + '.tmp')
        temporal.write_text(json.dumps(self.items), encoding='utf-8')
        os.replace(temporal, self.archivo)

    def anadir(self, telemetria):
        self.items.append(telemetria)
        if len(self.items) > self.maximo:
            del self.items[:len(self.items) - self.maximo]
            print('[COLA] Llena: se descartan los eventos mas antiguos')
        self._guardar()

    def vaciar(self, enviar):
        """Envia en orden; para en el primer fallo. Devuelve cuantos se enviaron."""
        enviados = 0
        while self.items:
            if not enviar(self.items[0]):
                break
            self.items.pop(0)
            enviados += 1
            self._guardar()
        return enviados


# --------------------------------------------------------------------------
# ThingsBoard (API HTTP de dispositivos)
# --------------------------------------------------------------------------
class ClienteThingsBoard:
    def __init__(self, token, host=TB_HOST):
        self.base = '{}/api/v1/{}'.format(host.rstrip('/'), token)

    def _peticion(self, metodo, ruta, datos=None, timeout=10):
        cuerpo = None if datos is None else json.dumps(datos).encode()
        req = urllib.request.Request(self.base + ruta, data=cuerpo, method=metodo,
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode()

    def enviar_telemetria(self, telemetria):
        try:
            estado, _ = self._peticion('POST', '/telemetry', telemetria)
            return 200 <= estado < 300
        except (urllib.error.URLError, OSError) as e:
            print('[TB] No se pudo enviar:', e)
            return False

    def enviar_atributos(self, atributos):
        try:
            self._peticion('POST', '/attributes', atributos)
            return True
        except (urllib.error.URLError, OSError) as e:
            print('[TB] No se pudieron enviar atributos:', e)
            return False

    def esperar_rpc(self, timeout_ms=TIMEOUT_RPC_MS):
        """Long polling: espera una orden del dashboard. None si no llega ninguna."""
        try:
            estado, cuerpo = self._peticion('GET', '/rpc?timeout={}'.format(timeout_ms),
                                            timeout=timeout_ms / 1000 + 10)
        except urllib.error.HTTPError as e:
            if e.code == 408:          # se agoto el tiempo sin ordenes
                return None
            raise
        if estado != 200 or not cuerpo.strip():
            return None
        return json.loads(cuerpo)

    def responder_rpc(self, id_rpc, resultado):
        try:
            self._peticion('POST', '/rpc/{}'.format(id_rpc), resultado)
        except (urllib.error.URLError, OSError) as e:
            print('[TB] No se pudo responder al RPC:', e)


def leer_token():
    token = os.environ.get('TB_TOKEN')
    if not token and ARCHIVO_TOKEN.exists():
        token = ARCHIVO_TOKEN.read_text(encoding='utf-8').strip()
    return token


def orden_para_rpc(rpc):
    """RPC del dashboard -> orden BLE para el baston (o None si no se reconoce)."""
    metodo = rpc.get('method')
    params = rpc.get('params')
    if metodo == 'buscar_baston':
        if isinstance(params, dict):
            params = params.get('activar', True)
        if isinstance(params, str):
            params = params.strip().lower() in ('1', 'true', 'on', 'si')
        activar = True if params is None else bool(params)
        return 'PITA,{}'.format(1 if activar else 0)
    if metodo == 'set_umbral':
        if isinstance(params, dict):
            params = params.get('cm')
        try:
            cm = int(float(params))
        except (TypeError, ValueError):
            return None
        if UMBRAL_MIN_CM <= cm <= UMBRAL_MAX_CM:
            return 'UMB,{}'.format(cm)
    return None


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
class Pasarela:
    def __init__(self, tb, ruta, cola, usuario=USUARIO):
        self.tb = tb
        self.ruta = ruta
        self.cola = cola
        self.usuario = usuario
        self.escribir_ble = None        # funcion async(texto) cuando hay baston conectado
        self.candado = threading.Lock()  # los eventos llegan desde varios hilos
        # Ultimo umbral (cm) mandado al baston desde esta pasarela, por teclado o por el
        # dashboard. Vale 100 hasta que se manda uno: el M5 recuerda el suyo aunque se
        # apague, pero no se lo dice a la pasarela.
        self.umbral = UMBRAL_DEFECTO_CM
        self.sms_enviados = []           # avisos al familiar simulados

    def procesar(self, texto):
        with self.candado:
            return self._procesar(texto)

    def _procesar(self, texto):
        evento = parsear_mensaje(texto)
        if evento is None:
            print('[PASARELA] Mensaje no valido:', texto)
            return None
        telemetria = construir_telemetria(evento, self.ruta, self.usuario)
        print('[PASARELA] Evento:', json.dumps(telemetria['values'], ensure_ascii=False))
        v = telemetria['values']
        # Como en el diseno, el aviso al familiar lo hace el movil directamente
        # (SMS), sin pasar por la nube.
        if v['evento'] == 'ayuda':
            self.avisar_familiar('Peticion de ayuda', v)
            return telemetria          # RF5: la peticion de ayuda no sube a la nube
        if v['evento'] == 'caida' and v.get('resultado') == 'aviso_familiar':
            self.avisar_familiar('Caida sin respuesta', v)
        if self.tb:
            self.cola.anadir(telemetria)
            enviados = self.cola.vaciar(self.tb.enviar_telemetria)
            if enviados:
                print('[TB] Enviados {} evento(s). Pendientes: {}'.format(
                    enviados, len(self.cola.items)))
            else:
                print('[TB] Sin conexion: evento guardado. Pendientes:', len(self.cola.items))
        return telemetria

    def avisar_familiar(self, motivo, valores):
        """Simula el SMS que la app del movil envia al contacto de emergencia."""
        sms = '{}. Ubicacion: {}, {}'.format(motivo, valores['latitude'], valores['longitude'])
        print('[SMS -> {}] {}'.format(CONTACTO_EMERGENCIA, sms))
        self.sms_enviados.append(sms)

    async def mandar_orden(self, orden):
        """Escribe una orden al baston por BLE. Devuelve False si no se envio.

        Es el unico camino de salida (teclado y RPC), asi que aqui se recuerda el
        umbral: get_umbral siempre devuelve el ultimo UMB mandado.
        """
        cm = None
        if orden.startswith('UMB,'):
            try:
                cm = int(float(orden.split(',')[1]))
            except ValueError:
                cm = None
            if cm is None or not UMBRAL_MIN_CM <= cm <= UMBRAL_MAX_CM:
                print('[BLE] Umbral no valido (de {} a {} cm): {}'.format(
                    UMBRAL_MIN_CM, UMBRAL_MAX_CM, orden))
                return False
            orden = 'UMB,{}'.format(cm)
        await self.escribir_ble(orden)
        if cm is not None:
            self.umbral = cm
        return True

    async def atender_rpc(self, rpc):
        if rpc.get('method') == 'get_umbral':
            # Un widget de umbral (rueda) puede preguntar el valor actual al abrirse
            print('[RPC] get_umbral ->', self.umbral)
            await asyncio.to_thread(self.tb.responder_rpc, rpc['id'], self.umbral)
            return self.umbral
        orden = orden_para_rpc(rpc)
        if orden is None:
            resultado = {'ok': False, 'error': 'orden no reconocida'}
        elif self.escribir_ble is None:
            resultado = {'ok': False, 'error': 'baston no conectado'}
        else:
            try:
                enviada = await self.mandar_orden(orden)
            except Exception as e:
                resultado = {'ok': False, 'error': 'no se pudo enviar: {}'.format(e)}
            else:
                if enviada:
                    resultado = {'ok': True, 'orden': orden}
                else:
                    resultado = {'ok': False, 'error': 'orden no enviada'}
        print('[RPC]', rpc.get('method'), rpc.get('params'), '->', resultado)
        await asyncio.to_thread(self.tb.responder_rpc, rpc['id'], resultado)
        return resultado


async def bucle_rpc(pasarela):
    while True:
        try:
            rpc = await asyncio.to_thread(pasarela.tb.esperar_rpc)
            if rpc:
                await pasarela.atender_rpc(rpc)
        except Exception as e:
            print('[RPC] Error, reintento en 5 s:', e)
            await asyncio.sleep(5)


async def bucle_reintentos(pasarela):
    while True:
        await asyncio.sleep(PERIODO_REINTENTO_S)
        if pasarela.cola.items:
            def vaciar_con_candado():
                with pasarela.candado:
                    return pasarela.cola.vaciar(pasarela.tb.enviar_telemetria)

            n = await asyncio.to_thread(vaciar_con_candado)
            if n:
                print('[TB] Reenviados {} evento(s) pendientes'.format(n))


async def bucle_ble(pasarela):
    from bleak import BleakClient, BleakScanner

    while True:
        print('[BLE] Buscando', NOMBRE_BLE, '...')
        dispositivo = await BleakScanner.find_device_by_name(NOMBRE_BLE, timeout=10.0)
        if dispositivo is None:
            print('[BLE] No encontrado, reintento')
            continue
        desconectado = asyncio.Event()
        try:
            async with BleakClient(dispositivo,
                                   disconnected_callback=lambda _c: desconectado.set()) as cliente:
                print('[BLE] Conectado al baston')

                def al_recibir(_caracteristica, datos):
                    texto = datos.decode(errors='replace')
                    print('[BLE] <-', texto)
                    asyncio.get_running_loop().run_in_executor(None, pasarela.procesar, texto)

                async def escribir(orden):
                    await cliente.write_gatt_char(UUID_ORDENES, orden.encode(), response=True)
                    print('[BLE] ->', orden)

                await cliente.start_notify(UUID_EVENTOS, al_recibir)
                pasarela.escribir_ble = escribir
                if pasarela.tb:
                    await asyncio.to_thread(pasarela.tb.enviar_atributos, {'baston_conectado': True})
                await desconectado.wait()
        except Exception as e:
            print('[BLE] Error:', e)
        pasarela.escribir_ble = None
        print('[BLE] Baston desconectado')
        if pasarela.tb:
            lat, lon = pasarela.ruta.posicion()
            await asyncio.to_thread(pasarela.tb.enviar_atributos, {
                'baston_conectado': False, 'ultima_latitude': lat, 'ultima_longitude': lon})
        await asyncio.sleep(3)


async def bucle_teclado(pasarela):
    """Modo --sin-ble: escribes los mensajes como si los mandara el baston."""
    print('Escribe mensajes del baston (ej. CH,1,0,3.2,25 | CA,2,0,F | AV,3,0 | AY,4,0). '
          'Ctrl+C para salir.')
    while True:
        linea = await asyncio.to_thread(sys.stdin.readline)
        if not linea:
            return
        if linea.strip():
            await asyncio.to_thread(pasarela.procesar, linea)


async def bucle_ordenes_teclado(pasarela):
    """Botones de la app: escribes ordenes para el baston (PITA,1 | PITA,0 | UMB,60)."""
    print('Escribe ordenes para el baston (PITA,1 | PITA,0 | UMB,60). Ctrl+C para salir.')
    while True:
        linea = await asyncio.to_thread(sys.stdin.readline)
        if not linea:
            return
        orden = linea.strip().upper()
        if not orden:
            continue
        if pasarela.escribir_ble is None:
            print('[BLE] El baston no esta conectado')
        else:
            try:
                if not await pasarela.mandar_orden(orden):
                    print('[BLE] Orden no enviada:', orden)
            except Exception as e:
                print('[BLE] No se pudo enviar la orden:', e)


async def principal(args):
    tb = None
    if not args.sin_tb:
        token = leer_token()
        if not token:
            sys.exit('Falta el token: crea pasarela/token.txt o define TB_TOKEN.')
        tb = ClienteThingsBoard(token)
    pasarela = Pasarela(tb, Ruta(), Cola())
    tareas = []
    if args.sin_ble:
        tareas.append(bucle_teclado(pasarela))
    else:
        tareas.append(bucle_ble(pasarela))
        tareas.append(bucle_ordenes_teclado(pasarela))   # hace de botones de la app
    if tb:
        await asyncio.to_thread(tb.enviar_atributos, {'pasarela': 'portatil',
                                                      'baston_conectado': False})
        tareas += [bucle_rpc(pasarela), bucle_reintentos(pasarela)]
    await asyncio.gather(*tareas)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Pasarela BLE <-> ThingsBoard del baston')
    parser.add_argument('--sin-tb', action='store_true', help='solo BLE, sin ThingsBoard')
    parser.add_argument('--sin-ble', action='store_true', help='sin M5: mensajes por teclado')
    try:
        asyncio.run(principal(parser.parse_args()))
    except KeyboardInterrupt:
        print('\nPasarela detenida')
