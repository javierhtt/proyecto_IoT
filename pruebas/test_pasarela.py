"""
Pruebas de la pasarela contra un ThingsBoard falso que corre en local.

Ejecutar desde la carpeta del proyecto:  python -m unittest discover pruebas
"""
import asyncio
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pasarela'))
import pasarela as p  # noqa: E402
import simulador_usuarios as sim  # noqa: E402


class ThingsBoardFalso(BaseHTTPRequestHandler):
    """Imita la API HTTP de dispositivos de ThingsBoard."""
    recibidos = []          # (ruta, cuerpo)
    rpc_pendiente = None    # orden que devolvera el proximo GET /rpc
    caido = False           # simula que la nube no responde

    def log_message(self, *args):
        pass

    def _responder(self, codigo, cuerpo=b''):
        self.send_response(codigo)
        self.send_header('Content-Length', str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_POST(self):
        datos = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if ThingsBoardFalso.caido:
            return self._responder(503)
        ThingsBoardFalso.recibidos.append((self.path, datos))
        self._responder(200)

    def do_GET(self):
        if '/rpc' in self.path:
            orden = ThingsBoardFalso.rpc_pendiente
            ThingsBoardFalso.rpc_pendiente = None
            if orden is None:
                return self._responder(408)
            return self._responder(200, json.dumps(orden).encode())
        self._responder(404)


class BaseConServidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servidor = HTTPServer(('127.0.0.1', 0), ThingsBoardFalso)
        threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
        host = 'http://127.0.0.1:{}'.format(cls.servidor.server_port)
        cls.tb = p.ClienteThingsBoard('TOKEN_PRUEBA', host=host)

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()

    def setUp(self):
        ThingsBoardFalso.recibidos = []
        ThingsBoardFalso.rpc_pendiente = None
        ThingsBoardFalso.caido = False
        self.tmp = tempfile.TemporaryDirectory()
        self.cola = p.Cola(Path(self.tmp.name) / 'cola.json')
        self.ruta = p.Ruta(inicio=0)

    def tearDown(self):
        self.tmp.cleanup()


class TestParseo(unittest.TestCase):
    def test_tipos(self):
        self.assertEqual(p.parsear_mensaje('CH,7,0,3.1,25'),
                         {'tipo': 'choque', 'seq': 7, 'edad_s': 0,
                          'intensidad_g': 3.1, 'distancia_cm': 25})
        self.assertEqual(p.parsear_mensaje('CA,8,4,F')['resultado'], 'aviso_familiar')
        self.assertEqual(p.parsear_mensaje('CA,8,0,C')['resultado'], 'cancelada')
        self.assertEqual(p.parsear_mensaje('AV,9,0')['tipo'], 'aviso_via')
        self.assertEqual(p.parsear_mensaje('AY,10,0\n')['tipo'], 'ayuda')

    def test_mensajes_invalidos(self):
        for m in ('', 'XX,1,0', 'CH,1,0', 'CH,a,0,1,2', 'CA,1,0,Z', 'hola'):
            self.assertIsNone(p.parsear_mensaje(m), m)


class TestUbicacion(unittest.TestCase):
    def test_zona_misma_celda_y_celdas_distintas(self):
        z1 = p.zona_de(37.99195, -1.13080)
        z2 = p.zona_de(37.99180, -1.13065)     # ~20 m, misma celda
        z3 = p.zona_de(37.98250, -1.12880)     # ~1 km
        self.assertEqual(z1, z2)
        self.assertNotEqual(z1[1], z3[1])
        self.assertIsInstance(z1[1], int)
        self.assertLess(z1[1], 2 ** 53)        # cabe exacto en un double de ThingsBoard

    def test_ruta_avanza_y_vuelve(self):
        ruta = p.Ruta(inicio=0, segundos_por_punto=10)
        n = len(ruta.ruta)
        self.assertGreater(n, 20)              # ~1,1 km en pasos de 25 m
        self.assertEqual(ruta.posicion(0), ruta.ruta[0])
        self.assertEqual(ruta.posicion(10), ruta.ruta[1])
        self.assertEqual(ruta.posicion(10 * (n - 1)), ruta.ruta[-1])
        self.assertEqual(ruta.posicion(10 * n), ruta.ruta[-2])   # vuelta
        self.assertEqual(ruta.posicion(10 * 2 * (n - 1)), ruta.ruta[0])

    def test_telemetria_usa_la_edad_del_evento(self):
        ev = p.parsear_mensaje('AV,3,30')
        t = p.construir_telemetria(ev, p.Ruta(inicio=0), ahora_ms=100_000)
        self.assertEqual(t['ts'], 70_000)
        v = t['values']
        self.assertEqual(v['evento'], 'aviso_via')
        for clave in ('latitude', 'longitude', 'zona', 'zona_id', 'usuario', 'id_evento'):
            self.assertIn(clave, v)

    def test_choque_lleva_intensidad_y_distancia(self):
        ev = p.parsear_mensaje('CH,1,0,3.0,20')
        t = p.construir_telemetria(ev, p.Ruta(inicio=0), ahora_ms=0)
        self.assertEqual(t['values']['distancia_cm'], 20)
        self.assertEqual(t['values']['intensidad_g'], 3.0)

    def test_pasarela_cuenta_los_avisos_de_usuarios_distintos(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        contador = p.ContadorZonas()
        cola = p.Cola(Path(tmp.name) / 'c.json')
        t = None
        for usuario in ('u-1', 'u-2', 'u-3'):        # tres personas, cada una con su movil
            pas = p.Pasarela(None, p.Ruta(inicio=0), cola, contador, usuario=usuario)
            t = pas.procesar('AV,1,0')
        self.assertEqual(contador.avisos[t['values']['zona_id']], 3)
        self.assertEqual(t['values']['avisos_misma_zona'], 3)

    def test_el_mismo_usuario_no_suma_varias_veces(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pas = p.Pasarela(None, p.Ruta(inicio=0), p.Cola(Path(tmp.name) / 'c.json'),
                         p.ContadorZonas())
        t = None
        for i in range(3):
            t = pas.procesar('AV,{},0'.format(i))     # siempre el mismo usuario
        self.assertEqual(t['values']['avisos_misma_zona'], 1)
        self.assertEqual(pas.contador.avisos[t['values']['zona_id']], 1)

    def test_contador_local(self):
        c = p.ContadorZonas()
        ruta = p.Ruta(inicio=0)
        cuentas = []
        for i in range(3):
            t = p.construir_telemetria(p.parsear_mensaje('AV,{},0'.format(i)), ruta,
                                       usuario='u-{}'.format(i), ahora_ms=0)
            c.anotar(t)
            cuentas.append(t['values']['avisos_misma_zona'])
        self.assertEqual(cuentas, [1, 2, 3])

    def test_contador_ignora_lo_que_no_es_aviso_de_via(self):
        c = p.ContadorZonas()
        t = p.construir_telemetria(p.parsear_mensaje('CH,1,0,3.0,20'), p.Ruta(inicio=0),
                                   ahora_ms=0)
        c.anotar(t)
        self.assertNotIn('avisos_misma_zona', t['values'])
        self.assertEqual(c.avisos, {})

    def test_contador_separa_las_zonas(self):
        c = p.ContadorZonas()
        ruta = p.Ruta(inicio=0, segundos_por_punto=10)
        lejos = [(0, 'u-1'), (10 * (len(ruta.ruta) - 1), 'u-2')]    # inicio y final de la ruta
        for instante, usuario in lejos:
            t = p.construir_telemetria(p.parsear_mensaje('AV,1,0'), ruta, usuario=usuario,
                                       ahora_ms=instante * 1000)
            c.anotar(t)
            self.assertEqual(t['values']['avisos_misma_zona'], 1)
        self.assertEqual(len(c.avisos), 2)


class TestCola(unittest.TestCase):
    def test_la_cola_tiene_un_tope(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cola = p.Cola(Path(tmp.name) / 'c.json', maximo=3)
        for i in range(5):
            cola.anadir({'ts': i, 'values': {}})
        self.assertEqual([e['ts'] for e in cola.items], [2, 3, 4])       # se pierden los viejos
        self.assertEqual([e['ts'] for e in p.Cola(cola.archivo).items], [2, 3, 4])


class TestOrdenes(unittest.TestCase):
    def test_rpc_a_orden_ble(self):
        self.assertEqual(p.orden_para_rpc({'method': 'buscar_baston', 'params': True}), 'PITA,1')
        self.assertEqual(p.orden_para_rpc({'method': 'buscar_baston', 'params': False}), 'PITA,0')
        self.assertEqual(p.orden_para_rpc({'method': 'buscar_baston', 'params': {}}), 'PITA,1')
        self.assertEqual(p.orden_para_rpc({'method': 'buscar_baston', 'params': 'false'}),
                         'PITA,0')
        self.assertEqual(p.orden_para_rpc({'method': 'set_umbral', 'params': 60}), 'UMB,60')
        self.assertEqual(p.orden_para_rpc({'method': 'set_umbral', 'params': {'cm': '80'}}),
                         'UMB,80')
        self.assertIsNone(p.orden_para_rpc({'method': 'set_umbral', 'params': 5}))
        self.assertIsNone(p.orden_para_rpc({'method': 'otra'}))


class TestEnvio(BaseConServidor):
    def test_evento_llega_a_thingsboard(self):
        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.procesar('CH,1,0,3.4,22')
        ruta, datos = ThingsBoardFalso.recibidos[0]
        self.assertEqual(ruta, '/api/v1/TOKEN_PRUEBA/telemetry')
        self.assertEqual(datos['values']['evento'], 'choque')
        self.assertEqual(self.cola.items, [])

    def test_sin_conexion_guarda_y_reenvia_despues(self):
        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        ThingsBoardFalso.caido = True
        pas.procesar('AV,1,0')
        pas.procesar('CA,2,0,F')
        self.assertEqual(len(self.cola.items), 2)
        # La cola sobrevive a reiniciar la pasarela
        self.assertEqual(len(p.Cola(self.cola.archivo).items), 2)
        ThingsBoardFalso.caido = False
        self.assertEqual(self.cola.vaciar(self.tb.enviar_telemetria), 2)
        tipos = [d['values']['evento'] for _, d in ThingsBoardFalso.recibidos]
        self.assertEqual(tipos, ['aviso_via', 'caida'])      # mismo orden

    def test_ayuda_avisa_al_familiar_y_no_sube_a_la_nube(self):
        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.procesar('AY,1,0')
        self.assertEqual(ThingsBoardFalso.recibidos, [])
        self.assertEqual(len(pas.sms_enviados), 1)
        self.assertIn('ayuda', pas.sms_enviados[0])

    def test_caida_sin_respuesta_avisa_al_familiar_y_se_registra(self):
        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.procesar('CA,1,0,C')
        self.assertEqual(pas.sms_enviados, [])          # cancelada: no se avisa
        pas.procesar('CA,2,0,F')
        self.assertEqual(len(pas.sms_enviados), 1)
        resultados = [d['values']['resultado'] for _, d in ThingsBoardFalso.recibidos]
        self.assertEqual(resultados, ['cancelada', 'aviso_familiar'])   # ambas se registran

    def test_nube_inaccesible(self):
        tb = p.ClienteThingsBoard('X', host='http://127.0.0.1:1')
        self.assertFalse(tb.enviar_telemetria({'ts': 0, 'values': {}}))


class TestRpc(BaseConServidor):
    def test_sin_ordenes_devuelve_none(self):
        self.assertIsNone(self.tb.esperar_rpc(timeout_ms=100))

    def test_buscar_baston_llega_al_m5_y_se_responde(self):
        ThingsBoardFalso.rpc_pendiente = {'id': 42, 'method': 'buscar_baston', 'params': True}
        rpc = self.tb.esperar_rpc(timeout_ms=100)
        enviadas = []

        async def escribir(orden):
            enviadas.append(orden)

        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.escribir_ble = escribir
        resultado = asyncio.run(pas.atender_rpc(rpc))
        self.assertEqual(enviadas, ['PITA,1'])
        self.assertTrue(resultado['ok'])
        self.assertEqual(ThingsBoardFalso.recibidos[-1][0], '/api/v1/TOKEN_PRUEBA/rpc/42')

    def test_get_y_set_umbral_desde_el_dashboard(self):
        enviadas = []

        async def escribir(orden):
            enviadas.append(orden)

        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.escribir_ble = escribir
        self.assertEqual(asyncio.run(pas.atender_rpc({'id': 5, 'method': 'get_umbral'})), 100)
        asyncio.run(pas.atender_rpc({'id': 6, 'method': 'set_umbral', 'params': 60}))
        self.assertEqual(enviadas, ['UMB,60'])
        self.assertEqual(asyncio.run(pas.atender_rpc({'id': 7, 'method': 'get_umbral'})), 60)

    def test_umbral_escrito_por_teclado_tambien_se_recuerda(self):
        enviadas = []

        async def escribir(orden):
            enviadas.append(orden)

        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.escribir_ble = escribir
        self.assertTrue(asyncio.run(pas.mandar_orden('UMB,60')))
        self.assertEqual(pas.umbral, 60)
        self.assertEqual(asyncio.run(pas.atender_rpc({'id': 8, 'method': 'get_umbral'})), 60)
        self.assertTrue(asyncio.run(pas.mandar_orden('UMB,100')))
        self.assertEqual(pas.umbral, 100)
        self.assertEqual(enviadas, ['UMB,60', 'UMB,100'])

    def test_umbral_fuera_de_rango_no_se_envia(self):
        enviadas = []

        async def escribir(orden):
            enviadas.append(orden)

        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.escribir_ble = escribir
        for mala in ('UMB,5', 'UMB,500', 'UMB,abc', 'UMB,'):
            self.assertFalse(asyncio.run(pas.mandar_orden(mala)), mala)
        self.assertEqual(enviadas, [])
        self.assertEqual(pas.umbral, 100)                 # no cambia

    def test_otras_ordenes_se_envian_sin_tocar_el_umbral(self):
        enviadas = []

        async def escribir(orden):
            enviadas.append(orden)

        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.escribir_ble = escribir
        self.assertTrue(asyncio.run(pas.mandar_orden('PITA,1')))
        self.assertEqual(enviadas, ['PITA,1'])
        self.assertEqual(pas.umbral, 100)

    def test_rpc_con_baston_desconectado(self):
        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        resultado = asyncio.run(pas.atender_rpc({'id': 1, 'method': 'buscar_baston'}))
        self.assertFalse(resultado['ok'])
        self.assertEqual(ThingsBoardFalso.recibidos[-1][1]['error'], 'baston no conectado')


class TestSimulador(unittest.TestCase):
    def test_zona_conflictiva_llega_justo_a_tres(self):
        eventos = sim.generar(zona_conflictiva=True)
        c = p.ContadorZonas()
        for e in eventos:
            c.anotar(e)
        self.assertEqual(max(c.avisos.values()), 3)
        conflictiva = [z for z, n in c.avisos.items() if n == 3]
        self.assertEqual(len(conflictiva), 1)
        usuarios = {e['values']['usuario'] for e in eventos
                    if e['values']['evento'] == 'aviso_via'
                    and e['values']['zona_id'] == conflictiva[0]}
        self.assertEqual(len(usuarios), 3)

    def test_sin_zona_conflictiva_no_llega_a_tres(self):
        c = p.ContadorZonas()
        for e in sim.generar(zona_conflictiva=False):
            c.anotar(e)
        self.assertLess(max(c.avisos.values(), default=0), 3)


if __name__ == '__main__':
    unittest.main()
