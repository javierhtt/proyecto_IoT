# Bastón inteligente para la accesibilidad urbana: prototipo

Proyecto final de Internet de Nueva Generación y Tratamiento de Datos (curso 2026/27).

```
 M5Stack Fire (bastón)  ──BLE GATT──►  Portátil = "móvil" (pasarela.py)  ──HTTP──►  ThingsBoard Cloud
  ToF + IMU + botones    ◄──BLE──────   ubicación simulada, cola offline  ◄──RPC───   dashboard, alarmas,
  pitidos, LEDs, pantalla                                                              centro de notificaciones
```

| Carpeta | Contenido |
|---|---|
| `m5/baston_m5.py` | Firmware del M5 (UIFlow2 / MicroPython). Solo usa BLE. |
| `pasarela/pasarela.py` | Programa del portátil: BLE ↔ M5 y HTTP ↔ ThingsBoard. |
| `pasarela/pasarela_web.py` | La misma pasarela manejada desde una web local (Flask): esquema de conexiones, umbral, buscar bastón, simular eventos y cobertura. |
| `pasarela/simulador_usuarios.py` | Escenario fijo de eventos de varios usuarios anónimos para el mapa y la regla de los 3 usuarios distintos por zona. |
| `thingsboard/CONFIGURACION_THINGSBOARD.md` | Dispositivo, zonas, rule chains, alarma, notificación al ayuntamiento, dashboard y decisiones de diseño. |
| `thingsboard/GUIA_DASHBOARD_A_MANO.md` | Paso a paso para montar el dashboard a mano. |
| `thingsboard/*.json` | Exportaciones del dashboard y de las rule chains, para importarlas. |
| `pruebas/` | Pruebas automáticas (en el PC, sin hardware). |
| `REFERENCIA_PROGRAMAS.md` | Qué hace cada comando, constante y función del M5 y de la pasarela. |
| `ENTORNO_Y_REPOSITORIO.md` | Cómo replicar el entorno en Linux y cómo subir el proyecto a git. |
| `docs/` | Imágenes de la memoria: arquitectura del diseño, arquitectura del prototipo y portada. |
| `Enunciado_Proyecto.pdf` | Enunciado de la asignatura. |

## Requisitos

- M5Stack Fire con UIFlow2 y la unidad **ToF VL53L0X** en el puerto A (rojo).
- Python 3.10 o superior con `bleak` y `flask`: `pip install -r pasarela/requirements.txt`.
- Bluetooth activado en el portátil.

## Pruebas automáticas

```
python -m unittest discover -s pruebas -v
```

Comprueban la detección de choques y caídas, los botones, los estados del bastón (pregunta, alarma, apagado), los pitidos, el umbral guardado, la cola de eventos del M5 y el formato de los mensajes BLE. También prueban la pasarela contra un ThingsBoard falso: envío, cola sin conexión, RPC, umbral, la web de la pasarela y el escenario del simulador.

## Puesta en marcha paso a paso

Cada paso funciona por sí solo. No paséis al siguiente hasta que el anterior funcione.

### Paso 1: el M5 solo (bastón sin comunicaciones)

1. Conectad la unidad ToF al puerto A.
2. En UIFlow2, cread un proyecto en **modo Python** y pegad `m5/baston_m5.py`. Guardadlo en el M5 con el botón **descargar al dispositivo** de la WebTerminal (la cajita con flecha, a la derecha del ▶) y reiniciad el M5.
   - **No uséis el ▶ con este programa.** Es solo la herramienta de programación de UIFlow, que manda el código al M5 tecleándolo línea a línea (el programa del bastón no usa WiFi para nada). Con archivos largos pierde saltos de línea y salen errores aleatorios con `File "<stdin>"` (`invalid syntax`, `unexpected indent`, etc.).
   - Guardado así, el M5 arranca el bastón solo cada vez que se enciende.
3. **Antes de nada, comprobad el ToF.** Acercad la mano. La pantalla debe mostrar `Distancia: NN cm [NNN mm]`, y los pitidos y LEDs se aceleran al acercarse. A 5 cm o menos suena un único pitido continuo.
   - Si sale `Distancia: --` siempre, mirad la consola. Si aparece `[TOF] No disponible`, añadid la unidad ToF en el modo **bloques** de UIFlow, mirad en la pestaña **Python** el `import`, el constructor y el método que genera, y corregid la clase `SensorDistancia` para que coincidan.
   - **Calibración.** El programa lee la distancia en milímetros con `get_range()`. Poned una regla delante del sensor y comparad la medida de la pantalla con la real a 10, 20, 30 y 50 cm. Si falla por un factor, ajustad `TOF_ESCALA`; si falla siempre en los mismos centímetros, ajustad `TOF_OFFSET_CM`. Al arrancar, la consola muestra `get_range()` y `get_distance()`, que sirven para comprobar las unidades (`get_range()` en mm, `get_distance()` en cm).
   - Cuando esté calibrado, poned `TOF_DEBUG = False` para quitar los mm de la pantalla y los mensajes de la consola.
   - El umbral (a partir de qué distancia empieza a pitar) es de 100 cm por defecto. Se cambia desde la pasarela con `UMB,60` y el M5 se lo recuerda aunque se apague.
