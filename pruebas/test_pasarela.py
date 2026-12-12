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
        self.assertNotEqual(z1, z3)

    def test_zona_es_el_centro_de_la_celda(self):
        # La rule chain "Zonas" dibuja la celda como centro +- 0.0005 grados
        self.assertEqual(p.zona_de(37.99195, -1.13080), '37.992,-1.131')
        self.assertEqual(p.zona_de(37.99151, -1.13049), '37.992,-1.130')

    def test_ruta_avanza_y_vuelve(self):
        ruta = p.Ruta(inicio=0, segundos_por_punto=10)
        n = len(ruta.ruta)
        self.assertEqual(n, 16)                # 4 sitios x 4 puntos de paseo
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
        for clave in ('latitude', 'longitude', 'zona', 'usuario', 'id_evento'):
            self.assertIn(clave, v)
        self.assertNotIn('zona_id', v)

    def test_choque_lleva_intensidad_y_distancia(self):
        ev = p.parsear_mensaje('CH,1,0,3.0,20')
        t = p.construir_telemetria(ev, p.Ruta(inicio=0), ahora_ms=0)
        self.assertEqual(t['values']['distancia_cm'], 20)
        self.assertEqual(t['values']['intensidad_g'], 3.0)

    def test_la_pasarela_no_cuenta_por_zona(self):
        # El conteo de usuarios distintos lo hace ThingsBoard (rule chain "Zonas")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pas = p.Pasarela(None, p.Ruta(inicio=0), p.Cola(Path(tmp.name) / 'c.json'))
        t = pas.procesar('AV,1,0')
        self.assertNotIn('avisos_misma_zona', t['values'])
        self.assertFalse(hasattr(p, 'ContadorZonas'))


