"""
App web de la pasarela: la "app del movil" en el navegador (solo en este equipo).

Hace exactamente lo mismo que pasarela.py (reutiliza su clase Pasarela), pero en
vez de la consola se maneja desde una pagina web en http://127.0.0.1:5000:

  - Esquema baston <-> movil <-> nube, con la linea en verde si esa conexion
    funciona y en gris si no.
  - Botones de la app: cambiar el umbral de aviso del baston y "buscar mi baston".
  - Simular eventos del baston (choque, caidas, aviso de via, ayuda) sin el M5.
  - Simular que el movil se queda sin cobertura y ver como se llena la cola.
  - Ultimos eventos, SMS al familiar y consola.

Por dentro hay dos hilos:
  - El de asyncio, con las mismas tareas que pasarela.py (BLE, RPC, reintentos).
  - El de Flask, que atiende la web. Cuando hay que hablar con el baston, le pasa
    la orden al hilo de asyncio (run_coroutine_threadsafe).

Uso (desde la carpeta pasarela, con el .venv activado):
  python pasarela_web.py              M5 por BLE + ThingsBoard
  python pasarela_web.py --sin-tb     sin nube
  python pasarela_web.py --sin-ble    sin M5: el baston se simula desde la web
"""
import argparse
import asyncio
import collections
import logging
import sys
import threading
import time
import urllib.error

from flask import Flask, jsonify, render_template, request

import pasarela as p

MAX_EVENTOS = 50                  # eventos que se ensenan en la web
MAX_SMS = 20
MAX_LINEAS_CONSOLA = 200
DURACION_BUSQUEDA_S = 60          # igual que DURACION_BUSQUEDA_MS del M5

# Botones de "simular baston" -> mensaje BLE que mandaria el M5 (sin seq ni edad)
EVENTOS_SIMULADOS = {
    'caida_cancelada': 'CA,{seq},0,C',
    'caida_sin_respuesta': 'CA,{seq},0,F',
    'aviso_via': 'AV,{seq},0',
    'ayuda': 'AY,{seq},0',
    'choque': 'CH,{seq},0,{g},{cm}',
}


def hora(instante=None):
    return time.strftime('%H:%M:%S', time.localtime(instante))


# --------------------------------------------------------------------------
# Consola: copia de todo lo que se imprime
# --------------------------------------------------------------------------
class Consola:
    """Sustituye a sys.stdout: escribe en la terminal y guarda las lineas para la web."""

    def __init__(self, original, maximo=MAX_LINEAS_CONSOLA):
        self.original = original
        self.lineas = collections.deque(maxlen=maximo)
        self._resto = ''
        self._candado = threading.Lock()

    def write(self, texto):
        self.original.write(texto)
        with self._candado:
            self._resto += texto
            *completas, self._resto = self._resto.split('\n')
            for linea in completas:
                if linea.strip():
                    self.lineas.append('{} {}'.format(hora(), linea))
        return len(texto)

    def flush(self):
        self.original.flush()

    def ultimas(self):
        with self._candado:
            return list(self.lineas)