4. Probad los botones:
   - **C** corto: «Problema de la vía reportado».
   - **B** mantenido 2 s: «Ayuda pedida».
   - **A** mantenido 2 s (modo demo): pregunta «¿ESTÁS BIEN? Pulsa A», con pitidos y LEDs naranjas.
     - Si pulsáis **A**: «Caída cancelada».
     - Si esperáis 15 s: alarma roja y «aviso al familiar».
   - **A** 5 veces seguidas: apaga y enciende.
5. **Choque:** con algo a menos de 30 cm del ToF, dad un golpe seco al M5 (por encima de 2,5 g).
6. **Caída real:** golpe, giro brusco y dejarlo quieto tumbado 1,5 s. Hacedlo sobre un cojín. Si no salta, bajad `UMBRAL_IMPACTO_G` o `UMBRAL_GIRO_DPS`. Para el vídeo tenéis la caída simulada con A largo.

Sin conexión, los eventos se guardan en el M5 y la pantalla muestra `(sin enviar: N)` junto al estado del móvil. Si no hay ninguno pendiente, no aparece nada.

### Paso 2: M5 ↔ portátil por BLE (sin ThingsBoard)

```
cd pasarela
python pasarela.py --sin-tb
```

- Debe aparecer `[BLE] Conectado al baston`, y en el M5 `Movil: conectado`. Los eventos pendientes llegan solos.
- Cada botón pulsado sale en la consola como `[BLE] <- AV,3,0` y `[PASARELA] Evento: {...}`.
- Escribid `PITA,1` en la consola: el M5 pita en azul (modo «buscar mi bastón»). Con `PITA,0` para, y con `UMB,50` cambia el umbral (de 20 a 200 cm; fuera de ese rango la pasarela no lo envía). Para volver al de por defecto: `UMB,100`.

### Paso 3: portátil → ThingsBoard por HTTP (sin M5)

1. El dispositivo `Baston-JJ` ya está creado y su token ya está en `pasarela/token.txt`.
2. Ejecutad `python pasarela.py --sin-ble` y escribid mensajes como si fuerais el bastón:
   `CH,1,0,3.2,25` · `CA,2,0,F` · `AV,3,0` · `AY,4,0`
3. Comprobad que aparecen en **Última telemetría** de `Baston-JJ`.
4. Cortad la WiFi, escribid un evento (en la consola sale `Pendientes: 1`) y volved a conectar: se reenvía solo en unos 15 s. La cola en disco guarda hasta 500 eventos; si se llenara, descarta los más antiguos.

### Paso 4: todo junto

```
python pasarela.py
```

M5 → BLE → portátil → HTTP → ThingsBoard, y además los RPC del dashboard hacia el M5.

### Alternativa: la pasarela desde el navegador

En vez de la consola, se puede usar `pasarela_web.py`, que hace lo mismo que `pasarela.py` (usa su misma clase `Pasarela`) pero con una página web en **http://127.0.0.1:5000** (solo accesible desde el propio portátil):

```
python pasarela_web.py              # M5 por BLE + ThingsBoard
python pasarela_web.py --sin-tb     # sin nube
python pasarela_web.py --sin-ble    # sin M5: el bastón se simula desde la web
```

- Esquema bastón ↔ móvil ↔ nube: cada línea está en verde si esa conexión funciona y en gris si no.
- Cambiar el umbral (de 20 a 200 cm) y «buscar mi bastón».
- Botones para simular eventos del bastón (choque, caídas, aviso de vía, ayuda), aunque no esté el M5.
- Interruptor «Cobertura del móvil» para simular que se queda sin red y ver cómo se llena y se vacía la cola.
- Últimos eventos (y si están en la nube, en cola o solo como SMS), SMS al familiar y consola.

### Paso 5: ThingsBoard

Todo lo de la nube está descrito en `thingsboard/CONFIGURACION_THINGSBOARD.md`, y el dashboard en `thingsboard/GUIA_DASHBOARD_A_MANO.md` (o se importa del JSON).

En resumen:
- La pasarela solo dice qué pasó y dónde.
- ThingsBoard crea un *asset* por zona y cuenta en él los **usuarios distintos** con incidencias (choques, caídas y avisos de vía).
- Al llegar a 3, la zona pasa a conflictiva y salta su alarma. El ayuntamiento recibe una notificación con una propuesta de actuación.
- Cuando el ayuntamiento resuelve la zona (Clear), la zona vuelve a 0.

