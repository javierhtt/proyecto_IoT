"""
Simulador de varios usuarios anonimos del baston.

Envia a ThingsBoard eventos como los que mandaria la pasarela de otras personas,
para que el dashboard tenga datos y se vea la regla "3 usuarios distintos con
incidencias en la misma zona -> zona conflictiva -> aviso al ayuntamiento".

El escenario es FIJO (siempre los mismos usuarios en las mismas zonas), para que
la demo salga igual cada vez:
  - Escenario base: las 3 primeras zonas de la ruta de la pasarela, con 1 o 2
    usuarios distintos (naranja, verde y naranja en el mapa). Ninguna llega a 3.
  - Con --zona-conflictiva, ademas, tres usuarios distintos tienen incidencias en
    la cuarta zona de la ruta. La causa elige el tipo de incidencia que domina, y por
    tanto la propuesta que hace ThingsBoard. Todas las causas usan la misma zona:
    para ensenar otra propuesta, primero se borra la alarma (Clear) y la zona
    vuelve a 0.

Las zonas son las 4 celdas de los sitios por los que pasea la persona en la
pasarela (SITIOS): los eventos del M5 real caen en esas mismas zonas. Asi todo cabe en 4 assets, y el
plan gratuito de ThingsBoard Cloud permite 5 (cada zona es un asset). Si el M5 ya
ha dejado un usuario en una zona naranja, el escenario base la vuelve conflictiva:
el baston real es uno de los tres usuarios distintos.

Quien cuenta los usuarios distintos es ThingsBoard (rule chain "Zonas"), no este
programa. Como los usuarios son siempre los mismos, repetir el envio no sube la
cuenta de usuarios distintos de ninguna zona.

Uso:
  python simulador_usuarios.py                          solo el escenario base
  python simulador_usuarios.py --zona-conflictiva       + zona conflictiva por avisos de via
  python simulador_usuarios.py --zona-conflictiva choque | caida | mixta
  python simulador_usuarios.py --sin-tb                 solo imprime lo que enviaria
"""
import argparse
import random
import time

from pasarela import ClienteThingsBoard, leer_token, recorrido, zona_de

MAX_ZONAS = 4      # el plan gratuito permite 5 assets; dejamos uno libre

# Incidencias (usuario, evento) de las 3 primeras zonas del recorrido, en orden
ESCENARIO_BASE = [
    [('u-a1', 'choque'), ('u-b2', 'aviso_via')],     # Plaza Circular (37.992,-1.131): naranja
    [('u-c3', 'caida')],                             # Campus de La Merced (37.989,-1.128): verde
    [('u-d4', 'choque'), ('u-e5', 'choque')],        # Plaza de las Flores (37.986,-1.133): naranja
]

# La zona conflictiva es la 4a del recorrido (Catedral, 37.984,-1.129), la misma para todas las
# causas. El tercer usuario distinto va el ultimo: la alarma salta con el, y para
# entonces la zona ya tiene todas sus incidencias, asi que la propuesta se calcula
# con ellas.
ZONA_CONFLICTIVA = 3
CONFLICTIVAS = {
    'aviso_via': [('u-a1', 'aviso_via'), ('u-b2', 'aviso_via'), ('u-c3', 'aviso_via')],
    'choque': [('u-a1', 'choque'), ('u-a1', 'choque'), ('u-b2', 'choque'), ('u-c3', 'choque')],
    'caida': [('u-a1', 'caida'), ('u-b2', 'caida'), ('u-b2', 'caida'), ('u-c3', 'choque')],
    'mixta': [('u-a1', 'choque'), ('u-b2', 'caida'), ('u-c3', 'aviso_via')],
}