# --------------------------------------------------------------------------
# Cliente de ThingsBoard que recuerda si llega a la nube
# --------------------------------------------------------------------------
class ClienteVigilado(p.ClienteThingsBoard):
    """Igual que ClienteThingsBoard, pero anota el resultado de cada peticion.

    Asi la web sabe si la linea movil <-> nube va en verde o en gris. Tambien
    permite simular que el movil se queda sin cobertura (sin_cobertura = True):
    todas las peticiones fallan como si no hubiera red.
    """

    def __init__(self, token, host=p.TB_HOST):
        super().__init__(token, host)
        self.host = host
        self.sin_cobertura = False
        self.estado = 'desconocido'
        self.detalle = 'Todavia no se ha contactado con ThingsBoard'
        self.ultimo_contacto = None

    def _anotar(self, estado, detalle, contacto=False):
        if self.sin_cobertura and estado != 'sin_cobertura':
            return      # una peticion que empezo antes de cortar la cobertura
        self.estado, self.detalle = estado, detalle
        if contacto:
            self.ultimo_contacto = time.time()

    def _peticion(self, metodo, ruta, datos=None, timeout=10):
        if self.sin_cobertura:
            self._anotar('sin_cobertura', 'Sin cobertura (simulado desde la web)')
            raise urllib.error.URLError('sin cobertura (simulado)')
        try:
            resultado = super()._peticion(metodo, ruta, datos, timeout)
        except urllib.error.HTTPError as e:
            if e.code == 408:           # long polling sin ordenes: la nube responde
                self._anotar('conectado', 'ThingsBoard responde', contacto=True)
            elif e.code in (401, 403):
                self._anotar('error_token', 'ThingsBoard rechaza el token (HTTP {})'.format(e.code))
            else:
                self._anotar('error_servidor', 'ThingsBoard responde con error HTTP {}'.format(e.code))
            raise
        except (urllib.error.URLError, OSError) as e:
            self._anotar('sin_conexion', 'No se llega a ThingsBoard: {}'.format(getattr(e, 'reason', e)))
            raise
        self._anotar('conectado', 'ThingsBoard responde', contacto=True)
        return resultado

    def cambiar_cobertura(self, hay_cobertura):
        self.sin_cobertura = not hay_cobertura
        if self.sin_cobertura:
            self._anotar('sin_cobertura', 'Sin cobertura (simulado desde la web)')
        else:
            self.estado, self.detalle = 'desconocido', 'Cobertura recuperada: comprobando...'


