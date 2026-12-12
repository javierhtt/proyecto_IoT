# Bastón inteligente para la accesibilidad urbana: prototipo

Proyecto final de Internet de Nueva Generación y Tratamiento de Datos (curso 2026/27).

```
 M5Stack Fire (bastón)  ──BLE GATT──►  Portátil = "móvil" (pasarela.py)  ──HTTP──►  ThingsBoard Cloud
  ToF + IMU + botones    ◄──BLE──────   ubicación simulada, cola offline  ◄──RPC───   dashboard, alarmas,
  pitidos, LEDs, pantalla                                                              centro de notificaciones
```

| Pieza | Papel |
|---|---|
| **M5 (bastón)** | Mide la distancia a los obstáculos, detecta choques y caídas, lee los botones y avisa con pitidos, LEDs y pantalla. Solo habla por BLE. Nunca usa WiFi. |
| **Pasarela (portátil)** | Hace de app del móvil. Recibe los eventos del M5, les añade ubicación, zona, usuario e identificador, avisa al familiar (SMS simulado), los sube a ThingsBoard y reenvía al M5 las órdenes de la app (teclado o web) y los RPC de ThingsBoard. |
| **ThingsBoard** | Guarda los datos, cuenta los usuarios distintos con incidencias en cada zona (un *asset* por zona), lanza la alarma de zona conflictiva, propone una actuación al ayuntamiento con una notificación y lo muestra todo en el dashboard. |

## Índice

