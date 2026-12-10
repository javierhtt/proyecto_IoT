"""
Pruebas de la app web de la pasarela (pasarela_web.py) contra el ThingsBoard falso.

No necesitan el M5: la escritura BLE se sustituye por una funcion que apunta las ordenes.
Ejecutar desde la carpeta del proyecto:  python -m unittest discover -s pruebas
"""
import asyncio
import io
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pasarela'))
import pasarela as p  # noqa: E402
import pasarela_web as web  # noqa: E402
from test_pasarela import BaseConServidor, ThingsBoardFalso  # noqa: E402


def esperar(condicion, timeout=5):
    """Espera a que se cumpla la condicion (lo que habla con la nube va en otro hilo)."""
    limite = time.time() + timeout
    while time.time() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    return False


class BaseWeb(BaseConServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bucle = asyncio.new_event_loop()
        threading.Thread(target=cls.bucle.run_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.bucle.call_soon_threadsafe(cls.bucle.stop)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.cliente_tb = web.ClienteVigilado('TOKEN_PRUEBA', host=self.tb.base.split('/api/')[0])
        self.pw = web.PasarelaWeb(self.cliente_tb, self.ruta, self.cola)
        self.ordenes = []
        self.consola = web.Consola(io.StringIO())
        self.web = web.crear_app(self.pw, self.bucle, self.consola).test_client()

    def tearDown(self):
        # Lo que la web hace en segundo plano debe acabar antes de borrar la cola
        for hilo in threading.enumerate():
            if hilo.name == 'pasarela-web-tarea':
                hilo.join(5)
        super().tearDown()

    def conectar_baston(self):
        async def escribir(orden):
            self.ordenes.append(orden)
        self.pw.escribir_ble = escribir

    def estado(self):
        return self.web.get('/api/estado').get_json()


class TestEsquema(BaseWeb):
    def test_pagina(self):
        r = self.web.get('/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Bastón inteligente', r.get_data(as_text=True))

    def test_estado_inicial(self):
        d = self.estado()
        self.assertEqual(d['baston']['estado'], 'buscando')
        self.assertEqual(d['nube']['estado'], 'desconocido')
        self.assertEqual(d['umbral']['cm'], p.UMBRAL_DEFECTO_CM)
        self.assertEqual(d['movil']['pendientes'], 0)
        self.assertIn(d['movil']['sitio'], [nombre for nombre, _, _ in p.SITIOS])

    def test_baston_conectado_y_simulado(self):
        self.conectar_baston()
        self.assertEqual(self.estado()['baston']['estado'], 'conectado')
        self.pw.baston_simulado = True
        self.assertEqual(self.estado()['baston']['estado'], 'simulado')

    def test_nube_sin_tb(self):
        pw = web.PasarelaWeb(None, self.ruta, self.cola)
        d = web.crear_app(pw, self.bucle).test_client().get('/api/estado').get_json()
        self.assertEqual(d['nube']['estado'], 'desactivada')

    def test_nube_conectada_y_con_error(self):
        self.assertTrue(self.cliente_tb.enviar_atributos({'x': 1}))
        self.assertEqual(self.estado()['nube']['estado'], 'conectado')
        self.assertIsNotNone(self.estado()['nube']['ultimo_contacto'])
        ThingsBoardFalso.caido = True
        self.assertFalse(self.cliente_tb.enviar_atributos({'x': 1}))
        self.assertEqual(self.estado()['nube']['estado'], 'error_servidor')

    def test_rpc_sin_ordenes_cuenta_como_conectada(self):
        self.assertIsNone(self.cliente_tb.esperar_rpc(timeout_ms=100))
        self.assertEqual(self.estado()['nube']['estado'], 'conectado')


class TestOrdenes(BaseWeb):
    def test_umbral(self):
        self.conectar_baston()
        r = self.web.post('/api/umbral', json={'cm': 60})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.ordenes, ['UMB,60'])
        self.assertEqual(self.estado()['umbral']['cm'], 60)

    def test_umbral_fuera_de_rango(self):
        self.conectar_baston()
        for valor in (10, 250, 'abc', None):
            r = self.web.post('/api/umbral', json={'cm': valor})
            self.assertEqual(r.status_code, 400, valor)
        self.assertEqual(self.ordenes, [])

    def test_sin_baston(self):
        self.assertEqual(self.web.post('/api/umbral', json={'cm': 60}).status_code, 409)
        self.assertEqual(self.web.post('/api/buscar', json={'activar': True}).status_code, 409)

    def test_buscar_baston(self):
        self.conectar_baston()
        self.web.post('/api/buscar', json={'activar': True})
        self.assertGreater(self.estado()['busqueda_restante_s'], 55)
        self.web.post('/api/buscar', json={'activar': False})
        self.assertEqual(self.estado()['busqueda_restante_s'], 0)
        self.assertEqual(self.ordenes, ['PITA,1', 'PITA,0'])

    def test_rpc_del_dashboard_tambien_se_ve(self):
        self.conectar_baston()
        asyncio.run_coroutine_threadsafe(
            self.pw.atender_rpc({'id': 1, 'method': 'buscar_baston', 'params': True}),
            self.bucle).result(5)
        self.assertGreater(self.estado()['busqueda_restante_s'], 0)


class TestSimular(BaseWeb):
    def eventos(self):
        return self.estado()['eventos']

    def test_choque_sube_a_la_nube(self):
        r = self.web.post('/api/simular', json={'tipo': 'choque', 'g': 3.24, 'cm': 25})
        self.assertTrue(r.get_json()['mensaje'].startswith('CH,1,0,3.2,25'))
        self.assertTrue(esperar(lambda: self.eventos()))
        e = self.eventos()[0]
        self.assertEqual(e['valores']['evento'], 'choque')
        self.assertEqual(e['valores']['distancia_cm'], 25)
        self.assertEqual(e['destino'], 'enviado')
        self.assertEqual(len(ThingsBoardFalso.recibidos), 1)

    def test_ayuda_solo_sms(self):
        self.web.post('/api/simular', json={'tipo': 'ayuda'})
        self.assertTrue(esperar(lambda: self.eventos()))
        d = self.estado()
        self.assertEqual(d['eventos'][0]['destino'], 'solo_sms')
        self.assertEqual(len(d['sms']), 1)
        self.assertIn('Peticion de ayuda', d['sms'][0]['texto'])
        self.assertEqual(ThingsBoardFalso.recibidos, [])

    def test_caida_sin_respuesta_avisa(self):
        self.web.post('/api/simular', json={'tipo': 'caida_sin_respuesta'})
        self.assertTrue(esperar(lambda: self.eventos()))
        self.assertEqual(self.eventos()[0]['valores']['resultado'], 'aviso_familiar')
        self.assertEqual(len(self.estado()['sms']), 1)

    def test_tipo_desconocido(self):
        self.assertEqual(self.web.post('/api/simular', json={'tipo': 'xx'}).status_code, 400)

    def test_sin_cobertura_y_reenvio(self):
        self.web.post('/api/nube/cobertura', json={'hay_cobertura': False})
        self.assertEqual(self.estado()['nube']['estado'], 'sin_cobertura')
        self.web.post('/api/simular', json={'tipo': 'aviso_via'})
        self.assertTrue(esperar(lambda: self.eventos()))
        d = self.estado()
        self.assertEqual(d['eventos'][0]['destino'], 'en_cola')
        self.assertEqual(d['movil']['pendientes'], 1)
        self.assertEqual(ThingsBoardFalso.recibidos, [])

        self.web.post('/api/nube/cobertura', json={'hay_cobertura': True})
        self.assertTrue(esperar(lambda: self.estado()['movil']['pendientes'] == 0))
        self.assertEqual(self.eventos()[0]['destino'], 'enviado')
        self.assertEqual(self.estado()['nube']['estado'], 'conectado')
        self.assertEqual(len(ThingsBoardFalso.recibidos), 1)


class TestConsola(unittest.TestCase):
    def test_guarda_lineas_completas(self):
        c = web.Consola(io.StringIO(), maximo=2)
        c.write('[A] uno\n[B] do')
        self.assertEqual(len(c.ultimas()), 1)
        c.write('s\n\n[C] tres\n')
        lineas = c.ultimas()
        self.assertEqual(len(lineas), 2)
        self.assertTrue(lineas[0].endswith('[B] dos'))
        self.assertTrue(lineas[1].endswith('[C] tres'))


if __name__ == '__main__':
    unittest.main()
