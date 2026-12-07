"""
Simulador de varios usuarios anonimos del baston.

Envia a ThingsBoard eventos como los que mandaria la pasarela de otras personas,
para que el dashboard (mapa, tabla, contadores) tenga datos y se vea la regla
de "3 avisos de usuarios distintos en la misma zona -> correo al ayuntamiento".

Uso:
  python simulador_usuarios.py                 eventos variados de 5 usuarios
  python simulador_usuarios.py --zona-conflictiva
        ademas, 3 usuarios distintos reportan la misma zona (dispara la regla)
  python simulador_usuarios.py --sin-tb        solo imprime lo que enviaria
"""
import argparse
import random
import time

from pasarela import (ClienteThingsBoard, ContadorZonas, PUNTOS_RUTA, interpolar_ruta,
                      leer_token, zona_de)

USUARIOS = ['u-a1', 'u-b2', 'u-c3', 'u-d4', 'u-e5']


def evento_simulado(usuario, tipo, lat, lon, ts, n):
    zona, zona_id = zona_de(lat, lon)
    valores = {
        'evento': tipo, 'usuario': usuario, 'id_evento': '{}-sim{}-{}'.format(usuario, n, ts),
        'latitude': lat, 'longitude': lon, 'zona': zona, 'zona_id': zona_id,
    }
    if tipo == 'choque':
        valores['intensidad_g'] = round(random.uniform(2.6, 4.5), 1)
        valores['distancia_cm'] = random.randint(8, 30)
    elif tipo == 'caida':
        valores['resultado'] = random.choice(['cancelada', 'cancelada', 'aviso_familiar'])
    return {'ts': ts, 'values': valores}


def generar(zona_conflictiva, semilla=7):
    random.seed(semilla)
    ruta = interpolar_ruta(PUNTOS_RUTA)
    ahora = int(time.time() * 1000)
    eventos = []
    # Eventos variados repartidos por la ruta en la ultima hora (a mas de 200 m
    # del inicio, para que solo la zona conflictiva llegue a 3 avisos).
    for n in range(12):
        lat, lon = random.choice(ruta[8:])
        tipo = random.choice(['choque', 'choque', 'caida', 'aviso_via'])
        ts = ahora - random.randint(5, 60) * 60_000
        eventos.append(evento_simulado(random.choice(USUARIOS), tipo, lat, lon, ts, n))
    if zona_conflictiva:
        # Tres usuarios distintos reportan el mismo punto (inicio de la ruta)
        lat, lon = ruta[0]
        for k, usuario in enumerate(USUARIOS[:3]):
            ts = ahora - (3 - k) * 60_000
            eventos.append(evento_simulado(usuario, 'aviso_via', lat, lon, ts, 100 + k))
    eventos.sort(key=lambda e: e['ts'])
    return eventos


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument('--zona-conflictiva', action='store_true')
    parser.add_argument('--sin-tb', action='store_true')
    parser.add_argument('--pausa', type=float, default=1.0,
                        help='segundos entre envios (para que se vea llegar en el dashboard)')
    args = parser.parse_args()

    tb = None
    if not args.sin_tb:
        token = leer_token()
        if not token:
            raise SystemExit('Falta el token: crea pasarela/token.txt o define TB_TOKEN.')
        tb = ClienteThingsBoard(token)

    contador = ContadorZonas()
    eventos = generar(args.zona_conflictiva)
    for e in eventos:
        contador.anotar(e)
        v = e['values']
        extra = v.get('resultado', '')
        if 'avisos_misma_zona' in v:
            extra = 'avisos en la zona: {}'.format(v['avisos_misma_zona'])
        print('{:<6} {:<10} {:<15} {}'.format(v['usuario'], v['evento'], v['zona'], extra))
        if tb:
            if not tb.enviar_telemetria(e):
                raise SystemExit('Fallo el envio; revisa el token y la conexion.')
            time.sleep(args.pausa)
    print('{} eventos {}'.format(len(eventos), 'enviados' if tb else 'generados'))


if __name__ == '__main__':
    main()
