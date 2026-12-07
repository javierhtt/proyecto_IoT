"""
Pruebas en el PC de la logica del firmware del M5 (sin hardware).

Se sustituyen los modulos de UIFlow (M5, m5ble, hardware) por modulos vacios y se
anade a time las funciones de MicroPython, para importar baston_m5.py en CPython.
Ejecutar desde la carpeta del proyecto:  python -m unittest discover pruebas
"""
import math
import sys
import time
import types
import unittest
from pathlib import Path

# --- Simulacion del entorno de MicroPython -------------------------------
for nombre in ('M5', 'm5ble', 'hardware'):
    modulo = types.ModuleType(nombre)
    modulo.__all__ = []
    sys.modules.setdefault(nombre, modulo)
sys.modules['hardware'].I2C = sys.modules['hardware'].Pin = sys.modules['hardware'].RGB = object
time.ticks_diff = lambda a, b: a - b
time.ticks_ms = lambda: 0
time.sleep_ms = lambda ms: None

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'm5'))
import baston_m5 as b  # noqa: E402

QUIETO = (0.0, 0.0, 1.0)          # baston en su posicion normal
TUMBADO = (1.0, 0.0, 0.0)         # gravedad en otro eje: baston en el suelo
SIN_GIRO = (0.0, 0.0, 0.0)


def alimentar(det, muestras, t0=0, paso=20):
    """muestras: lista de (acc, giro). Devuelve [(t, evento)] de los eventos."""
    eventos = []
    t = t0
    for acc, giro in muestras:
        e = det.muestra_imu(t, acc, giro)
        if e:
            eventos.append((t, e))
        t += paso
    return eventos


def calentar(det, n=100):
    """El baston quieto un rato: aprende su orientacion habitual."""
    alimentar(det, [(QUIETO, SIN_GIRO)] * n)
    return n * 20