1. [Estructura del proyecto](#1-estructura-del-proyecto)
2. [Instalación](#2-instalación)
3. [Puesta en marcha paso a paso](#3-puesta-en-marcha-paso-a-paso)
4. [El bastón (M5)](#4-el-bastón-m5)
5. [Protocolo BLE](#5-protocolo-ble)
6. [La pasarela](#6-la-pasarela)
7. [Simulador de usuarios](#7-simulador-de-usuarios)
8. [ThingsBoard](#8-thingsboard)
9. [Decisiones de diseño](#9-decisiones-de-diseño)
10. [Pruebas automáticas](#10-pruebas-automáticas)
11. [Guion sugerido para el vídeo](#11-guion-sugerido-para-el-vídeo)

---

## 1. Estructura del proyecto

| Archivo o carpeta | Contenido |
|---|---|
| `m5/baston_m5.py` | Firmware del M5 (UIFlow2 / MicroPython). Solo usa BLE. |
| `pasarela/pasarela.py` | Programa del portátil: BLE ↔ M5 y HTTP ↔ ThingsBoard. |
| `pasarela/pasarela_web.py` | La misma pasarela manejada desde una web local (Flask): esquema de conexiones, umbral, buscar bastón, simular eventos y cobertura. |
| `pasarela/templates/pasarela.html` | La página de esa web. |
| `pasarela/simulador_usuarios.py` | Escenario fijo de eventos de varios usuarios anónimos para el mapa y la regla de los 3 usuarios distintos por zona. |
| `pasarela/requirements.txt` | Dependencias de Python (`bleak` y `flask`). |
| `pruebas/` | Pruebas automáticas (en el PC, sin hardware). |
| `docs/` | Memoria e imágenes: arquitectura del diseño, arquitectura del prototipo y portada. |
| `Enunciado_Proyecto.pdf` | Enunciado de la asignatura. |

Archivos que **no** están en el repositorio (los deja fuera `.gitignore`):

| Archivo | Por qué no se sube | Quién lo crea |
|---|---|---|
| `pasarela/token.txt` | Es una credencial: el token del dispositivo `Baston-JJ` | A mano (apartado 2) |
| `pasarela/cola_eventos.json` | Datos locales de eventos pendientes de enviar | La pasarela, sola |
| `.venv/` | Entorno virtual de Python, distinto en cada equipo | `python3 -m venv .venv` |
| `__pycache__/`, `*.pyc` | Caché de Python | Python, solo |

---

## 2. Instalación

**Hardware:** M5Stack Fire con UIFlow2 y la unidad **ToF VL53L0X** en el puerto A (rojo).

**Portátil (Linux):** Python 3.10 o superior y Bluetooth. Desde la carpeta del proyecto:

```bash
sudo apt install python3 python3-venv bluez   # una sola vez
python3 -m venv .venv                          # una sola vez
source .venv/bin/activate                      # en cada terminal nueva; aparece (.venv) en el prompt
pip install -r pasarela/requirements.txt       # una sola vez
```

**Portátil (Windows, PowerShell):** Python 3.10 o superior y Bluetooth activado. Desde la carpeta del proyecto:

```powershell
py -m venv .venv                               # una sola vez (o: python -m venv .venv)
.\.venv\Scripts\Activate.ps1                   # en cada terminal nueva; aparece (.venv) en el prompt
pip install -r pasarela\requirements.txt       # una sola vez
```

Si la activación da un error de política de ejecución, ejecutad antes `Set-ExecutionPolicy -Scope Process Bypass`. Para salir del entorno: `deactivate`.

**Token de ThingsBoard.** La pasarela lo lee de `pasarela/token.txt` o de la variable de entorno `TB_TOKEN`. Es obligatorio salvo con `--sin-tb`. No va en el repositorio ni en capturas.

```bash
printf '%s' "EL_TOKEN" > pasarela/token.txt    # una línea, sin salto de línea
```

En Windows PowerShell, sin espacios ni salto de línea, o con la variable de entorno solo para esa terminal:

```powershell
Set-Content -NoNewline -Path pasarela\token.txt -Value "EL_TOKEN"
$env:TB_TOKEN = "EL_TOKEN"
```

La variable `TB_HOST` cambia el servidor (por defecto `https://eu.thingsboard.cloud`).

**Bluetooth en Linux.**

```bash
systemctl status bluetooth        # debe aparecer "active (running)"
sudo systemctl start bluetooth    # si no está activo
bluetoothctl list                 # debe aparecer un adaptador
```

`bleak` usa BlueZ por D-Bus y normalmente no necesita `sudo`. Si da error de permisos, ejecutadlo desde una sesión de escritorio normal, no por SSH. Sin adaptador Bluetooth, `--sin-ble` y el simulador funcionan igual.

**Bluetooth en Windows.** `bleak` no necesita BlueZ ni `sudo`: usa el Bluetooth de Windows, que debe estar activado. Para arrancar la pasarela: `cd pasarela` y `python pasarela_web.py` (o `python pasarela.py`, como en el apartado 3).

---

## 3. Puesta en marcha paso a paso

Cada paso funciona por sí solo. No paséis al siguiente hasta que el anterior funcione. Los comandos de la pasarela se ejecutan desde la carpeta `pasarela`, con el entorno activado.

### Paso 1: el M5 solo (bastón sin comunicaciones)

1. Conectad la unidad ToF al puerto A.
2. En UIFlow2, cread un proyecto en **modo Python** y pegad `m5/baston_m5.py`. Guardadlo en el M5 con el botón **descargar al dispositivo** de la WebTerminal (la cajita con flecha, a la derecha del ▶) y reiniciad el M5.
   - **No uséis el ▶ con este programa.** Manda el código al M5 tecleándolo línea a línea y, con archivos largos, pierde saltos de línea: salen errores aleatorios con `File "<stdin>"` (`invalid syntax`, `unexpected indent`, etc.).
   - Guardado así, el M5 arranca el bastón solo cada vez que se enciende.
3. **Antes de nada, comprobad el ToF.** Acercad la mano. La pantalla debe mostrar `Distancia: NN cm [NNN mm]`, y los pitidos y LEDs se aceleran al acercarse. A 5 cm o menos suena un único pitido continuo.
   - Si sale `Distancia: --` siempre, mirad la consola. Si aparece `[TOF] No disponible`, añadid la unidad ToF en el modo **bloques** de UIFlow, mirad en la pestaña **Python** el `import`, el constructor y el método que genera, y corregid la clase `SensorDistancia` para que coincidan.
   - **Calibración.** El programa lee la distancia en milímetros con `get_range()`. Poned una regla delante del sensor y comparad con la medida real a 10, 20, 30 y 50 cm. Si falla por un factor, ajustad `TOF_ESCALA`; si falla siempre en los mismos centímetros, ajustad `TOF_OFFSET_CM`. Al arrancar, la consola muestra `get_range()` (mm) y `get_distance()` (cm) para comprobar las unidades.
   - Cuando esté calibrado, poned `TOF_DEBUG = False` para quitar los mm de la pantalla y los mensajes de la consola.
   - El umbral (a partir de qué distancia empieza a pitar) es de 100 cm por defecto. Se cambia desde la pasarela con `UMB,60` y el M5 lo recuerda aunque se apague.
4. Probad los botones (apartado 4.2):
   - **C** corto: «Problema de la vía reportado».
   - **B** mantenido 2 s: «Ayuda pedida».
   - **A** mantenido 2 s (modo demo): pregunta «¿ESTÁS BIEN? Pulsa A», con pitidos y LEDs naranjas. Si pulsáis **A**: «Caída cancelada». Si esperáis 15 s: alarma roja y «aviso al familiar».
   - **A** 5 veces seguidas: apaga y enciende.
5. **Choque:** con algo a menos de 30 cm del ToF, dad un golpe seco al M5 (por encima de 2,5 g).
6. **Caída real:** golpe, giro brusco y dejarlo quieto tumbado 1,5 s. Hacedlo sobre un cojín. Si no salta, bajad `UMBRAL_IMPACTO_G` o `UMBRAL_GIRO_DPS`. Para el vídeo tenéis la caída simulada con A largo.

Sin conexión, los eventos se guardan en el M5 y la pantalla muestra `(sin enviar: N)` junto al estado del móvil.

### Paso 2: M5 ↔ portátil por BLE (sin ThingsBoard)

```bash
python pasarela.py --sin-tb
```

- Debe aparecer `[BLE] Conectado al baston`, y en el M5 `Movil: conectado`. Los eventos pendientes llegan solos.
- Cada botón pulsado sale en la consola como `[BLE] <- AV,3,0` y `[PASARELA] Evento: {...}`.
- Escribid `PITA,1` en la consola: el M5 pita en azul («buscar mi bastón»). `PITA,0` lo para y `UMB,50` cambia el umbral (de 20 a 200 cm; fuera de ese rango la pasarela no lo envía). Para volver al de por defecto: `UMB,100`.

### Paso 3: portátil → ThingsBoard por HTTP (sin M5)

1. Comprobad que el token de `Baston-JJ` está en `pasarela/token.txt`.
2. Ejecutad `python pasarela.py --sin-ble` y escribid mensajes como si fuerais el bastón:
   `CH,1,0,3.2,25` · `CA,2,0,F` · `AV,3,0` · `AY,4,0`
3. Comprobad que aparecen en **Última telemetría** de `Baston-JJ`.
4. Cortad la WiFi, escribid un evento (en la consola sale `Pendientes: 1`) y volved a conectar: se reenvía solo en unos 15 s.

### Paso 4: todo junto

```bash
python pasarela.py           # o, con interfaz web: python pasarela_web.py
```

M5 → BLE → portátil → HTTP → ThingsBoard, y además los RPC hacia el M5.

### Paso 5: ThingsBoard y otros usuarios

La configuración de la nube está en el apartado 8. Para llenar el mapa y probar la regla de los 3 usuarios distintos, usad el simulador (apartado 7).

---

## 4. El bastón (M5)

`m5/baston_m5.py`, para UIFlow2 / MicroPython.

### 4.1 Qué hace

- **Proximidad.** El ToF mide la distancia. Dentro del umbral pita y enciende LEDs (verde 1-3, naranja 4-7, rojo 8-10). Cuanto más cerca, más rápido pita y más LEDs. A 5 cm o menos, pitido continuo.
- **Choque.** Un golpe fuerte con un obstáculo muy cerca justo antes.
- **Caída.** Un golpe, un giro brusco y quedarse quieto tumbado.
- **Botones.** Cancelar una caída, pedir ayuda, reportar un problema, apagar y encender.
- **Buscar mi bastón.** Pita y parpadea en azul durante 60 s cuando se lo piden desde el móvil.
- **Sin conexión.** Si no hay móvil, guarda hasta 30 eventos (si hay más, se pierde el más antiguo) y los envía al reconectarse, con su antigüedad para conservar la hora real.

### 4.2 Botones y estados

| Botón | Gesto | Qué hace | Estado necesario |
|---|---|---|---|
| **A** | Corto | Cancela la caída: manda `CA,C` y vuelve a ACTIVO | PREGUNTA |
| **A** | 5 cortos en 3 s | Apaga el bastón si está activo, o lo enciende si está apagado | Cualquiera menos PREGUNTA |
| **A** | Largo (2 s) | **Solo con `MODO_DEMO = True`.** Simula una caída para el vídeo | ACTIVO |
| **B** | Largo (2 s) | Pide ayuda: manda `AY`, pitido y «Ayuda pedida» | Cualquiera menos APAGADO |
| **C** | Corto | Reporta un problema de la vía: manda `AV`, pitido y mensaje | ACTIVO |

| Estado | Pantalla | Qué ocurre |
|---|---|---|
| **ACTIVO** | «Baston activo» | Funcionamiento normal: mide, detecta, pita |
| **PREGUNTA** | «ESTAS BIEN? Pulsa A» | LEDs naranjas y un pitido cada segundo. Si se pulsa A en menos de 15 s, se cancela. Si no, manda `CA,F` y pasa a ALARMA |
| **ALARMA** | «AVISANDO AL FAMILIAR» | LEDs rojos y pitidos durante 8 s, para alertar a la gente cercana. Después vuelve a ACTIVO |
| **APAGADO** | «APAGADO (5x A enciende)» | Sin pitidos ni detección. Solo atiende las 5 pulsaciones de A (y «buscar mi bastón») |

La pantalla muestra además la distancia (`--` si no hay nada), el umbral, el estado del móvil con los eventos sin enviar, el último suceso en amarillo y una chuleta de botones.

### 4.3 Cómo detecta choques y caídas

La clase `Detector` recibe una muestra de la IMU cada 20 ms y una del ToF cada 60 ms:

1. **Aprende la posición normal.** Mientras el bastón está tranquilo (aceleración ≈ 1 g y poco giro), promedia la dirección de la gravedad.
2. **Detecta un impacto**: la aceleración pasa de 2,5 g. Tras cada evento hay 2 s refractarios para no duplicarlo.
3. Si en los últimos 600 ms hubo un obstáculo a menos de 30 cm, es un **choque** (con su intensidad y distancia).
4. Si no, queda como **posible caída**: guarda el giro máximo y espera que el bastón se quede quieto 1,5 s. Si el giro máximo fue de 180 °/s o más **y** la gravedad está a 50° o más de la posición normal, es una **caída**. Si pasan más de 4,5 s sin que ocurra, se descarta.

Las lecturas del ToF pasan por un filtro de mediana de 3, para que una medida suelta errónea no haga pitar. `get_range()` devuelve **-1 mm** cuando no obtiene medida válida (nada dentro del alcance, superficie negra mate, cristal o espejo, menos de ~3 cm o mucha luz solar): el programa lo trata como «nada delante».

### 4.4 Constantes que se suelen tocar

Están al principio del archivo.

| Constante | Valor | Significado |
|---|---|---|
| `MODO_DEMO` | `True` | A largo = simular caída |
| `UMBRAL_AVISO_CM` | 100 | Distancia a la que empieza a pitar por defecto |
| `TOF_ESCALA`, `TOF_OFFSET_CM` | 1.0, 0.0 | Calibración del ToF |
| `TOF_DEBUG` | `True` | Muestra mm en la pantalla y las medidas en la consola |
| `UMBRAL_IMPACTO_G` | 2.5 | Aceleración que cuenta como impacto |
| `UMBRAL_CHOQUE_CM` | 30 | Obstáculo «muy cerca» para que el impacto sea un choque |
| `UMBRAL_GIRO_DPS` | 180 | Giro brusco tras el impacto (grados/s) |
| `QUIETUD_MS` | 1500 | Tiempo quieto para confirmar la caída |
| `ANGULO_TUMBADO` | 50 | Grados respecto a la posición normal para considerarlo tumbado |
| `TIEMPO_PREGUNTA_MS` | 15000 | Tiempo del «¿estás bien?» |
| `MAX_PENDIENTES` | 30 | Eventos que se guardan sin móvil |

---

## 5. Protocolo BLE

El M5 se anuncia como `Baston-JJ` con el servicio `BA570000-1234-5678-9ABC-0123456789AB` y dos características. Los mensajes son texto de 20 bytes como máximo, para que quepan en un paquete.

| Característica | UUID | Sentido |
|---|---|---|
| Eventos | `BA570001-…` | M5 → pasarela (NOTIFY) |
| Órdenes | `BA570002-…` | pasarela → M5 (WRITE) |

**Eventos (M5 → pasarela).** Formato `TIPO,seq,edad[,campos]`. `seq` es un contador de eventos (0-999); `edad`, los segundos que el evento esperó en el M5 sin móvil (máximo 999), con los que la pasarela calcula la hora real.

| Mensaje | Significado |
|---|---|
| `CH,seq,edad,g,cm` | Choque: intensidad del golpe y distancia del obstáculo |
| `CA,seq,edad,C` o `F` | Caída: `C` = cancelada; `F` = sin respuesta, hay que avisar al familiar |
| `AV,seq,edad` | Aviso de problema en la vía (botón C) |
| `AY,seq,edad` | Petición de ayuda (botón B largo) |

**Órdenes (pasarela → M5).**

| Mensaje | Efecto |
|---|---|
| `PITA,1` / `PITA,0` | Activa o desactiva «buscar mi bastón» |
| `UMB,<cm>` | Cambia el umbral de proximidad (20-200 cm). El M5 lo guarda y lo recuerda aunque se apague |

---

## 6. La pasarela

`pasarela/pasarela.py` hace lo que en el diseño hace la app del móvil.

### 6.1 Qué hace

1. Recibe por BLE los eventos del bastón.
2. Les añade ubicación (simulada), zona, usuario anónimo (`u-jj01`) e identificador de evento.
3. Avisa al familiar con un SMS simulado en la consola si una caída no se cancela o si se pide ayuda.
4. Sube a ThingsBoard los choques, las caídas y los avisos de vía.
5. Si no hay conexión, guarda los eventos en `cola_eventos.json` (hasta 500; si se llena, descarta los más antiguos) y los reintenta cada 15 s, en orden y con su hora original. Si ThingsBoard recibiera un evento y se perdiera su confirmación, ese evento podría llegar repetido.
6. **No cuenta nada por zona**: los usuarios distintos los cuenta ThingsBoard, que recibe los eventos de todos los usuarios.
7. Atiende los RPC de ThingsBoard (`buscar_baston`, `set_umbral`, `get_umbral`) por *long polling* y se los pasa al M5. Así recibe órdenes sin abrir puertos en el portátil.

| Evento | SMS al familiar | Sube a ThingsBoard |
|---|---|---|
| Choque | No | Sí |
| Caída cancelada | No | Sí (resultado `cancelada`) |
| Caída sin respuesta | **Sí** | Sí (cuenta para su zona; no hay alarma de caída en la nube) |
| Aviso de vía | No | Sí (cuenta para su zona) |
| Petición de ayuda | **Sí** | **No**, como dice el diseño |

### 6.2 Uso

| Comando | Qué hace |
|---|---|
| `python pasarela.py` | Todo junto: BLE con el M5, ThingsBoard, RPC y reintentos |
| `python pasarela.py --sin-tb` | Solo BLE: imprime los eventos del M5 sin subir nada |
| `python pasarela.py --sin-ble` | Sin M5: se escriben a mano mensajes del bastón (`CH,1,0,3.2,25`, `CA,2,0,F`, `AV,3,0`, `AY,4,0`) y se suben |

Con el M5 conectado, en la consola se pueden escribir las órdenes `PITA,1`, `PITA,0` y `UMB,60`: son los «botones de la app». Para salir, `Ctrl+C`.

Mensajes de la consola: `[BLE]` (conexión y mensajes con el M5), `[PASARELA] Evento` (evento completado con ubicación y zona), `[SMS -> familiar …]`, `[TB]` (envíos y cola) y `[RPC]` (órdenes de ThingsBoard).

### 6.3 Ubicación simulada y zonas

- La zona es una celda de una cuadrícula de 0,001° (unos 110 × 90 m). La pasarela envía el **centro** de la celda como texto (`37.992,-1.131`), y ThingsBoard lo usa para crear o buscar el asset `Zona 37.992,-1.131` y dibujarla en el mapa.
- La persona simulada recorre **4 sitios** del casco antiguo, separados entre 400 y 900 m: Plaza Circular, Campus de La Merced, Plaza de las Flores y Catedral. En cada uno da un paseo de un minuto (4 puntos, uno cada 15 s) sin salir de su celda, y luego «salta» al siguiente, como si fuera en tranvía. Así no pasa por otras celdas, que gastarían assets (apartado 9).
- Cada evento se coloca en el punto donde estaba la persona a la hora real del evento.

### 6.4 La pasarela desde el navegador

`pasarela_web.py` reutiliza la clase `Pasarela`, pero se maneja desde **http://127.0.0.1:5000** (solo accesible desde el propio portátil):

```bash
python pasarela_web.py              # M5 por BLE + ThingsBoard
python pasarela_web.py --sin-tb     # sin nube
python pasarela_web.py --sin-ble    # sin M5: el bastón se simula desde la web
python pasarela_web.py --puerto N   # otro puerto
```

- Esquema bastón ↔ móvil ↔ nube: cada línea está en verde si esa conexión funciona y en gris si no.
- Cambiar el umbral y «buscar mi bastón».
- Botones para simular eventos del bastón (choque, caídas, aviso de vía, ayuda), aunque no esté el M5.
- Interruptor «Cobertura del móvil» para simular que se queda sin red y ver cómo se llena y se vacía la cola.
- Últimos eventos (en la nube, en cola o solo como SMS), SMS al familiar, sitio actual del recorrido y consola.

Por dentro hay dos hilos: el de `asyncio`, con las mismas tareas que `pasarela.py`, y el de Flask, que le pasa las órdenes para el bastón con `run_coroutine_threadsafe`.

---

## 7. Simulador de usuarios

`pasarela/simulador_usuarios.py` finge ser otras personas para llenar el mapa y probar la regla de los 3 usuarios distintos. Solo usa HTTP y el mismo dispositivo `Baston-JJ`; los eventos se distinguen por el campo `usuario`.

```bash
python simulador_usuarios.py --sin-tb                    # solo imprime lo que enviaría
python simulador_usuarios.py                             # escenario base: zonas verdes y naranjas
python simulador_usuarios.py --zona-conflictiva          # + una zona con 3 usuarios distintos
python simulador_usuarios.py --zona-conflictiva choque   # o caida, aviso_via, mixta
python simulador_usuarios.py --pausa N                   # segundos entre envíos (por defecto 1)
```

El escenario es **fijo**: siempre los mismos usuarios en las mismas zonas, así la demo sale igual cada vez. Repetir el envío no sube la cuenta de usuarios distintos.

| Sitio | Zona | Escenario base |
|---|---|---|
| Plaza Circular | 37.992,-1.131 | 2 usuarios (naranja) |
| Campus de La Merced | 37.989,-1.128 | 1 usuario (verde) |
| Plaza de las Flores | 37.986,-1.133 | 2 usuarios (naranja) |
| Catedral | 37.984,-1.129 | La zona conflictiva |

- El escenario base no lleva ninguna zona a 3 usuarios. La Plaza Circular es donde está la pasarela el primer minuto después de arrancar: si el M5 deja un evento ahí, el escenario base la vuelve conflictiva.
- `--zona-conflictiva` añade 3 usuarios distintos en la Catedral. El tercero va el **último**: la alarma salta con él y, para entonces, la zona ya tiene todas sus incidencias, así que la propuesta se calcula con ellas.
- La **causa** decide qué incidencia domina y, por tanto, la propuesta:

  | Causa | Propuesta |
  |---|---|
  | `aviso_via` (por defecto) | Revisar la vía |
  | `choque` | Retirar mobiliario y podar vegetación |
  | `caida` | Rebajar bordillos y reparar pavimento |
  | `mixta` | Inspección técnica (empate) |

  Todas usan la misma zona. Para enseñar otra propuesta, primero borrad la alarma (Clear): la zona vuelve a 0 y la siguiente causa domina.
- Con `--pausa` menor de 0,5 s la nube puede perder alguna cuenta (ver la limitación del apartado 8.3).

---

## 8. ThingsBoard

Servidor: ThingsBoard Cloud EU (`https://eu.thingsboard.cloud`), versión PE 4.4. Nombres de menú en inglés, como en la interfaz.

```
Pasarela ──HTTP──► Baston-JJ (dispositivo)
                      │ telemetría de cada evento
                      ▼
               Root Rule Chain ── Save Timeseries ──► rule chain "Zonas"
                      │                                  │ crea o busca el asset "Zona <lat,lon>"
                      │                                  │ y actualiza su recuento de usuarios distintos
                      │                                  ▼
                      │                         Asset "Zona …" (perfil Zona)
                      │                                  │ usuarios_distintos ≥ 3
                      │                                  ▼
                      │                         Alarma "Zona conflictiva"
                      │◄──── Alarm Created / Alarm Cleared ┘
                      ▼
            rule chain "Ayuntamiento"
               ├─ creada: elige la propuesta → notificación Web al ayuntamiento + la guarda en la zona
               └─ borrada (Clear): la zona vuelve a 0
```

La pasarela solo dice qué pasó, dónde y a qué usuario anónimo. La nube cuenta usuarios distintos por zona, decide cuándo una zona es conflictiva y avisa al ayuntamiento. Así el conteo junta los eventos de **todos** los usuarios, y no solo los de un móvil.

### 8.1 Perfil y dispositivo

- **Perfil de dispositivo `Baston`**, sin reglas de alarma.
- **Dispositivo `Baston-JJ`** (perfil `Baston`), con credenciales de tipo **Access token**.

Telemetría que envía la pasarela (`POST /api/v1/{token}/telemetry`):

| Clave | Cuándo | Ejemplo |
|---|---|---|
| `evento` | siempre | `choque`, `caida`, `aviso_via` |
| `latitude`, `longitude` | siempre | `37.9917`, `-1.1312` |
| `zona` | siempre | `37.992,-1.131` (centro de la celda) |
| `usuario`, `id_evento` | siempre | `u-jj01`, `u-jj01-7-1765...` |
| `intensidad_g`, `distancia_cm` | choque | `3.2`, `25` |
| `resultado` | caída | `cancelada`, `aviso_familiar` |

Atributos de cliente (`POST /api/v1/{token}/attributes`):

| Atributo | Cuándo |
|---|---|
| `pasarela: "portatil"`, `baston_conectado: false` | Al arrancar la pasarela |
| `baston_conectado: true` | Al conectarse el M5 |
| `baston_conectado: false`, `ultima_latitude`, `ultima_longitude` | Al desconectarse el M5: dónde se perdió la conexión |

**RPC** (`GET /api/v1/{token}/rpc`): `buscar_baston` (→ `PITA,1`/`PITA,0`), `set_umbral` (→ `UMB,<cm>`) y `get_umbral` (último umbral mandado desde la pasarela; vale 100 hasta que se manda uno). El dashboard no tiene botones RPC, pero se podrían añadir sin tocar código.

### 8.2 Perfil de asset `Zona` y su alarma

Cada zona es un **asset** con el perfil `Zona`, llamado `Zona <lat,lon>`. No se crean a mano: los crea la rule chain `Zonas` cuando llega el primer evento de esa zona.

**Asset profiles → `Zona`** (sin rule chain propia) → **Alarm rules** → `Zona conflictiva`:

| Argumento | Clave (latest telemetry) |
|---|---|
| `usuarios` | `usuarios_distintos` |
| `zona` | `zona` |
| `choques` | `choques` |
| `caidas` | `caidas` |
| `avisos` | `avisos` |

- **Condición**: `usuarios >= 3`. Gravedad **Major**. Siempre activa.
- **Additional info**: `Zona ${zona}: ${usuarios} usuarios distintos con incidencias (${choques} choques, ${caidas} caidas, ${avisos} avisos de via)`. Se escribe al crearse la alarma y no se reescribe al actualizarse.
- **Sin condición de borrado**: la borra el ayuntamiento a mano (Clear) cuando resuelve el problema.

Telemetría de cada zona: `zona`, `usuarios` (lista separada por comas), `usuarios_distintos`, `choques`, `caidas`, `avisos`, `ultimo_evento`, `latitude` y `longitude` (centro de la celda), `perimetro` (las 4 esquinas, para el mapa) y `propuesta` y `motivo` (solo mientras la alarma está activa).

### 8.3 Rule chain `Zonas`

**Root Rule Chain**: nodo `Save Timeseries` —Success→ nodo *rule chain* `Zonas`.

| # | Nodo | Configuración |
|---|---|---|
| 1 | Filter → script `Es incidencia` | Ver script |
| 2 | Action → create relation `Crear o buscar zona` | From originator to target entity · tipo `IncidenciaEn` · Asset · nombre `Zona $[zona]` · perfil `Zona` · crear si no existe ✅ · cambiar originador ✅ · quitar relaciones ❌ |
| 3 | Enrichment → originator attributes `Leer estado zona` | Latest telemetry `usuarios, choques, caidas, avisos` → Metadata · sin fallo si faltan · sin timestamp |
| 4 | Transformation → script `Contar usuarios e incidencias` | Ver script |
| 5 | Action → save time series `Guardar zona` | **Use server timestamp ✅** |

Conexiones: Input → 1 —True→ 2 —Success→ 3 —Success→ 4 —Success→ 5.

- Desde el nodo 2, el *originator* del mensaje ya no es el bastón, sino el asset de la zona. Por eso los nodos 3 y 5 leen y escriben en la zona.
- Con la hora del servidor en el nodo 5, la zona guarda la hora de llegada. Si guardara la del evento, un evento antiguo sacado de la cola de la pasarela podría quedar «antes» del estado actual y no contar como último valor.

Nodo 1:
```js
return (msg.evento === 'choque' || msg.evento === 'caida' || msg.evento === 'aviso_via')
    && !!msg.zona && !!msg.usuario;
```

Nodo 4:
```js
// Estado anterior de la zona (vacio si es nueva). Los metadatos siempre son texto.
var lista = metadata.usuarios ? metadata.usuarios.split(',') : [];
function numero(valor) {
    var n = parseInt(valor, 10);
    return isNaN(n) ? 0 : n;
}
var choques = numero(metadata.choques);
var caidas = numero(metadata.caidas);
var avisos = numero(metadata.avisos);

// Cada usuario cuenta una sola vez por zona
if (lista.indexOf(msg.usuario) === -1) {
    lista.push(msg.usuario);
}
if (msg.evento === 'choque') { choques++; }
if (msg.evento === 'caida') { caidas++; }
if (msg.evento === 'aviso_via') { avisos++; }

// La zona es "lat,lon" del CENTRO de su celda de 0.001 grados (ver zona_de en pasarela.py)
var centro = msg.zona.split(',');
var lat = parseFloat(centro[0]);
var lon = parseFloat(centro[1]);

// Esquinas de la celda, para dibujarla como poligono en el mapa
var m = 0.0005;
function r(x) { return parseFloat(x.toFixed(4)); }
var perimetro = [
    [r(lat - m), r(lon - m)],
    [r(lat - m), r(lon + m)],
    [r(lat + m), r(lon + m)],
    [r(lat + m), r(lon - m)]
];

var estado = {
    zona: msg.zona,
    usuarios: lista.join(','),
    usuarios_distintos: lista.length,
    choques: choques,
    caidas: caidas,
    avisos: avisos,
    ultimo_evento: msg.evento,
    latitude: lat,
    longitude: lon,
    perimetro: JSON.stringify(perimetro)
};
return {msg: estado, metadata: metadata, msgType: msgType};
```

**Limitación.** El nodo lee el estado de la zona, lo modifica y lo guarda. Si llegan dos eventos de la misma zona casi a la vez, los dos pueden leer el mismo estado y uno se pierde. Con un bastón real no pasa, y el simulador espera 1 s entre envíos. En un despliegue real se resolvería con un campo calculado o una base de datos con escritura atómica.

### 8.4 Centro de notificaciones y rule chain `Ayuntamiento`

**Destinatario** `Ayuntamiento`: Platform users → Tenant administrators (la cuenta hace de ayuntamiento).

**Plantilla** `Propuesta al ayuntamiento`: tipo *Rule node*, solo **Web**.
- **Asunto**: `Zona conflictiva ${zona}`
- **Mensaje**: `${usuarios_distintos} usuarios distintos han tenido incidencias en esta zona (${desglose}). Causa más probable: ${motivo}. Actuación propuesta: ${propuesta} Se recomienda una inspección técnica antes de actuar.`
- **Icono**: `report_problem` en naranja.
- **Botón** «Ver en el mapa» → Open URL `${mapa}`, que abre OpenStreetMap en la zona.

No hay regla de notificación (*Rules*): el aviso lo manda la rule chain. Si además se creara una regla, llegaría dos veces.

**Root Rule Chain**: `Message Type Switch` —**Alarm Created** + **Alarm Cleared** (las dos etiquetas en la misma conexión)→ nodo *rule chain* `Ayuntamiento`.

| # | Nodo | Configuración |
|---|---|---|
| 1 | Filter → script `Es zona conflictiva` | `return msg.type === 'Zona conflictiva';` |
| 2 | Filter → message type switch `Creada o borrada` | |
| 3 | Enrichment → originator attributes `Leer datos de la zona` | Latest telemetry `zona, usuarios_distintos, choques, caidas, avisos, latitude, longitude` → Metadata |
| 4 | Transformation → script `Elegir propuesta` | Ver script |
| 5 | External → send notification `Avisar al ayuntamiento` | Plantilla `Propuesta al ayuntamiento`, destinatario `Ayuntamiento` |
| 6 | Transformation → script `Preparar propuesta` | Ver script |
| 7 | Transformation → script `Reiniciar zona` | Ver script |
| 8 | Action → save time series `Guardar en la zona` | **Use server timestamp ✅** |

Conexiones:
- Input → 1 —True→ 2.
- Por **Alarm Created**: 2 → 3 —Success→ 4; desde 4 —Success→ 5 y 4 —Success→ 6 —Success→ 8.
- Por **Alarm Cleared**: 2 → 7 —Success→ 8.

«Alarm Updated» no se conecta a propósito: mientras la alarma está activa, los avisos nuevos de la zona solo la actualizan, sin mandar más notificaciones.

Nodo 4:
```js
// Propuesta segun el tipo de incidencia que mas se repite en la zona.
// Es una deduccion: el sistema sabe DONDE y COMO tropiezan los usuarios,
// no la causa exacta, que debe confirmar un tecnico sobre el terreno.
var choques = parseInt(metadata.choques, 10) || 0;
var caidas = parseInt(metadata.caidas, 10) || 0;
var avisos = parseInt(metadata.avisos, 10) || 0;

var maximo = Math.max(choques, caidas, avisos);
var empatados = [choques, caidas, avisos].filter(function (n) { return n === maximo; }).length;

if (empatados > 1) {
    metadata.motivo = 'incidencias de varios tipos, sin una causa dominante';
    metadata.propuesta = 'Realizar una inspección técnica de la zona para localizar obstáculos '
        + 'y revisar el estado del pavimento.';
} else if (choques === maximo) {
    metadata.motivo = 'choques con obstáculos en el itinerario peatonal';
    metadata.propuesta = 'Retirar o reubicar el mobiliario urbano que invade el paso '
        + '(bolardos, señales, terrazas) y podar la vegetación que invade la acera.';
} else if (caidas === maximo) {
    metadata.motivo = 'caídas de peatones';
    metadata.propuesta = 'Rebajar los bordillos de los pasos de peatones y reparar el pavimento '
        + '(baldosas sueltas, desniveles).';
} else {
    metadata.motivo = 'avisos de los propios usuarios';
    metadata.propuesta = 'Revisar la vía: obras sin señalizar, aceras estrechas u obstáculos temporales.';
}

metadata.desglose = choques + ' choques, ' + caidas + ' caídas y ' + avisos + ' avisos de usuarios';
metadata.mapa = 'https://www.openstreetmap.org/?mlat=' + metadata.latitude + '&mlon=' + metadata.longitude
    + '#map=19/' + metadata.latitude + '/' + metadata.longitude;

return {msg: msg, metadata: metadata, msgType: msgType};
```

Nodo 6:
```js
// Guardamos la propuesta en la zona para enseñarla en el dashboard
return {
    msg: {propuesta: metadata.propuesta, motivo: metadata.motivo},
    metadata: metadata,
    msgType: 'POST_TELEMETRY_REQUEST'
};
```

Nodo 7:
```js
// El ayuntamiento ha resuelto la zona: empieza a contar de cero
return {
    msg: {usuarios: '', usuarios_distintos: 0, choques: 0, caidas: 0, avisos: 0,
          propuesta: '', motivo: ''},
    metadata: metadata,
    msgType: 'POST_TELEMETRY_REQUEST'
};
```

### 8.5 Dashboard `Bastón - Ayuntamiento`

Está pensado para el ayuntamiento y **no tiene botones RPC**. Esto es lo que hay que saber para montarlo o revisarlo a mano.

```
┌ Zonas conflictivas activas ┬ Zonas con incidencias ┬ Bastón conectado ┐
├──────────────── Mapa: zonas (cuadrados de color) + último evento ────────────────┤
├──────────────────────────────── Leyenda ────────────────────────────────┤
├────────── Estado de las zonas ──────────┬──────── Avisos al ayuntamiento ────────┤
├────────────────────────────── Eventos del bastón ──────────────────────────────┤
```

**Alias** (un alias le dice a los widgets de qué entidades leer):
- `Baston`: **Single entity** → Device → `Baston-JJ`.
- `Zonas`: **Asset type** → `Zona`, con **Resolve as multiple entities** marcado. Sin esa casilla, el alias se queda con una sola zona. Con el filtro por tipo entran también las zonas que se creen en el futuro.

| Widget | Qué muestra | Alias | Detalles |
|---|---|---|---|
| *Alarm count* | Zonas conflictivas activas | `Zonas` | Solo **Active**, tipo `Zona conflictiva` |
| *Entity count* | Zonas con incidencias registradas | `Zonas` | Solo crece: una zona resuelta sigue existiendo, con sus contadores a 0 |
| *Markdown/HTML Card* | Bastón conectado | `Baston` | Atributo `baston_conectado` y función de abajo. No se usa una *Value card* porque no tiene diseño horizontal |
| *Map* | Zonas coloreadas y último evento del bastón | `Zonas` y `Baston` | Ver abajo |
| *HTML Card* | Leyenda de colores | — | Ver abajo |
| *Entities table* | Zona, usuarios distintos, choques, caídas, avisos y propuesta | `Zonas` | Claves *Timeseries* |
| *Alarms table* | Alarmas `Zona conflictiva`; desde aquí se hace Clear | `Zonas` | Con el alias `Baston` saldría vacía: la alarma es de cada zona. Todos los estados, con *acknowledge* y *clear* |
| *Timeseries table* | Historial de eventos del bastón | `Baston` | `evento`, `usuario`, `zona`, `resultado`, `intensidad_g`, `distancia_cm`. Agregación **None** (con *Average* las columnas de texto salen vacías) |

La ventana de tiempo del dashboard afecta también a la tabla y al contador de alarmas: dejadla en los últimos 7 días.

Tarjeta «Bastón conectado» (**Use markdown/HTML value function**, título oculto):
```js
var fila = data && data[0] ? data[0] : {};
var v = fila['baston_conectado'];
var ok = (v === true || v === 'true');
var color = ok ? '#43a047' : '#e53935';
var texto = ok ? 'Sí' : 'No';
return '<div style="display:flex; align-items:center; height:100%; padding:0 12px; gap:14px;">'
     + '<div style="width:36px; height:36px; border-radius:6px; background:' + color + '; color:white;'
     + ' display:flex; align-items:center; justify-content:center; font-size:20px;">&#x2B24;</div>'
     + '<span style="flex:1; color:#555; font-size:14px;">Bastón conectado</span>'
     + '<span style="font-size:22px; color:' + color + ';">' + texto + '</span>'
     + '</div>';
```

**Mapa.** Se usa el widget *Map* porque enseña el estado actual de cada entidad (*Route map* y *Trip map* enseñan caminos en el tiempo; *Image map*, entidades sobre un plano). Provider OpenStreet, zoom `16`, centro `37.988,-1.1305` (en medio de los 4 sitios), sin ajuste automático a los datos.
- **Polygons** (las zonas): alias `Zonas`, clave `perimetro` de tipo **Timeseries** (por defecto pone `perimeter`). Claves adicionales `zona`, `usuarios_distintos`, `choques`, `caidas`, `avisos`, `propuesta`. Label `${usuarios_distintos:0}`. Tooltip `<b>Zona ${zona}</b><br/>${usuarios_distintos} usuarios distintos<br/>${choques} choques · ${caidas} caídas · ${avisos} avisos<br/><i>${propuesta}</i>`. Color de relleno en modo **Function**:
  ```js
  var n = parseInt(data.usuarios_distintos, 10) || 0;
  if (n >= 3) { return 'rgba(229, 57, 53, 0.5)'; }   // rojo: conflictiva
  if (n === 2) { return 'rgba(251, 140, 0, 0.5)'; }  // naranja: a punto
  if (n === 1) { return 'rgba(67, 160, 71, 0.4)'; }  // verde: un usuario
  return 'rgba(158, 158, 158, 0.3)';                 // gris: resuelta
  ```
- **Markers** (el bastón): alias `Baston`, `latitude`/`longitude` de tipo **Timeseries** (si vienen como atributo, el marcador no aparece). Claves adicionales `evento`, `usuario`, `zona`. Forma *Shape* en `#1e88e5`, label `${evento}`, tooltip `<b>Último evento: ${evento}</b><br/>Usuario: ${usuario}<br/>Zona: ${zona}`. Enseña el último evento de `Baston-JJ`, sea del M5 o del simulador.

**Leyenda** (*HTML Card* sin fuente de datos, sin título):
```html
<div style="display:flex; flex-wrap:wrap; align-items:center; gap:18px; font-size:14px; padding:4px 8px;">
  <b>Usuarios distintos con incidencias en la zona:</b>
  <span><span style="display:inline-block; width:14px; height:14px; margin-right:6px; vertical-align:middle; border:1px solid #555; background:rgba(158,158,158,0.5);"></span>0 · resuelta</span>
  <span><span style="display:inline-block; width:14px; height:14px; margin-right:6px; vertical-align:middle; border:1px solid #555; background:rgba(67,160,71,0.6);"></span>1</span>
  <span><span style="display:inline-block; width:14px; height:14px; margin-right:6px; vertical-align:middle; border:1px solid #555; background:rgba(251,140,0,0.6);"></span>2</span>
  <span><span style="display:inline-block; width:14px; height:14px; margin-right:6px; vertical-align:middle; border:1px solid #555; background:rgba(229,57,53,0.6);"></span>3 o más · zona conflictiva (aviso al ayuntamiento)</span>
  <span><span style="display:inline-block; width:14px; height:14px; margin-right:6px; vertical-align:middle; border-radius:50%; background:#1e88e5;"></span>último evento del bastón</span>
</div>
```

**Probar el ciclo completo** (desde `pasarela`):
1. `python simulador_usuarios.py`: 3 zonas (naranja, verde y naranja), ninguna roja.
2. `python simulador_usuarios.py --zona-conflictiva choque`: la Catedral se pone roja, llega la notificación a la campanita y el contador sube a 1.
3. **Clear** sobre esa alarma: la zona pasa a gris y sus contadores a 0.
4. Repetir el paso 2: alarma y notificación nuevas.

Para empezar de cero: **Entities → Assets**, filtrar por el perfil `Zona` y borrarlas todas; la rule chain las vuelve a crear. Si falta alguna zona aunque sus eventos aparezcan en la tabla del bastón, mirad **Usage**: con **Assets 5 / 5** la rule chain no puede crear más.

### 8.6 Rehacerlo en una cuenta nueva

La configuración no está exportada: todo lo necesario está descrito en los apartados anteriores. Orden:
1. Perfil `Baston` y dispositivo `Baston-JJ` (8.1). Copiad su token en `pasarela/token.txt`.
2. Perfil de asset `Zona` con su alarma (8.2).
3. Destinatario y plantilla de notificación (8.4).
4. Rule chains `Zonas` (8.3) y `Ayuntamiento` (8.4), y después sus llamadas desde la Root Rule Chain.
5. Dashboard (8.5).

En la cuenta gratuita caben como mucho 3 rule chains: Root, `Zonas` y `Ayuntamiento`.

---

## 9. Decisiones de diseño

- **El conteo se hace en la nube.** Antes lo hacía la pasarela, que solo veía los eventos de su propio móvil, y había una única alarma en el dispositivo compartida por todas las zonas, con avisos repetidos. Ahora cada zona es un asset con su propia alarma, y se juntan los eventos de todos los usuarios: es lo que permite decir «3 personas distintas han tenido problemas aquí».
- **Dispositivo frente a asset.** El bastón es un **dispositivo**: manda datos. Cada zona es un **asset**: un objeto lógico que no manda nada, y que crea y actualiza la rule chain.
- **Telemetría frente a atributo.** Los eventos son **telemetría** (una serie con fecha, por eso hay historial). `baston_conectado` es un **atributo**: solo importa el valor actual.
- **Alias por tipo.** El dashboard no apunta a entidades fijas: el alias `Zonas` filtra por tipo, así que las zonas nuevas aparecen solas.
- **Cuentan choques, caídas y avisos de vía**, no solo los avisos del botón C, como se planteó al principio. Cada usuario cuenta **una sola vez** por zona.
- **Ciclo de una zona:** se cuentan los usuarios distintos → al llegar a 3 se crea la alarma, con **un solo** aviso al ayuntamiento → los eventos posteriores solo la actualizan → el ayuntamiento la borra (Clear) al resolver el problema y la zona vuelve a 0 → si el problema reaparece, hay un aviso nuevo.
- **La propuesta es una deducción, no un diagnóstico.** Se elige por el tipo de incidencia que domina; el empate equivale a inspección técnica. El sistema sabe dónde y cómo tropiezan los usuarios, pero la causa la confirma un técnico.
- **Sin alarma de caída en la nube.** El aviso urgente al familiar lo da el móvil (SMS simulado) sin depender de la nube. La nube solo registra la caída para el análisis de zonas. La petición de ayuda ni siquiera se sube.
- **Sin correo.** La cuenta gratuita de ThingsBoard Cloud lo bloquea (`"Email sending is disabled due to API limits!"`, y el nodo *Send email* con SMTP propio también aparece deshabilitado). Se usa la notificación Web. En un despliegue real se activaría el correo con un servidor propio.
- **Sin botones RPC en el dashboard.** El dashboard es del ayuntamiento. «Buscar mi bastón» y el umbral son del usuario, y se hacen desde su app (la web de la pasarela).
- **Límites del plan gratuito** (página *Usage*):
  - **5 assets**: como mucho 5 zonas. A partir de la sexta, el nodo `Crear o buscar zona` falla y el evento no cuenta para ninguna zona, aunque se guarda en el bastón. Por eso la ubicación simulada solo recorre 4 sitios y el simulador usa esas mismas 4 zonas. En un despliegue real no existiría este límite.
  - **3 rule chains**: Root, `Zonas` y `Ayuntamiento`. Por eso todo está repartido entre esas tres.
- **Trabajo futuro: categoría en los avisos de vía.** Que el usuario elija en la app qué ha encontrado (obra, acera estrecha, mobiliario, vegetación, bordillo o pavimento), para que la propuesta sea concreta y no deducida.

---

## 10. Pruebas automáticas

```bash
python -m unittest discover -s pruebas -v
```

| Archivo | Qué comprueba |
|---|---|
| `pruebas/test_baston_logica.py` | El M5 sin hardware (botones, altavoz y LEDs simulados): pitidos, LEDs, conversión y filtro del sensor, choques, caídas, botones, estados (pregunta → alarma a los 15 s, alarma de 8 s, cancelar con A, apagar con 5 pulsaciones), umbral guardado, cola de eventos del M5 y formato de los mensajes |
| `pruebas/test_pasarela.py` | La pasarela contra un ThingsBoard falso: envío, cola sin conexión y con tope, RPC, umbral, SMS, zonas y el escenario del simulador (sin zonas rojas en la base, cabe en el límite de assets, el bastón real solo pasa por las zonas del simulador, una sola zona conflictiva, tipo dominante y tercer usuario al final) |
| `pruebas/test_pasarela_web.py` | La web de la pasarela: estado, umbral, buscar bastón, eventos simulados y cobertura |

No cubren el ToF, la IMU, el BLE reales ni la pantalla: eso se comprueba con el M5 en la mano.

---

## 11. Guion sugerido para el vídeo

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
8. `python simulador_usuarios.py`: llegan otros usuarios (2 en la Plaza Circular, 1 en La Merced y 2 en la Plaza de las Flores).
   - Si el M5 dejó un evento en la Plaza Circular o en la Plaza de las Flores, esa zona llega a **3 usuarios distintos**: se pone roja y llega la notificación al ayuntamiento con la propuesta y el botón «Ver en el mapa». **El bastón real es uno de los tres.**
   - Para que salga seguro, dejad al menos un aviso con el M5 en el primer minuto después de arrancar la pasarela (Plaza Circular).
9. `python simulador_usuarios.py --zona-conflictiva choque`: la Catedral también se vuelve conflictiva, con otra propuesta.
10. El ayuntamiento resuelve una zona (Clear en la tabla de alarmas): la zona vuelve a gris y el contador baja.
11. Robustez: quitar la cobertura desde la web de la pasarela (o apagar el BLE), generar eventos y ver que llegan después.