# --------------------------------------------------------------------------
# Pasarela que recuerda lo que pasa
# --------------------------------------------------------------------------
class PasarelaWeb(p.Pasarela):
    """La Pasarela de pasarela.py, guardando eventos, SMS y estado para la web."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.eventos = collections.deque(maxlen=MAX_EVENTOS)
        self.sms = collections.deque(maxlen=MAX_SMS)
        self.busqueda_hasta = 0         # hasta cuando pita "buscar mi baston" (time.time())
        self.error_ble = None
        self.baston_simulado = False
        self._seq_simulado = 0

    def _procesar(self, texto):
        telemetria = super()._procesar(texto)
        if telemetria is not None:
            self.eventos.appendleft({'hora': hora(telemetria['ts'] / 1000),
                                     'valores': telemetria['values']})
        return telemetria

    def avisar_familiar(self, motivo, valores):
        super().avisar_familiar(motivo, valores)
        self.sms.appendleft({'hora': hora(), 'destino': p.CONTACTO_EMERGENCIA,
                             'texto': self.sms_enviados[-1]})

    async def mandar_orden(self, orden):
        enviada = await super().mandar_orden(orden)
        if enviada and orden.startswith('PITA,'):
            self.busqueda_hasta = time.time() + DURACION_BUSQUEDA_S if orden == 'PITA,1' else 0
        return enviada

    def mensaje_simulado(self, tipo, g=3.0, cm=20):
        """Mensaje BLE como el que mandaria el M5 para un boton de 'simular baston'."""
        self._seq_simulado = (self._seq_simulado + 1) % 1000
        return EVENTOS_SIMULADOS[tipo].format(seq=self._seq_simulado, g=g, cm=cm)

    def estado_baston(self):
        if self.baston_simulado:
            return 'simulado', 'Sin M5: el baston se simula desde esta pagina'
        if self.escribir_ble is not None:
            self.error_ble = None
            return 'conectado', 'Conectado por BLE a {}'.format(p.NOMBRE_BLE)
        if self.error_ble:
            return 'error', self.error_ble
        return 'buscando', 'Buscando {} por BLE...'.format(p.NOMBRE_BLE)

    def destino(self, valores, en_cola):
        if valores['evento'] == 'ayuda':
            return 'solo_sms'
        if self.tb is None:
            return 'local'
        return 'en_cola' if valores['id_evento'] in en_cola else 'enviado'

    def estado(self):
        """Todo lo que ensena la web, en un diccionario (se devuelve como JSON)."""
        en_cola = {t['values']['id_evento'] for t in list(self.cola.items)}
        baston, detalle_baston = self.estado_baston()
        if self.tb is None:
            nube = {'estado': 'desactivada', 'detalle': 'Modo --sin-tb: no se usa la nube',
                    'ultimo_contacto': None, 'sin_cobertura': False, 'host': None}
        else:
            nube = {'estado': self.tb.estado, 'detalle': self.tb.detalle,
                    'ultimo_contacto': self.tb.ultimo_contacto and hora(self.tb.ultimo_contacto),
                    'sin_cobertura': self.tb.sin_cobertura, 'host': self.tb.host}
        lat, lon = self.ruta.posicion()
        return {
            'baston': {'estado': baston, 'detalle': detalle_baston, 'nombre': p.NOMBRE_BLE},
            'nube': nube,
            'movil': {'usuario': self.usuario, 'latitude': lat, 'longitude': lon,
                      'zona': p.zona_de(lat, lon), 'sitio': p.sitio_de(lat, lon), 'pendientes': len(self.cola.items),
                      'max_cola': self.cola.maximo},
            'umbral': {'cm': self.umbral, 'min': p.UMBRAL_MIN_CM, 'max': p.UMBRAL_MAX_CM},
            'busqueda_restante_s': max(0, int(self.busqueda_hasta - time.time())),
            'eventos': [dict(e, destino=self.destino(e['valores'], en_cola)) for e in list(self.eventos)],
            'sms': list(self.sms),
        }


# --------------------------------------------------------------------------
# Hilo de asyncio con las tareas de la pasarela
# --------------------------------------------------------------------------
async def vigilar(nombre, tarea, pasarela):
    """Ejecuta una tarea de pasarela.py y la relanza si falla (p. ej., sin Bluetooth)."""
    while True:
        try:
            await tarea(pasarela)
            return
        except Exception as e:
            print('[{}] Error: {}. Reintento en 5 s'.format(nombre, e))
            if nombre == 'BLE':
                pasarela.error_ble = 'Error de Bluetooth: {}'.format(e)
            await asyncio.sleep(5)


async def escribir_simulado(orden):
    print('[BLE simulado] ->', orden)


def arrancar_hilo_asyncio(pasarela, sin_ble):
    """Lanza en otro hilo las mismas tareas que principal() de pasarela.py."""
    bucle = asyncio.new_event_loop()

    def hilo():
        asyncio.set_event_loop(bucle)
        if sin_ble:
            pasarela.baston_simulado = True
            pasarela.escribir_ble = escribir_simulado
        else:
            bucle.create_task(vigilar('BLE', p.bucle_ble, pasarela))
        if pasarela.tb:
            bucle.create_task(asyncio.to_thread(pasarela.tb.enviar_atributos, {
                'pasarela': 'portatil', 'baston_conectado': False}))
            bucle.create_task(vigilar('RPC', p.bucle_rpc, pasarela))
            bucle.create_task(vigilar('REINTENTOS', p.bucle_reintentos, pasarela))
        bucle.run_forever()

    threading.Thread(target=hilo, daemon=True, name='pasarela-asyncio').start()
    return bucle


# --------------------------------------------------------------------------
# Web (Flask)
# --------------------------------------------------------------------------
def crear_app(pasarela, bucle, consola=None):
    app = Flask(__name__)

    def error(mensaje, codigo=400):
        return jsonify({'ok': False, 'error': mensaje}), codigo

    def orden_al_baston(orden):
        if pasarela.escribir_ble is None:
            return error('El baston no esta conectado', 409)
        futuro = asyncio.run_coroutine_threadsafe(pasarela.mandar_orden(orden), bucle)
        try:
            enviada = futuro.result(timeout=10)
        except Exception as e:
            return error('No se pudo enviar la orden: {}'.format(e), 502)
        if not enviada:
            return error('Orden no valida: {}'.format(orden))
        return jsonify({'ok': True, 'orden': orden})

    def en_segundo_plano(funcion, *args):
        # Lo que habla con la nube puede tardar (hasta 10 s sin red): no bloquea la web
        threading.Thread(target=funcion, args=args, daemon=True, name='pasarela-web-tarea').start()

    @app.get('/')
    def inicio():
        return render_template('pasarela.html')

    @app.get('/api/estado')
    def api_estado():
        datos = pasarela.estado()
        datos['consola'] = consola.ultimas() if consola else []
        return jsonify(datos)

    @app.post('/api/umbral')
    def api_umbral():
        try:
            cm = int(float((request.get_json(silent=True) or {}).get('cm')))
        except (TypeError, ValueError):
            return error('El umbral debe ser un numero de cm')
        if not p.UMBRAL_MIN_CM <= cm <= p.UMBRAL_MAX_CM:
            return error('El umbral debe estar entre {} y {} cm'.format(p.UMBRAL_MIN_CM, p.UMBRAL_MAX_CM))
        print('[WEB] Cambiar umbral a', cm, 'cm')
        return orden_al_baston('UMB,{}'.format(cm))

    @app.post('/api/buscar')
    def api_buscar():
        activar = bool((request.get_json(silent=True) or {}).get('activar', True))
        print('[WEB] Buscar mi baston:', 'activar' if activar else 'parar')
        return orden_al_baston('PITA,{}'.format(1 if activar else 0))

    @app.post('/api/simular')
    def api_simular():
        datos = request.get_json(silent=True) or {}
        tipo = datos.get('tipo')
        if tipo not in EVENTOS_SIMULADOS:
            return error('Tipo de evento desconocido: {}'.format(tipo))
        try:
            g = round(float(datos.get('g', 3.0)), 1)
            cm = int(float(datos.get('cm', 20)))
        except (TypeError, ValueError):
            return error('Intensidad o distancia no validas')
        mensaje = pasarela.mensaje_simulado(tipo, g, cm)
        print('[WEB] Evento simulado del baston:', mensaje)
        en_segundo_plano(pasarela.procesar, mensaje)
        return jsonify({'ok': True, 'mensaje': mensaje})

    @app.post('/api/nube/cobertura')
    def api_cobertura():
        if pasarela.tb is None:
            return error('La nube esta desactivada (--sin-tb)', 409)
        hay = bool((request.get_json(silent=True) or {}).get('hay_cobertura', True))
        pasarela.tb.cambiar_cobertura(hay)
        print('[WEB] Cobertura del movil:', 'recuperada' if hay else 'cortada (simulado)')
        if hay:
            en_segundo_plano(reenviar)
        return jsonify({'ok': True, 'hay_cobertura': hay})

    def reenviar():
        with pasarela.candado:
            n = pasarela.cola.vaciar(pasarela.tb.enviar_telemetria)
        print('[TB] Reenviados {} evento(s). Pendientes: {}'.format(n, len(pasarela.cola.items)))

    @app.post('/api/nube/reintentar')
    def api_reintentar():
        if pasarela.tb is None:
            return error('La nube esta desactivada (--sin-tb)', 409)
        print('[WEB] Reintentar envio de la cola')
        en_segundo_plano(reenviar)
        return jsonify({'ok': True})

    return app


def main():
    parser = argparse.ArgumentParser(description='App web de la pasarela del baston (localhost)')
    parser.add_argument('--sin-tb', action='store_true', help='sin ThingsBoard')
    parser.add_argument('--sin-ble', action='store_true', help='sin M5: el baston se simula desde la web')
    parser.add_argument('--puerto', type=int, default=5000)
    args = parser.parse_args()

    consola = Consola(sys.stdout)
    sys.stdout = consola

    tb = None
    if not args.sin_tb:
        token = p.leer_token()
        if not token:
            sys.exit('Falta el token: crea pasarela/token.txt o define TB_TOKEN (o usa --sin-tb).')
        tb = ClienteVigilado(token)
    pasarela = PasarelaWeb(tb, p.Ruta(), p.Cola())
    bucle = arrancar_hilo_asyncio(pasarela, args.sin_ble)

    logging.getLogger('werkzeug').setLevel(logging.WARNING)   # sin una linea por cada consulta
    print('[WEB] Abre http://127.0.0.1:{} en el navegador'.format(args.puerto))
    # Solo 127.0.0.1: la pagina no es accesible desde otros equipos de la red
    crear_app(pasarela, bucle, consola).run(host='127.0.0.1', port=args.puerto,
                                            debug=False, use_reloader=False, threaded=True)


if __name__ == '__main__':
    main()
