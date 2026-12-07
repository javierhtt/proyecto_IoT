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
| `pasarela/simulador_usuarios.py` | Eventos de varios usuarios anónimos para el mapa y la regla de los 3 avisos. |
| `thingsboard/CONFIGURACION_THINGSBOARD.md` | Dispositivo, alarmas, notificaciones y dashboard. |
| `thingsboard/GUIA_DASHBOARD_A_MANO.md` | Paso a paso para montar el dashboard a mano. |
| `pruebas/` | Pruebas automáticas (en el PC, sin hardware). |
| `REFERENCIA_PROGRAMAS.md` | Qué hace cada comando, constante y función del M5 y de la pasarela. |
| `ENTORNO_Y_REPOSITORIO.md` | Cómo replicar el entorno en Linux y cómo subir el proyecto a git. |
| `docs/` | Imágenes de la memoria: arquitectura del diseño, arquitectura del prototipo y portada. |
| `Enunciado_Proyecto.pdf` | Enunciado de la asignatura. |

## Requisitos

- M5Stack Fire con UIFlow2 y la unidad **ToF VL53L0X** en el puerto A (rojo).
- Python 3.10 o superior con `bleak`: `pip install -r pasarela/requirements.txt`.
- Bluetooth activado en el portátil.

## Pruebas automáticas

```
python -m unittest discover -s pruebas -v
```

Comprueban la detección de choques y caídas, los botones, los estados del bastón (pregunta, alarma, apagado), los pitidos, el umbral guardado, la cola de eventos del M5 y el formato de los mensajes BLE. También prueban la pasarela contra un ThingsBoard falso: envío, cola sin conexión, contador de zonas, RPC, umbral y simulador.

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

### Paso 5: ThingsBoard

Las alarmas y las notificaciones ya están configuradas; están descritas en `thingsboard/CONFIGURACION_THINGSBOARD.md`. El dashboard se monta a mano con `thingsboard/GUIA_DASHBOARD_A_MANO.md`.

El conteo de avisos por zona lo hace la pasarela (clase `ContadorZonas`), no ThingsBoard.

### Paso 6: datos de otros usuarios y la regla de los 3 avisos

```
python simulador_usuarios.py --zona-conflictiva
```

Envía 12 eventos de 5 usuarios anónimos y, con `--zona-conflictiva`, 3 más: avisos de vía de tres usuarios distintos en la misma zona (15 en total). En la consola se ve `avisos en la zona: 1, 2, 3`, y al llegar a 3 saltan la alarma «Zona conflictiva» y el correo al ayuntamiento.

El contador cuenta **usuarios distintos**: si la misma persona avisa varias veces en una zona, cuenta una sola vez. Con `--sin-tb` solo se imprime lo que se enviaría.

## Guion sugerido para el vídeo

1. Arquitectura y reparto del diseño frente al prototipo.
2. Proximidad con el ToF: pitidos y LEDs.
3. Choque: aparece en la consola de la pasarela y en el dashboard.
4. Caída simulada:
   - cancelada con A: se registra en ThingsBoard como `cancelada`;
   - otra sin cancelar: `[SMS -> familiar]` en la consola de la pasarela (lo hace el «móvil») y alarma «Caída sin respuesta» en el dashboard.
5. Botón B → `[SMS -> familiar] Peticion de ayuda` en la consola; no sube a la nube, como dice el diseño. Botón C → aviso de vía.
6. «Buscar mi bastón»: escribid `PITA,1` en la consola de la pasarela (el botón de la app) o pulsad «BUSCAR BASTON» en el dashboard. El umbral se cambia con `UMB,50`.
7. Simulador `--zona-conflictiva` → alarma de zona → correo al ayuntamiento.
8. Robustez: apagar el BLE o la WiFi, generar eventos y ver que llegan después.