class TestCola(unittest.TestCase):
    def test_la_cola_tiene_un_tope(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cola = p.Cola(Path(tmp.name) / 'c.json', maximo=3)
        for i in range(5):
            cola.anadir({'ts': i, 'values': {}})
        self.assertEqual([e['ts'] for e in cola.items], [2, 3, 4])       # se pierden los viejos
        self.assertEqual([e['ts'] for e in p.Cola(cola.archivo).items], [2, 3, 4])


    def test_guardado_atomico_y_recarga(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        archivo = Path(tmp.name) / 'c.json'
        cola = p.Cola(archivo)
        cola.anadir({'ts': 1, 'values': {'a': 1}})
        cola.anadir({'ts': 2, 'values': {'a': 2}})
        self.assertEqual([e['ts'] for e in p.Cola(archivo).items], [1, 2])
        self.assertEqual([f.name for f in Path(tmp.name).iterdir()], ['c.json'])  # sin temporales
        cola.vaciar(lambda t: True)
        self.assertEqual(p.Cola(archivo).items, [])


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

    def test_rpc_con_ble_que_falla_responde_ok_false(self):
        async def escribir(orden):
            raise OSError('BLE caido')

        pas = p.Pasarela(self.tb, self.ruta, self.cola)
        pas.escribir_ble = escribir
        resultado = asyncio.run(pas.atender_rpc({'id': 9, 'method': 'buscar_baston'}))
        self.assertFalse(resultado['ok'])
        self.assertIn('BLE caido', resultado['error'])
        ruta, cuerpo = ThingsBoardFalso.recibidos[-1]
        self.assertEqual(ruta, '/api/v1/TOKEN_PRUEBA/rpc/9')
        self.assertFalse(cuerpo['ok'])


class TestSimulador(unittest.TestCase):
    def incidencias(self, eventos, zona):
        tipos = [e['values']['evento'] for e in eventos if e['values']['zona'] == zona]
        return {t: tipos.count(t) for t in ('choque', 'caida', 'aviso_via')}

    def test_escenario_base_sin_zonas_conflictivas(self):
        zonas = sim.usuarios_por_zona(sim.generar())
        self.assertEqual(len(zonas), 3)
        self.assertEqual(max(len(u) for u in zonas.values()), 2)    # hay naranjas, ninguna roja

    def test_cabe_en_el_limite_de_assets(self):
        # El plan gratuito de ThingsBoard permite 5 assets y cada zona es uno
        zonas = set()
        for causa in sim.CONFLICTIVAS:
            zonas |= set(sim.usuarios_por_zona(sim.generar(causa)))
        self.assertLessEqual(len(zonas), sim.MAX_ZONAS)
        self.assertLess(sim.MAX_ZONAS, 5)

    def test_el_baston_real_solo_pasa_por_las_zonas_del_simulador(self):
        # Asi, por muchas pruebas que se hagan con el M5, no se crean zonas nuevas
        ruta = p.Ruta(inicio=0)
        zonas_ruta = {p.zona_de(*punto) for punto in ruta.ruta}
        zonas_sim = set(sim.usuarios_por_zona(sim.generar('choque')))
        self.assertEqual(zonas_ruta, zonas_sim)
        self.assertEqual(len(zonas_ruta), sim.MAX_ZONAS)

    def test_zonas_separadas_y_cada_paseo_en_su_celda(self):
        zonas = [p.zona_de(la, lo) for _, la, lo in p.SITIOS]
        self.assertEqual(len(set(zonas)), 4)
        for nombre, la, lo in p.SITIOS:
            paseo = {p.zona_de(*pt) for pt in p.recorrido([(nombre, la, lo)])}
            self.assertEqual(paseo, {p.zona_de(la, lo)}, nombre)
        # Ninguna pareja de zonas se toca: estan separadas en el mapa
        for i, (_, la1, lo1) in enumerate(p.SITIOS):
            for _, la2, lo2 in p.SITIOS[i + 1:]:
                self.assertTrue(abs(la1 - la2) > 0.0015 or abs(lo1 - lo2) > 0.0015)

    def test_sitio_de(self):
        self.assertEqual(p.sitio_de(37.9921, -1.1309), 'Plaza Circular')
        self.assertEqual(p.sitio_de(37.9800, -1.1200), '')

    def test_la_pasarela_arranca_en_una_zona_naranja(self):
        # El primer minuto la pasarela esta en una zona con 2 usuarios: si se pulsa
        # C en el M5, el baston real es el tercero
        ruta = p.Ruta(inicio=0)
        zonas = sim.usuarios_por_zona(sim.generar())
        for segundo in (0, 30, 59):
            zona = p.zona_de(*ruta.posicion(segundo))
            self.assertEqual(len(zonas.get(zona, ())), 2, segundo)

    def test_escenario_fijo(self):
        a = sim.generar('choque', ahora_ms=1_000_000_000)
        b = sim.generar('choque', ahora_ms=1_000_000_000)
        self.assertEqual(a, b)

    def test_cada_causa_crea_una_sola_zona_conflictiva(self):
        base = set(sim.usuarios_por_zona(sim.generar()))
        zonas_conflictivas = set()
        for causa in sim.CONFLICTIVAS:
            eventos = sim.generar(causa)
            rojas = [z for z, u in sim.usuarios_por_zona(eventos).items() if len(u) >= 3]
            self.assertEqual(len(rojas), 1, causa)
            self.assertEqual(len(sim.usuarios_por_zona(eventos)[rojas[0]]), 3, causa)
            zonas_conflictivas.add(rojas[0])
        self.assertEqual(len(zonas_conflictivas), 1)        # todas las causas, la misma zona
        self.assertTrue(zonas_conflictivas.isdisjoint(base))

    def test_la_causa_es_el_tipo_dominante(self):
        # Asi el nodo "Elegir propuesta" de la rule chain Ayuntamiento propone lo esperado
        for causa in ('choque', 'caida', 'aviso_via'):
            eventos = sim.generar(causa)
            zona = eventos[-1]['values']['zona']
            n = self.incidencias(eventos, zona)
            self.assertEqual(max(n, key=n.get), causa)
            self.assertEqual(list(n.values()).count(n[causa]), 1, causa)    # sin empate
        eventos = sim.generar('mixta')
        n = self.incidencias(eventos, eventos[-1]['values']['zona'])
        self.assertEqual(set(n.values()), {1})                              # empate

    def test_el_tercer_usuario_llega_el_ultimo(self):
        # La alarma salta con el tercer usuario: para entonces la zona ya tiene
        # todas sus incidencias y la propuesta se calcula con ellas
        for causa in sim.CONFLICTIVAS:
            eventos = sim.generar(causa)
            zona = eventos[-1]['values']['zona']
            de_la_zona = [e['values']['usuario'] for e in eventos if e['values']['zona'] == zona]
            self.assertEqual(len(set(de_la_zona[:-1])), 2, causa)
            self.assertNotIn(de_la_zona[-1], de_la_zona[:-1], causa)


if __name__ == '__main__':
    unittest.main()
