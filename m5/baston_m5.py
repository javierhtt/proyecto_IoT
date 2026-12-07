"""
Baston inteligente - firmware del M5Stack Fire (UIFlow2 / MicroPython).

El M5 hace de baston:
  - Sensor ToF (VL53L0X): cuanto mas cerca esta el obstaculo, mas rapido pita
    y mas LEDs se encienden.
  - IMU (MPU6886): detecta choques (impacto + obstaculo muy cerca justo antes)
    y caidas (impacto + giro brusco + quietud tumbado).
  - Botones:
      A: tras una caida, "estoy bien" (cancela el aviso al familiar).
         5 pulsaciones seguidas encienden o apagan el baston.
         (MODO_DEMO) pulsacion larga de 2 s: simula una caida para el video.
      B: pulsacion larga de 2 s: pedir ayuda.
      C: reportar un problema de la via publica.
  - Solo habla por BLE con el "movil" (el portatil con pasarela.py). Nunca usa WiFi.

Protocolo BLE (texto corto, <= 20 bytes para caber en un paquete):
  M5 -> movil (NOTIFY):  TIPO,seq,edad_s[,campos]
      CH,seq,edad,intensidad_g,distancia_cm   choque fuerte
      CA,seq,edad,C|F                          caida: C = cancelada, F = aviso al familiar
      AV,seq,edad                              aviso de problema en la via (boton C)
      AY,seq,edad                              peticion de ayuda (boton B largo)
    edad_s = segundos que lleva el evento esperando (si el movil estaba desconectado).
  movil -> M5 (WRITE):
      PITA,1 / PITA,0     activar / desactivar "buscar mi baston"
      UMB,<cm>            nuevo umbral de aviso de proximidad
"""
import M5
from M5 import *
from m5ble import *
from hardware import I2C, Pin, RGB
import time
import math

# --------------------------------------------------------------------------
# Configuracion
# --------------------------------------------------------------------------
NOMBRE_BLE = 'Baston-JJ'
UUID_SERVICIO = 'BA570000-1234-5678-9ABC-0123456789AB'
UUID_EVENTOS = 'BA570001-1234-5678-9ABC-0123456789AB'   # NOTIFY: eventos
UUID_ORDENES = 'BA570002-1234-5678-9ABC-0123456789AB'   # WRITE: ordenes

MODO_DEMO = True            # boton A largo = simular una caida

# Proximidad (ToF)
UMBRAL_AVISO_CM = 100       # a partir de aqui empieza a pitar (ajustable por BLE: UMB,<cm>)
DIST_CONTINUO_CM = 5        # a esta distancia o menos suena un unico pitido continuo
ALCANCE_MAX_CM = 200        # por encima se considera "nada delante"
PITIDO_RAPIDO_MS = 60       # intervalo entre pitidos justo antes de pasar a continuo
PITIDO_LENTO_MS = 700       # intervalo entre pitidos en el umbral
DURACION_PITIDO_MS = 40     # duracion de cada pitido suelto
TONO_PITIDO_HZ = 2000

# Calibracion del ToF (la medida se lee en mm con get_range())
TOF_ESCALA = 1.0            # multiplica la distancia (si mide de mas o de menos)
TOF_OFFSET_CM = 0.0         # se suma a la distancia (si hay un error fijo)
TOF_DEBUG = True            # escribe las medidas en la consola y en la pantalla
ARCHIVOS_UMBRAL = ('/flash/umbral.txt', 'umbral.txt')   # donde se recuerda el umbral

# Choque y caida (IMU)
UMBRAL_IMPACTO_G = 2.5      # modulo de la aceleracion que cuenta como impacto
UMBRAL_CHOQUE_CM = 30       # obstaculo "muy cerca" para que el impacto sea choque
VENTANA_CHOQUE_MS = 600     # el obstaculo cercano debe haberse visto hace menos de esto
UMBRAL_GIRO_DPS = 180       # giro brusco tras el impacto (grados/s)
QUIETUD_ACC_G = 0.15        # |a| - 1 g por debajo de esto = quieto
QUIETUD_GIRO_DPS = 25
QUIETUD_MS = 1500           # tiempo quieto para confirmar la caida
ESPERA_QUIETUD_MS = 3000    # tiempo maximo tras el impacto para quedarse quieto
ANGULO_TUMBADO = 50         # grados de diferencia con la orientacion normal
REFRACTARIO_MS = 2000       # tiempo minimo entre dos eventos de la IMU