def evento_simulado(usuario, tipo, lat, lon, ts, n):
    valores = {
        'evento': tipo, 'usuario': usuario, 'id_evento': '{}-sim{}-{}'.format(usuario, n, ts),
        'latitude': lat, 'longitude': lon, 'zona': zona_de(lat, lon),
    }
    if tipo == 'choque':
        valores['intensidad_g'] = round(random.uniform(2.6, 4.5), 1)
        valores['distancia_cm'] = random.randint(8, 30)
    elif tipo == 'caida':
        valores['resultado'] = random.choice(['cancelada', 'cancelada', 'aviso_familiar'])
    return {'ts': ts, 'values': valores}


def zonas_de_la_ruta(ruta):
    """Celdas por las que pasa el recorrido, en orden, con un punto de cada una."""
    puntos = {}
    for punto in ruta:
        puntos.setdefault(zona_de(*punto), []).append(punto)
    return [(zona, lista[len(lista) // 2]) for zona, lista in puntos.items()]


def generar(causa=None, semilla=7, ahora_ms=None):
    """Eventos del escenario base y, si se indica causa, de su zona conflictiva.

    Se devuelven en orden de envio. Los del escenario base tienen fechas repartidas
    en la ultima hora; los de la zona conflictiva, en los ultimos minutos.
    """
    random.seed(semilla)
    zonas = zonas_de_la_ruta(recorrido())
    ahora = int(time.time() * 1000) if ahora_ms is None else ahora_ms
    eventos = []
    base = [(i, inc) for i, incidencias in enumerate(ESCENARIO_BASE) for inc in incidencias]
    for n, (i, (usuario, tipo)) in enumerate(base):
        ts = ahora - (60 - 5 * n) * 60_000
        eventos.append(evento_simulado(usuario, tipo, *zonas[i][1], ts, n))
    if causa:
        incidencias = CONFLICTIVAS[causa]
        for k, (usuario, tipo) in enumerate(incidencias):
            ts = ahora - (len(incidencias) - k) * 60_000
            eventos.append(evento_simulado(usuario, tipo, *zonas[ZONA_CONFLICTIVA][1], ts, 100 + k))
    return eventos


def usuarios_por_zona(eventos):
    """{zona: usuarios distintos} de estos eventos (solo para el resumen en pantalla)."""
    zonas = {}
    for e in eventos:
        v = e['values']
        zonas.setdefault(v['zona'], set()).add(v['usuario'])
    return zonas


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument('--zona-conflictiva', nargs='?', const='aviso_via', default=None,
                        choices=sorted(CONFLICTIVAS), metavar='CAUSA',
                        help='anade 3 usuarios distintos en la zona conflictiva; CAUSA: '
                             'aviso_via (por defecto), choque, caida o mixta. Para cambiar '
                             'de causa, borra antes la alarma (Clear)')
    parser.add_argument('--sin-tb', action='store_true')
    parser.add_argument('--pausa', type=float, default=1.0,
                        help='segundos entre envios (para que se vea llegar en el dashboard; '
                             'con menos de 0.5 la nube puede perder alguna cuenta)')
    args = parser.parse_args()

    tb = None
    if not args.sin_tb:
        token = leer_token()
        if not token:
            raise SystemExit('Falta el token: crea pasarela/token.txt o define TB_TOKEN.')
        tb = ClienteThingsBoard(token)

    eventos = generar(args.zona_conflictiva)
    for e in eventos:
        v = e['values']
        print('{:<6} {:<10} {:<15} {}'.format(v['usuario'], v['evento'], v['zona'],
                                             v.get('resultado', '')))
        if tb:
            if not tb.enviar_telemetria(e):
                raise SystemExit('Fallo el envio; revisa el token y la conexion.')
            time.sleep(args.pausa)

    print('{} eventos {}'.format(len(eventos), 'enviados' if tb else 'generados'))
    print('Usuarios distintos por zona en este envio (la cuenta real la lleva ThingsBoard):')
    for zona, usuarios in usuarios_por_zona(eventos).items():
        marca = '  <- zona conflictiva' if len(usuarios) >= 3 else ''
        print('  {:<15} {}{}'.format(zona, len(usuarios), marca))


if __name__ == '__main__':
    main()