class TestProximidad(unittest.TestCase):
    def test_sin_obstaculo_no_pita(self):
        self.assertIsNone(b.intervalo_pitido(None, 100))
        self.assertIsNone(b.intervalo_pitido(150, 100))
        self.assertEqual(b.leds_proximidad(150, 100), 0)

    def test_mas_cerca_pita_mas_rapido(self):
        distancias = [100, 90, 70, 50, 30, 20, 10, 6]
        intervalos = [b.intervalo_pitido(d, 100) for d in distancias]
        # Cada vez mas cerca: el tiempo entre pitidos baja siempre
        self.assertEqual(intervalos, sorted(intervalos, reverse=True))
        self.assertEqual(len(set(intervalos)), len(intervalos))
        self.assertEqual(b.intervalo_pitido(100, 100), b.PITIDO_LENTO_MS)
        self.assertLessEqual(intervalos[-1], b.PITIDO_LENTO_MS // 5)

    def test_pegado_al_obstaculo_suena_continuo(self):
        self.assertEqual(b.intervalo_pitido(b.DIST_CONTINUO_CM, 100), 0)
        self.assertEqual(b.intervalo_pitido(2, 100), 0)
        self.assertEqual(b.intervalo_pitido(0, 100), 0)
        self.assertGreater(b.intervalo_pitido(b.DIST_CONTINUO_CM + 1, 100), 0)

    def test_el_umbral_cambia_el_rango(self):
        self.assertIsNone(b.intervalo_pitido(60, 50))
        self.assertIsNotNone(b.intervalo_pitido(60, 100))

    def test_mas_cerca_mas_leds(self):
        self.assertLess(b.leds_proximidad(90, 100), b.leds_proximidad(20, 100))
        self.assertEqual(b.leds_proximidad(b.DIST_CONTINUO_CM, 100), 10)
        self.assertEqual(b.leds_proximidad(0, 100), 10)
        self.assertGreaterEqual(b.leds_proximidad(100, 100), 1)


class TestSensor(unittest.TestCase):
    def test_milimetros_a_centimetros(self):
        self.assertAlmostEqual(b.mm_a_cm(200), 20.0)       # mano a 20 cm
        self.assertAlmostEqual(b.mm_a_cm(55), 5.5)
        self.assertIsNone(b.mm_a_cm(-1))                    # el sensor da -1 si no ve nada
        self.assertIsNone(b.mm_a_cm(0))
        self.assertIsNone(b.mm_a_cm(None))
        self.assertIsNone(b.mm_a_cm(10 * b.ALCANCE_MAX_CM + 10))

    def test_la_calibracion_se_aplica(self):
        escala, offset = b.TOF_ESCALA, b.TOF_OFFSET_CM
        try:
            b.TOF_ESCALA, b.TOF_OFFSET_CM = 2.0, 1.5
            self.assertAlmostEqual(b.mm_a_cm(100), 21.5)
        finally:
            b.TOF_ESCALA, b.TOF_OFFSET_CM = escala, offset

    def test_filtro_ignora_una_lectura_suelta(self):
        f = b.FiltroMediana(3)
        for cm in (20, 21, 20):
            f.nuevo(cm)
        self.assertEqual(f.nuevo(5), 20)        # un 5 suelto no cambia la medida
        self.assertEqual(f.nuevo(5), 5)         # si se mantiene, se acepta

    def test_filtro_sin_medidas_validas(self):
        f = b.FiltroMediana(3)
        self.assertIsNone(f.nuevo(None))
        f.nuevo(30)
        self.assertEqual(f.nuevo(30), 30)
        self.assertEqual(f.nuevo(None), 30)     # un fallo suelto no apaga el aviso
        self.assertIsNone(f.nuevo(None))        # varios fallos seguidos, si


class TestDetector(unittest.TestCase):
    def test_choque_con_obstaculo_cerca(self):
        det = b.Detector()
        t = calentar(det)
        det.nota_distancia(t, 18)
        eventos = alimentar(det, [((3.2, 0.5, 1.0), (20, 0, 0))], t0=t + 200)
        self.assertEqual(len(eventos), 1)
        tipo, g, cm = eventos[0][1]
        self.assertEqual(tipo, 'choque')
        self.assertGreater(g, b.UMBRAL_IMPACTO_G)
        self.assertEqual(cm, 18)

    def test_obstaculo_visto_hace_mucho_no_es_choque(self):
        det = b.Detector()
        t = calentar(det)
        det.nota_distancia(t, 18)
        eventos = alimentar(det, [((3.2, 0.5, 1.0), SIN_GIRO)], t0=t + 2000)
        self.assertEqual(eventos, [])

    def test_toque_normal_contra_el_suelo_no_cuenta(self):
        det = b.Detector()
        t = calentar(det)
        det.nota_distancia(t, 15)
        toques = [((0.2, 0.1, 1.8), (40, 0, 0)), (QUIETO, SIN_GIRO)] * 20
        self.assertEqual(alimentar(det, toques, t0=t), [])

    def test_caida_impacto_giro_y_quietud_tumbado(self):
        det = b.Detector()
        t = calentar(det)
        caida = ([((2.0, 2.0, 1.5), (250, 100, 0))]            # impacto + giro brusco
                 + [((0.8, 0.3, 0.3), (220, 0, 0))] * 5        # sigue girando
                 + [(TUMBADO, SIN_GIRO)] * 100)                 # 2 s quieto en el suelo
        eventos = alimentar(det, caida, t0=t)
        self.assertEqual([e for _, e in eventos], [('caida',)])

    def test_impacto_sin_giro_no_es_caida(self):
        det = b.Detector()
        t = calentar(det)
        golpe = [((2.0, 2.0, 1.5), (30, 0, 0))] + [(TUMBADO, SIN_GIRO)] * 100
        self.assertEqual(alimentar(det, golpe, t0=t), [])

    def test_impacto_y_vuelve_a_la_vertical_no_es_caida(self):
        det = b.Detector()
        t = calentar(det)
        golpe = ([((2.0, 2.0, 1.5), (250, 0, 0))] + [(QUIETO, SIN_GIRO)] * 100)
        self.assertEqual(alimentar(det, golpe, t0=t), [])

    def test_periodo_refractario_evita_eventos_duplicados(self):
        det = b.Detector()
        t = calentar(det)
        det.nota_distancia(t, 18)
        golpes = [((3.2, 0, 1), SIN_GIRO)] * 5
        self.assertEqual(len(alimentar(det, golpes, t0=t + 100)), 1)

    def test_angulo(self):
        self.assertAlmostEqual(b.angulo_entre((0, 0, 1), (1, 0, 0)), 90, places=3)
        self.assertAlmostEqual(b.angulo_entre((0, 0, 1), (0, 0, 2)), 0, places=3)


class TestBotones(unittest.TestCase):
    def test_pulsacion_corta(self):
        bt = b.Boton()
        self.assertIsNone(bt.actualizar(0, True))
        self.assertIsNone(bt.actualizar(300, True))
        self.assertEqual(bt.actualizar(350, False), 'corto')
        self.assertIsNone(bt.actualizar(400, False))

    def test_pulsacion_larga_una_sola_vez_y_sin_corta(self):
        bt = b.Boton()
        bt.actualizar(0, True)
        self.assertEqual(bt.actualizar(2000, True), 'largo')
        self.assertIsNone(bt.actualizar(2500, True))
        self.assertIsNone(bt.actualizar(2600, False))

    def test_cinco_clics_rapidos(self):
        c = b.ContadorClics()
        resultados = [c.clic(t) for t in (0, 300, 600, 900, 1200)]
        self.assertEqual(resultados, [False, False, False, False, True])

    def test_clics_lentos_no_cuentan(self):
        c = b.ContadorClics()
        resultados = [c.clic(t) for t in (0, 1000, 2000, 3500, 4500)]
        self.assertFalse(any(resultados))


class TestMensajes(unittest.TestCase):
    def test_formato_y_tamano(self):
        casos = [b.mensaje_evento('CH', 999, 999, (12.5, 200)),
                 b.mensaje_evento('CA', 1234, 5000, ('F',)),
                 b.mensaje_evento('AV', 3, 0), b.mensaje_evento('AY', 4, 0)]
        self.assertEqual(casos[1], 'CA,234,999,F')
        for m in casos:
            self.assertLessEqual(len(m.encode()), 20, m)


if __name__ == '__main__':
    unittest.main()