### Paso 6: datos de otros usuarios y la regla de los 3 usuarios distintos

```
python simulador_usuarios.py                          # escenario base: zonas verdes y naranjas
python simulador_usuarios.py --zona-conflictiva       # + una zona con 3 usuarios distintos
python simulador_usuarios.py --zona-conflictiva choque   # o caida, aviso_via, mixta
```

El escenario es **fijo**: siempre los mismos usuarios en las mismas zonas.
- Las zonas son las de 4 sitios del casco antiguo, separados entre 400 y 900 m:

  | Sitio | Zona | Escenario base |
  |---|---|---|
  | Plaza Circular | 37.992,-1.131 | 2 usuarios (naranja) |
  | Campus de La Merced | 37.989,-1.128 | 1 usuario (verde) |
  | Plaza de las Flores | 37.986,-1.133 | 2 usuarios (naranja) |
  | Catedral | 37.984,-1.129 | La zona conflictiva |

- El escenario base no lleva ninguna zona a 3 usuarios.
- `--zona-conflictiva` añade 3 usuarios distintos en la zona de la Catedral. Salta la alarma «Zona conflictiva» y llega la notificación al ayuntamiento.
- La **causa** decide qué incidencia domina en esa zona y, por tanto, qué propuesta hace ThingsBoard:

  | Causa | Propuesta |
  |---|---|
  | `aviso_via` (por defecto) | Revisar la vía |
  | `choque` | Retirar mobiliario y podar vegetación |
  | `caida` | Rebajar bordillos y reparar pavimento |
  | `mixta` | Inspección técnica (empate) |

  Todas las causas usan la misma zona. Para enseñar otra propuesta, primero borrad la alarma (Clear): la zona vuelve a 0 y la siguiente causa domina.

**Límite del plan gratuito:** ThingsBoard Cloud gratuito permite **5 assets**, y cada zona es uno. Si se pasa del límite, la rule chain no puede crear la zona y esos eventos no cuentan para ninguna (siguen guardándose en el bastón). Para no llegar nunca:
- la ubicación simulada de la pasarela recorre esos **4 sitios**: da un paseo de un minuto por cada uno (sin salir de su celda) y salta al siguiente, como si fuera en tranvía; la web de la pasarela muestra en qué sitio está;
- el simulador usa exactamente esas 4.

Así, por muchas pruebas que se hagan con el M5, todo cae siempre en las mismas 4 zonas. Si quedan zonas viejas de otras pruebas, borradlas (**Entities → Assets**, perfil `Zona`).

Como los usuarios son siempre los mismos, repetir el envío no sube la cuenta de usuarios distintos. Con `--sin-tb` solo se imprime lo que se enviaría.

## Guion sugerido para el vídeo

Antes de grabar, borrad los assets de zona en ThingsBoard (**Entities → Assets**, perfil `Zona`) para empezar de cero.

1. Arquitectura y reparto del diseño frente al prototipo.
2. Proximidad con el ToF: pitidos y LEDs.
3. Choque: aparece en la web de la pasarela y en la tabla de eventos del dashboard.
4. Caída simulada:
   - cancelada con A: se registra en ThingsBoard como `cancelada`;
   - otra sin cancelar: SMS al familiar en la web de la pasarela. Lo hace el «móvil» sin depender de la nube; la nube solo registra la caída.
5. Botón B → SMS al familiar por petición de ayuda. No sube a la nube, como dice el diseño.
6. «Buscar mi bastón» y cambio de umbral desde la web de la pasarela (la app del usuario).
7. Avisos con el M5. La pasarela pasa un minuto en cada sitio (Plaza Circular, La Merced, Plaza de las Flores, Catedral, y vuelta); la web muestra en cuál estáis. Cada evento del M5 suma al usuario `u-jj01` a esa zona, que sale **verde** en el mapa.
8. `python simulador_usuarios.py`: llegan otros usuarios. El escenario base pone 2 usuarios en la Plaza Circular y en la Plaza de las Flores, y 1 en La Merced.
   - Si el M5 dejó un evento en la Plaza Circular o en la Plaza de las Flores, esa zona llega a **3 usuarios distintos**: se pone roja y llega la notificación al ayuntamiento con la propuesta y el botón «Ver en el mapa». **El bastón real es uno de los tres.**
   - Las demás quedan verdes o naranjas.
   - Para que salga seguro, dejad al menos un aviso con el M5 en el primer minuto después de arrancar la pasarela (Plaza Circular).
9. `python simulador_usuarios.py --zona-conflictiva choque`: la zona de la Catedral también se vuelve conflictiva, con otra propuesta.
10. El ayuntamiento resuelve una zona (Clear en la tabla de alarmas): la zona vuelve a gris y el contador baja.
11. Robustez: quitar la cobertura desde la web de la pasarela (o apagar el BLE), generar eventos y ver que llegan después.