# Interaccion
TIEMPO_PREGUNTA_MS = 15000  # "estas bien?" antes de avisar al familiar
DURACION_ALARMA_MS = 8000   # alarma sonora para la gente cercana
PULSACION_LARGA_MS = 2000
CLICS_ENCENDIDO = 5
VENTANA_CLICS_MS = 3000
DURACION_BUSQUEDA_MS = 60000

PERIODO_IMU_MS = 20
PERIODO_TOF_MS = 60
MAX_PENDIENTES = 30


def dt(a, b):
    """Milisegundos transcurridos de b a a (respeta el desbordamiento de ticks)."""
    return time.ticks_diff(a, b)


def norma(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def angulo_entre(u, v):
    nu, nv = norma(u), norma(v)
    if nu == 0 or nv == 0:
        return 0
    c = (u[0] * v[0] + u[1] * v[1] + u[2] * v[2]) / (nu * nv)
    c = max(-1.0, min(1.0, c))
    return math.degrees(math.acos(c))


# --------------------------------------------------------------------------
# Logica pura (sin hardware): se puede probar en el PC
# --------------------------------------------------------------------------
def mm_a_cm(mm):
    """Medida bruta del ToF (mm) -> cm con la calibracion, o None si no es valida."""
    if mm is None or mm <= 0:
        return None
    cm = mm / 10 * TOF_ESCALA + TOF_OFFSET_CM
    if cm > ALCANCE_MAX_CM:
        return None
    return max(cm, 0.0)


class FiltroMediana:
    """Mediana de las ultimas medidas: evita que una lectura suelta haga pitar."""

    def __init__(self, n=3):
        self.n = n
        self.valores = []

    def nuevo(self, cm):
        self.valores.append(cm)
        if len(self.valores) > self.n:
            self.valores.pop(0)
        validos = sorted(v for v in self.valores if v is not None)
        if len(validos) < (len(self.valores) + 1) // 2:
            return None             # la mayoria de las ultimas medidas no son validas
        return validos[len(validos) // 2]


def intervalo_pitido(cm, umbral):
    """Milisegundos entre pitidos para una distancia.

    None = no hay que pitar. 0 = pitido continuo (obstaculo pegado).
    Entre medias, cuanto mas cerca, menos tiempo entre pitidos.
    """
    if cm is None or cm > umbral:
        return None
    if cm <= DIST_CONTINUO_CM:
        return 0
    if umbral <= DIST_CONTINUO_CM:
        return PITIDO_RAPIDO_MS
    frac = (cm - DIST_CONTINUO_CM) / (umbral - DIST_CONTINUO_CM)
    return int(PITIDO_RAPIDO_MS + frac * (PITIDO_LENTO_MS - PITIDO_RAPIDO_MS))


def leds_proximidad(cm, umbral, n_leds=10):
    """Numero de LEDs encendidos: 0 si no hay obstaculo, todos si esta pegado."""
    if cm is None or cm > umbral:
        return 0
    cm = max(cm, DIST_CONTINUO_CM)
    frac = 1 - (cm - DIST_CONTINUO_CM) / max(1, umbral - DIST_CONTINUO_CM)
    return max(1, min(n_leds, int(round(frac * n_leds))))


class Detector:
    """Convierte las muestras de ToF e IMU en eventos de choque y caida."""

    def __init__(self):
        self.g_ref = (0.0, 0.0, 1.0)     # orientacion habitual (gravedad)
        self.ultimo_cerca_ms = None
        self.dist_cerca = None
        self.ultimo_evento_ms = None
        self.candidato = None            # posible caida en curso

    def nota_distancia(self, ahora, cm):
        if cm is not None and cm <= UMBRAL_CHOQUE_CM:
            self.ultimo_cerca_ms = ahora
            self.dist_cerca = cm

    def _en_refractario(self, ahora):
        return (self.ultimo_evento_ms is not None and
                dt(ahora, self.ultimo_evento_ms) < REFRACTARIO_MS)

    def muestra_imu(self, ahora, acc, giro):
        """Devuelve None, ('choque', g, cm) o ('caida',)."""
        a = norma(acc)
        w = norma(giro)

        if self.candidato is None:
            # Aprende la orientacion habitual mientras el baston no se agita
            if abs(a - 1.0) < 0.1 and w < 60:
                k = 0.05
                self.g_ref = tuple(self.g_ref[i] * (1 - k) + (acc[i] / a) * k
                                   for i in range(3))
            if a < UMBRAL_IMPACTO_G or self._en_refractario(ahora):
                return None
            cerca = (self.ultimo_cerca_ms is not None and
                     dt(ahora, self.ultimo_cerca_ms) <= VENTANA_CHOQUE_MS)
            if cerca:
                self.ultimo_evento_ms = ahora
                return ('choque', round(a, 1), int(self.dist_cerca))
            # Impacto sin obstaculo delante: puede ser una caida
            self.candidato = {'t0': ahora, 'giro_max': w, 'quieto_desde': None,
                              'g_antes': self.g_ref}
            return None

        c = self.candidato
        c['giro_max'] = max(c['giro_max'], w)
        quieto = abs(a - 1.0) < QUIETUD_ACC_G and w < QUIETUD_GIRO_DPS
        if quieto:
            if c['quieto_desde'] is None:
                c['quieto_desde'] = ahora
            elif dt(ahora, c['quieto_desde']) >= QUIETUD_MS:
                self.candidato = None
                tumbado = angulo_entre(c['g_antes'], acc) >= ANGULO_TUMBADO
                if c['giro_max'] >= UMBRAL_GIRO_DPS and tumbado:
                    self.ultimo_evento_ms = ahora
                    return ('caida',)
                return None
        else:
            c['quieto_desde'] = None
        if dt(ahora, c['t0']) > ESPERA_QUIETUD_MS + QUIETUD_MS:
            self.candidato = None
        return None


class Boton:
    """Distingue pulsacion corta (al soltar) y larga (una vez, al mantener)."""

    def __init__(self, largo_ms=PULSACION_LARGA_MS):
        self.largo_ms = largo_ms
        self.desde = None
        self.largo_emitido = False

    def actualizar(self, ahora, pulsado):
        if pulsado:
            if self.desde is None:
                self.desde = ahora
                self.largo_emitido = False
            elif not self.largo_emitido and dt(ahora, self.desde) >= self.largo_ms:
                self.largo_emitido = True
                return 'largo'
            return None
        if self.desde is not None:
            fue_largo = self.largo_emitido
            self.desde = None
            if not fue_largo:
                return 'corto'
        return None


class ContadorClics:
    """Detecta N pulsaciones cortas seguidas dentro de una ventana."""

    def __init__(self, n=CLICS_ENCENDIDO, ventana_ms=VENTANA_CLICS_MS):
        self.n = n
        self.ventana_ms = ventana_ms
        self.clics = []

    def clic(self, ahora):
        self.clics = [t for t in self.clics if dt(ahora, t) <= self.ventana_ms]
        self.clics.append(ahora)
        if len(self.clics) >= self.n:
            self.clics = []
            return True
        return False


def mensaje_evento(tipo, seq, edad_s, campos=()):
    partes = [tipo, str(seq % 1000), str(min(999, max(0, int(edad_s))))]
    partes += [str(c) for c in campos]
    return ','.join(partes)


# --------------------------------------------------------------------------
# Hardware
# --------------------------------------------------------------------------
class SensorDistancia:
    """Envuelve el ToF. Si la unidad no esta, el baston funciona sin proximidad."""

    def __init__(self, i2c):
        self.tof = None
        self.ultimo_mm = None
        self.filtro = FiltroMediana(3)
        try:
            from unit import ToFUnit
            self.tof = ToFUnit(i2c)
            print('[TOF] Unidad ToF detectada')
            # Comprobacion de unidades: get_range() es mm y get_distance() es cm
            try:
                print('[TOF] get_range() =', self.tof.get_range(),
                      '| get_distance() =', self.tof.get_distance())
            except Exception as e:
                print('[TOF] No se pudo leer para la comprobacion:', e)
        except Exception as e:
            print('[TOF] No disponible, sin aviso de proximidad:', e)

    def leer_mm(self):
        """Medida bruta en milimetros (la libreria la da con get_range())."""
        try:
            return self.tof.get_range()
        except AttributeError:
            return self.tof.get_distance() * 10     # get_distance() devuelve cm

    def leer_cm(self):
        if self.tof is None:
            return None
        try:
            self.ultimo_mm = self.leer_mm()
        except Exception as e:
            print('[TOF] Error de lectura:', e)
            self.ultimo_mm = None
        return self.filtro.nuevo(mm_a_cm(self.ultimo_mm))


# Estado global
ble = None
rgb = None
sensor = None
detector = None
boton_a = boton_b = boton_c = None
clics_a = None

estado = 'ACTIVO'          # ACTIVO, APAGADO, PREGUNTA, ALARMA
estado_desde = 0
umbral_cm = UMBRAL_AVISO_CM
buscando = False
buscando_desde = 0
conectado = False
conectado_desde = 0
pendientes = []            # (mensaje_sin_edad, tipo, seq, campos, creado_ms)
seq = 0
dist_cm = None
ultimo_pitido = 0
ultimo_imu = 0
ultimo_tof = 0
ultimo_texto = 0

ultimo_debug = 0

lbl_estado = lbl_dist = lbl_umbral = lbl_ble = lbl_evento = lbl_ayuda = None


# ----------------------- Umbral guardado en el M5 -------------------------
def cargar_umbral():
    """Umbral guardado con la ultima orden UMB (o el de por defecto)."""
    for ruta in ARCHIVOS_UMBRAL:
        try:
            with open(ruta) as f:
                valor = int(f.read().strip())
            if 20 <= valor <= ALCANCE_MAX_CM:
                return valor
        except Exception:
            pass
    return UMBRAL_AVISO_CM


def guardar_umbral(cm):
    for ruta in ARCHIVOS_UMBRAL:
        try:
            with open(ruta, 'w') as f:
                f.write(str(cm))
            return
        except Exception:
            pass
    print('[UMBRAL] No se pudo guardar; se perdera al apagar')


# --------------------------------- BLE -----------------------------------
def ble_conectado(args):
    global conectado, conectado_desde
    conectado = True
    conectado_desde = time.ticks_ms()
    print('[BLE] Movil conectado')


def ble_desconectado(args):
    global conectado
    conectado = False
    print('[BLE] Movil desconectado')


def ble_recibido(args):
    global buscando, buscando_desde, umbral_cm
    _servidor, cliente = args
    if not cliente.any(UUID_ORDENES):
        return
    orden = cliente.read(UUID_ORDENES).decode().strip().upper()
    print('[BLE] Orden:', orden)
    partes = orden.split(',')
    if partes[0] == 'PITA' and len(partes) == 2:
        buscando = partes[1] == '1'
        buscando_desde = time.ticks_ms()
        if not buscando:
            rgb.fill_color(0x000000)
        mostrar_evento('Buscar baston: ' + ('ON' if buscando else 'OFF'))
    elif partes[0] == 'UMB' and len(partes) == 2:
        try:
            nuevo = int(float(partes[1]))
        except ValueError:
            return
        if 20 <= nuevo <= ALCANCE_MAX_CM:
            umbral_cm = nuevo
            guardar_umbral(umbral_cm)
            mostrar_evento('Umbral: {} cm'.format(umbral_cm))


def enviar_evento(tipo, campos=()):
    """Envia el evento al movil o lo guarda si no hay conexion."""
    global seq
    seq += 1
    pendientes.append((tipo, seq, campos, time.ticks_ms()))
    if len(pendientes) > MAX_PENDIENTES:
        pendientes.pop(0)
    vaciar_pendientes()


def vaciar_pendientes():
    # Damos 2 s tras conectar para que el movil active las notificaciones
    if not conectado or dt(time.ticks_ms(), conectado_desde) < 2000:
        return
    clientes = ble.server.get_clients()
    if not clientes:
        return
    ahora = time.ticks_ms()
    while pendientes:
        tipo, n, campos, creado = pendientes[0]
        msg = mensaje_evento(tipo, n, dt(ahora, creado) // 1000, campos)
        try:
            for cliente in clientes:
                cliente.write(msg.encode(), UUID_EVENTOS)
        except Exception as e:
            print('[BLE] Error al notificar:', e)
            return
        print('[BLE] ->', msg)
        pendientes.pop(0)


# -------------------------------- Pantalla --------------------------------
def mostrar_evento(texto):
    print('[EVENTO]', texto)
    if lbl_evento:
        lbl_evento.setText(texto)


def mostrar_estado():
    textos = {
        'ACTIVO': 'Baston activo',
        'APAGADO': 'APAGADO (5x A enciende)',
        'PREGUNTA': 'ESTAS BIEN? Pulsa A',
        'ALARMA': 'AVISANDO AL FAMILIAR',
    }
    lbl_estado.setText(textos[estado])
    movil = 'Movil: ' + ('conectado' if conectado else 'desconectado')
    if pendientes:
        movil += '  (sin enviar: {})'.format(len(pendientes))   # solo si hay alguno
    lbl_ble.setText(movil)
    if estado == 'ACTIVO':
        texto = 'Distancia: ' + ('--' if dist_cm is None else '{:.0f} cm'.format(dist_cm))
        if TOF_DEBUG and sensor is not None and sensor.ultimo_mm is not None:
            texto += ' [{} mm]'.format(sensor.ultimo_mm)
        lbl_dist.setText(texto)
        lbl_umbral.setText('Pita a menos de {} cm'.format(umbral_cm))
    else:
        lbl_dist.setText('')
        lbl_umbral.setText('')


# -------------------------------- Estados ---------------------------------
def cambiar_estado(nuevo):
    global estado, estado_desde
    estado = nuevo
    estado_desde = time.ticks_ms()
    rgb.fill_color(0x000000)
    mostrar_estado()


def empezar_pregunta():
    mostrar_evento('Posible caida')
    cambiar_estado('PREGUNTA')


def actualizar_proximidad(ahora):
    global ultimo_pitido
    n = leds_proximidad(dist_cm, umbral_cm)
    for i in range(10):
        if i < n:
            rgb.set_color(i, 0x00FF00 if n <= 3 else (0xFFA000 if n <= 7 else 0xFF0000))
        else:
            rgb.set_color(i, 0x000000)
    intervalo = intervalo_pitido(dist_cm, umbral_cm)
    if intervalo is None:
        return                              # nada delante: silencio
    if intervalo == 0:
        # Pegado al obstaculo: un unico pitido continuo (se renueva antes de acabar)
        if dt(ahora, ultimo_pitido) >= 80:
            Speaker.tone(TONO_PITIDO_HZ, 120)
            ultimo_pitido = ahora
    elif dt(ahora, ultimo_pitido) >= intervalo:
        Speaker.tone(TONO_PITIDO_HZ, DURACION_PITIDO_MS)
        ultimo_pitido = ahora


def actualizar_busqueda(ahora):
    global buscando, ultimo_pitido
    if dt(ahora, buscando_desde) > DURACION_BUSQUEDA_MS:
        buscando = False
        rgb.fill_color(0x000000)
        return
    if dt(ahora, ultimo_pitido) >= 600:
        Speaker.tone(3000, 200)
        ultimo_pitido = ahora
    rgb.fill_color(0x0000FF if (ahora // 300) % 2 else 0x000000)


def procesar_botones(ahora):
    a = boton_a.actualizar(ahora, BtnA.isPressed())
    b = boton_b.actualizar(ahora, BtnB.isPressed())
    c = boton_c.actualizar(ahora, BtnC.isPressed())

    if a == 'corto':
        if estado == 'PREGUNTA':
            enviar_evento('CA', ('C',))
            mostrar_evento('Caida cancelada')
            cambiar_estado('ACTIVO')
            return
        if clics_a.clic(ahora):
            cambiar_estado('ACTIVO' if estado == 'APAGADO' else 'APAGADO')
            Speaker.tone(1500, 150)
            return
    if a == 'largo' and MODO_DEMO and estado == 'ACTIVO':
        empezar_pregunta()
        return

    if estado == 'APAGADO':
        return

    if b == 'largo':
        enviar_evento('AY')
        Speaker.tone(1200, 300)
        mostrar_evento('Ayuda pedida')
    if c == 'corto' and estado == 'ACTIVO':
        enviar_evento('AV')
        Speaker.tone(1800, 100)
        mostrar_evento('Problema de la via reportado')


def setup():
    global ble, rgb, sensor, detector, boton_a, boton_b, boton_c, clics_a
    global lbl_estado, lbl_dist, lbl_umbral, lbl_ble, lbl_evento, lbl_ayuda, umbral_cm
    M5.begin()
    umbral_cm = cargar_umbral()
    Widgets.setRotation(1)
    Widgets.fillScreen(0x222222)
    Widgets.Title('Baston inteligente JJ', 3, 0xffffff, 0x0000FF, Widgets.FONTS.Montserrat18)
    lbl_estado = Widgets.Label('Baston activo', 10, 40, 1.0, 0xffffff, 0x222222,
                               Widgets.FONTS.Montserrat18)
    lbl_dist = Widgets.Label('', 10, 78, 1.0, 0xffffff, 0x222222, Widgets.FONTS.Montserrat16)
    lbl_umbral = Widgets.Label('', 10, 102, 1.0, 0xaaaaaa, 0x222222, Widgets.FONTS.Montserrat14)
    lbl_ble = Widgets.Label('', 10, 126, 1.0, 0xffffff, 0x222222, Widgets.FONTS.Montserrat14)
    lbl_evento = Widgets.Label('', 10, 155, 1.0, 0xffff00, 0x222222, Widgets.FONTS.Montserrat14)
    lbl_ayuda = Widgets.Label('A: bien/5x on-off  B: ayuda  C: via', 5, 215, 1.0,
                              0xaaaaaa, 0x222222, Widgets.FONTS.Montserrat14)

    rgb = RGB(io=15, n=10, type='SK6812')
    rgb.set_brightness(40)
    rgb.fill_color(0x000000)
    Speaker.begin()

    i2c0 = I2C(0, scl=Pin(22), sda=Pin(21), freq=100000)
    sensor = SensorDistancia(i2c0)
    detector = Detector()
    boton_a, boton_b, boton_c = Boton(), Boton(), Boton()
    clics_a = ContadorClics()

    ble = M5BLE.Device(NOMBRE_BLE)
    ble.server.on_connected(ble_conectado)
    ble.server.on_disconnected(ble_desconectado)
    ble.server.on_receive(ble_recibido)
    car_ordenes = ble.server.create_characteristic(UUID_ORDENES, False, True, False)
    car_eventos = ble.server.create_characteristic(UUID_EVENTOS, False, False, True)
    ble.server.add_service(UUID_SERVICIO, [car_ordenes, car_eventos])
    ble.server.start(500000)
    print('[BLE] Anunciando como', NOMBRE_BLE)
    cambiar_estado('ACTIVO')


def loop():
    global dist_cm, ultimo_imu, ultimo_tof, ultimo_texto, ultimo_pitido, ultimo_debug
    M5.update()
    ahora = time.ticks_ms()

    procesar_botones(ahora)

    if estado == 'ACTIVO':
        if dt(ahora, ultimo_tof) >= PERIODO_TOF_MS:
            ultimo_tof = ahora
            dist_cm = sensor.leer_cm()
            detector.nota_distancia(ahora, dist_cm)
            if TOF_DEBUG and dt(ahora, ultimo_debug) >= 500:
                ultimo_debug = ahora
                print('[TOF] bruto', sensor.ultimo_mm, 'mm -> filtrado', dist_cm, 'cm')
        if dt(ahora, ultimo_imu) >= PERIODO_IMU_MS:
            ultimo_imu = ahora
            evento = detector.muestra_imu(ahora, Imu.getAccel(), Imu.getGyro())
            if evento and evento[0] == 'choque':
                enviar_evento('CH', (evento[1], evento[2]))
                Speaker.tone(800, 300)
                mostrar_evento('Choque: {} g a {} cm'.format(evento[1], evento[2]))
            elif evento and evento[0] == 'caida':
                empezar_pregunta()
        if buscando:
            actualizar_busqueda(ahora)
        else:
            actualizar_proximidad(ahora)

    elif estado == 'PREGUNTA':
        rgb.fill_color(0xFFA000)
        if dt(ahora, ultimo_pitido) >= 1000:
            Speaker.tone(1000, 200)
            ultimo_pitido = ahora
        if dt(ahora, estado_desde) >= TIEMPO_PREGUNTA_MS:
            enviar_evento('CA', ('F',))
            mostrar_evento('Caida sin respuesta: aviso al familiar')
            cambiar_estado('ALARMA')

    elif estado == 'ALARMA':
        rgb.fill_color(0xFF0000 if (ahora // 250) % 2 else 0x000000)
        if dt(ahora, ultimo_pitido) >= 500:
            Speaker.tone(2500, 300)
            ultimo_pitido = ahora
        if dt(ahora, estado_desde) >= DURACION_ALARMA_MS:
            cambiar_estado('ACTIVO')

    elif estado == 'APAGADO' and buscando:
        actualizar_busqueda(ahora)

    vaciar_pendientes()
    if dt(ahora, ultimo_texto) >= 300:
        ultimo_texto = ahora
        mostrar_estado()
    time.sleep_ms(10)


if __name__ == '__main__':
    try:
        setup()
        while True:
            loop()
    except (Exception, KeyboardInterrupt) as e:
        try:
            ble.deinit()
        except Exception:
            pass
        try:
            from utility import print_error_msg
            print_error_msg(e)
        except ImportError:
            print('Error:', e)
