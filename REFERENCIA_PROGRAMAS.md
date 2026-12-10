# Referencia de los programas: qué hace cada cosa

Este documento describe todo lo que hace cada parte del prototipo del bastón inteligente: el programa del M5 (`m5/baston_m5.py`), la pasarela (`pasarela/pasarela.py` y su versión web `pasarela/pasarela_web.py`) y el simulador de usuarios. La configuración de la nube está en `thingsboard/CONFIGURACION_THINGSBOARD.md`. Para la puesta en marcha paso a paso, mirad el `README.md`.

## 0. Visión general

```
 M5Stack Fire (bastón)  ──BLE──►  Portátil = "móvil" (pasarela.py)  ──HTTP──►  ThingsBoard Cloud
  ToF + IMU + botones   ◄──BLE──                                    ◄──RPC───   dashboard, alarmas
  pitidos, LEDs, pantalla
```

| Pieza | Papel |
|---|---|
| **M5 (bastón)** | Mide la distancia a los obstáculos, detecta choques y caídas, lee los botones y avisa con pitidos, LEDs y pantalla. Solo habla por BLE. Nunca usa WiFi. |
| **Pasarela (portátil)** | Hace de app del móvil. Recibe los eventos del M5, les añade ubicación, zona, usuario e identificador, avisa al familiar (SMS simulado), los sube a ThingsBoard y reenvía al M5 las órdenes de la app (teclado o web) y los RPC de ThingsBoard. |
| **ThingsBoard** | Guarda los datos, cuenta los usuarios distintos con incidencias en cada zona (un *asset* por zona), lanza la alarma de zona conflictiva, propone una actuación al ayuntamiento con una notificación y lo muestra todo en el dashboard. |

### Protocolo BLE entre el M5 y la pasarela

El M5 crea un servicio BLE con dos características. Los mensajes son texto corto, de 20 bytes como máximo, para que quepan en un paquete.

| Característica | UUID | Sentido | Para qué |
|---|---|---|---|
| Eventos | `BA570001-…` | M5 → pasarela (NOTIFY) | El bastón avisa de algo que ha pasado |
| Órdenes | `BA570002-…` | pasarela → M5 (WRITE) | La pasarela le manda una orden al bastón |

Servicio: `BA570000-1234-5678-9ABC-0123456789AB`.

**Eventos (M5 → pasarela).** Formato: `TIPO,seq,edad_s[,campos]`.

| Mensaje | Significado | Campos |
|---|---|---|
| `CH,seq,edad,g,cm` | Choque | `g` = intensidad del golpe; `cm` = distancia del obstáculo |
| `CA,seq,edad,C` o `F` | Caída | `C` = cancelada por el usuario; `F` = sin respuesta, hay que avisar al familiar |
| `AV,seq,edad` | Aviso de problema en la vía (botón C) | ninguno |
| `AY,seq,edad` | Petición de ayuda (botón B largo) | ninguno |

- `seq` es un contador de eventos del M5 (vuelve a 0 después de 999).
- `edad` son los segundos que el evento estuvo esperando en el M5 porque no había móvil conectado (máximo 999). La pasarela lo usa para calcular la hora real del evento.

**Órdenes (pasarela → M5).**

| Mensaje | Efecto |
|---|---|
| `PITA,1` | Activa «buscar mi bastón»: pitidos y LEDs azules durante 60 s |
| `PITA,0` | Lo desactiva |
| `UMB,<cm>` | Cambia el umbral de aviso de proximidad. Valores válidos: de 20 a 200 cm. El M5 lo guarda y lo recuerda aunque se apague. |

---

## 1. Programa del M5: `m5/baston_m5.py`

Está escrito para UIFlow2 / MicroPython. Se guarda en el M5 con el botón «descargar al dispositivo» de la WebTerminal. Después arranca solo cada vez que se enciende.

### 1.1 Qué hace el bastón (resumen)

- **Proximidad.** El sensor ToF mide la distancia. Dentro del umbral pita y enciende LEDs. Cuanto más cerca, más rápido pita y más LEDs. A 5 cm o menos, un pitido continuo.
- **Choque.** Un golpe fuerte con un obstáculo muy cerca justo antes.
- **Caída.** Un golpe, un giro brusco y quedarse quieto tumbado.
- **Botones.** Cancelar una caída, pedir ayuda, reportar un problema, apagar y encender.
- **Buscar mi bastón.** Pita y parpadea en azul cuando se lo piden desde el móvil.
- **Sin conexión.** Si no hay móvil, guarda los eventos y los envía cuando se reconecta.

### 1.2 Botones

| Botón | Gesto | Qué hace | Estado necesario |
|---|---|---|---|
| **A** | Corto | Si el bastón pregunta «¿estás bien?», cancela la caída: manda `CA,C` y vuelve a ACTIVO | PREGUNTA |
| **A** | 5 cortos en 3 s | Apaga el bastón si está activo, o lo enciende si está apagado (pitido de confirmación) | Cualquiera menos PREGUNTA |
| **A** | Largo (2 s) | **Solo con `MODO_DEMO = True`.** Simula una caída para el vídeo | ACTIVO |
| **B** | Largo (2 s) | Pide ayuda: manda `AY`, pitido y mensaje «Ayuda pedida» | Cualquiera menos APAGADO |
| **C** | Corto | Reporta un problema de la vía: manda `AV`, pitido y mensaje | ACTIVO |

### 1.3 Estados

| Estado | Pantalla | Qué ocurre |
|---|---|---|
| **ACTIVO** | «Baston activo» | Funcionamiento normal: mide, detecta, pita |
| **PREGUNTA** | «ESTAS BIEN? Pulsa A» | LEDs naranjas y un pitido cada segundo. Si pulsas A en menos de 15 s, se cancela. Si no, manda `CA,F` y pasa a ALARMA |
| **ALARMA** | «AVISANDO AL FAMILIAR» | LEDs rojos parpadeando y pitidos durante 8 s, para alertar a la gente cercana. Después vuelve a ACTIVO |
| **APAGADO** | «APAGADO (5x A enciende)» | Sin pitidos ni detección. Solo atiende las 5 pulsaciones de A (y «buscar mi bastón» si se lo piden) |

### 1.4 Pantalla

| Línea | Contenido |
|---|---|
| Título | «Baston inteligente JJ» |
| Estado | Uno de los cuatro textos de arriba |
| Distancia | `Distancia: 20 cm` o `--` si no hay nada. Con `TOF_DEBUG = True` añade los mm brutos: `[200 mm]` |
| Umbral | `Pita a menos de 100 cm` |
| Móvil | `Movil: conectado` o `desconectado`. Si hay eventos sin enviar: `(sin enviar: N)` |
| Evento | El último suceso, en amarillo (choque, ayuda, umbral cambiado…) |
| Ayuda | Chuleta de botones |

### 1.5 Constantes de configuración

Están al principio del archivo. Se pueden cambiar sin tocar la lógica.

| Constante | Valor | Significado |
|---|---|---|
| `NOMBRE_BLE` | `Baston-JJ` | Nombre con el que se anuncia por Bluetooth |
| `UUID_SERVICIO`, `UUID_EVENTOS`, `UUID_ORDENES` | — | Identificadores BLE |
| `MODO_DEMO` | `True` | Activa A largo = simular caída |
| `UMBRAL_AVISO_CM` | 100 | Distancia a la que empieza a pitar por defecto |
| `DIST_CONTINUO_CM` | 5 | A esta distancia o menos, un solo pitido continuo |
| `ALCANCE_MAX_CM` | 200 | Por encima, se considera «nada delante» |
| `PITIDO_LENTO_MS` | 700 | Intervalo entre pitidos justo en el umbral |
| `PITIDO_RAPIDO_MS` | 60 | Intervalo entre pitidos justo antes de pasar a continuo |
| `DURACION_PITIDO_MS` | 40 | Duración de cada pitido suelto |
| `TONO_PITIDO_HZ` | 2000 | Tono del pitido |
| `TOF_ESCALA` | 1.0 | Multiplica la distancia (calibración) |
| `TOF_OFFSET_CM` | 0.0 | Se suma a la distancia (calibración) |
| `TOF_DEBUG` | `True` | Muestra mm en la pantalla y escribe las medidas en la consola |
| `ARCHIVOS_UMBRAL` | `/flash/umbral.txt`, `umbral.txt` | Dónde se guarda el umbral |
| `UMBRAL_IMPACTO_G` | 2.5 | Aceleración que cuenta como impacto |
| `UMBRAL_CHOQUE_CM` | 30 | Obstáculo «muy cerca» para que el impacto sea un choque |
| `VENTANA_CHOQUE_MS` | 600 | El obstáculo debe haberse visto hace menos de esto |
| `UMBRAL_GIRO_DPS` | 180 | Giro brusco tras el impacto (grados/s) |
| `QUIETUD_ACC_G` | 0.15 | Cuánto puede variar la aceleración respecto a 1 g para considerarse quieto |
| `QUIETUD_GIRO_DPS` | 25 | Giro máximo para considerarse quieto |
| `QUIETUD_MS` | 1500 | Tiempo quieto para confirmar la caída |
| `ESPERA_QUIETUD_MS` | 3000 | Tiempo máximo tras el impacto para quedarse quieto |
| `ANGULO_TUMBADO` | 50 | Grados de diferencia con la posición normal para considerarlo tumbado |
| `REFRACTARIO_MS` | 2000 | Tiempo mínimo entre dos eventos de la IMU |
| `TIEMPO_PREGUNTA_MS` | 15000 | Tiempo del «¿estás bien?» |
| `DURACION_ALARMA_MS` | 8000 | Duración de la alarma |
| `PULSACION_LARGA_MS` | 2000 | Lo que dura una pulsación larga |
| `CLICS_ENCENDIDO` | 5 | Pulsaciones de A para apagar o encender |
| `VENTANA_CLICS_MS` | 3000 | Ventana de tiempo para esas pulsaciones |
| `DURACION_BUSQUEDA_MS` | 60000 | Duración de «buscar mi bastón» |
| `PERIODO_IMU_MS` | 20 | Cada cuánto se lee la IMU |
| `PERIODO_TOF_MS` | 60 | Cada cuánto se lee el ToF |
| `MAX_PENDIENTES` | 30 | Eventos que se guardan sin móvil (si hay más, se pierde el más antiguo) |

### 1.6 Funciones y clases

#### Auxiliares

| Función | Qué hace |
|---|---|
| `dt(a, b)` | Milisegundos transcurridos de `b` a `a`. Usa `time.ticks_diff`, que respeta que el contador del M5 da la vuelta al llegar a su máximo. |
| `norma(v)` | Longitud de un vector `(x, y, z)`: `√(x²+y²+z²)`. Con la aceleración da «cuántos g», y con el giro, la velocidad total de giro. |
| `angulo_entre(u, v)` | Ángulo en grados entre dos direcciones (producto escalar). Sirve para saber si el bastón está tumbado. Devuelve 0 si algún vector es nulo y limita el coseno a [-1, 1] para no fallar por decimales. |

#### Lógica pura (se prueba en el PC, sin hardware)

| Función o clase | Qué hace |
|---|---|
| `mm_a_cm(mm)` | Convierte la medida bruta del ToF (mm) en cm, aplicando `TOF_ESCALA` y `TOF_OFFSET_CM`. Devuelve `None` si la medida no es válida (`None`, 0 o -1) o si pasa de `ALCANCE_MAX_CM`. |
| `FiltroMediana(n=3)` | Guarda las últimas `n` medidas. |
| `FiltroMediana.nuevo(cm)` | Añade una medida y devuelve la mediana de las válidas. Así una lectura suelta errónea no hace pitar. Devuelve `None` si la mayoría de las últimas medidas no son válidas. |
| `intervalo_pitido(cm, umbral)` | Milisegundos entre pitidos. `None` = silencio (nada delante o más lejos que el umbral). `0` = continuo (a `DIST_CONTINUO_CM` o menos). En medio baja linealmente de `PITIDO_LENTO_MS` (en el umbral) a `PITIDO_RAPIDO_MS` (cerca). |
| `leds_proximidad(cm, umbral, n_leds=10)` | Cuántos de los 10 LEDs se encienden: 0 si no hay obstáculo, 10 si está pegado. |
| `Detector` | Convierte las muestras del ToF y la IMU en eventos de choque y caída. Ver abajo. |
| `Boton` | Distingue pulsación corta y larga. Ver abajo. |
| `ContadorClics` | Detecta N pulsaciones seguidas. Ver abajo. |
| `mensaje_evento(tipo, seq, edad_s, campos)` | Construye el texto BLE, por ejemplo `CH,12,0,3.2,25`. Limita `seq` a 0-999 y `edad` a 0-999. |

**`Detector`**

| Método | Qué hace |
|---|---|
| `__init__` | Guarda la orientación habitual del bastón (`g_ref`), la última vez que vio un obstáculo cerca y el estado de una posible caída. |
| `nota_distancia(ahora, cm)` | Apunta cuándo y a qué distancia se vio un obstáculo a menos de `UMBRAL_CHOQUE_CM`. |
| `_en_refractario(ahora)` | Dice si todavía estamos dentro de los 2 s posteriores al último evento (para no duplicarlo). |
| `muestra_imu(ahora, acc, giro)` | Se llama cada 20 ms. Devuelve `None`, `('choque', g, cm)` o `('caida',)`. Ver la lógica abajo. |

Lógica de `muestra_imu`:
1. **Aprende la posición normal.** Mientras el bastón está tranquilo (aceleración ≈ 1 g y poco giro), va promediando la dirección de la gravedad.
2. **Detecta un impacto**: la aceleración pasa de 2,5 g (y no estamos en el periodo refractario).
3. Si en los últimos 600 ms hubo un obstáculo a menos de 30 cm, es un **choque**. Devuelve la intensidad y la distancia.
4. Si no, queda como **posible caída** y empieza a vigilar:
   - guarda el giro máximo,
   - espera que el bastón se quede quieto 1,5 s,
   - si el giro máximo fue de 180°/s o más **y** la gravedad ahora está a 50° o más de la posición normal, es una **caída**,
   - si pasan más de 4,5 s sin que ocurra, se descarta.

**`Boton`**

| Método | Qué hace |
|---|---|
| `actualizar(ahora, pulsado)` | Se llama continuamente con el estado del botón. Devuelve `'largo'` (una sola vez, al cumplir 2 s manteniendo), `'corto'` (al soltar, si no fue largo) o `None`. |

**`ContadorClics`**

| Método | Qué hace |
|---|---|
| `clic(ahora)` | Anota una pulsación y descarta las de hace más de 3 s. Devuelve `True` cuando llegan 5 seguidas, y entonces reinicia la cuenta. |

#### Hardware

| Función o clase | Qué hace |
|---|---|
| `SensorDistancia(i2c)` | Envuelve el ToF. Si la unidad no está, el bastón funciona sin proximidad. Al arrancar escribe en la consola `get_range()` y `get_distance()` para comprobar unidades. |
| `SensorDistancia.leer_mm()` | Medida bruta en mm con `get_range()` (si no existe, usa `get_distance()*10`). Devuelve -1 cuando no hay medida válida. |
| `SensorDistancia.leer_cm()` | Lee, convierte con `mm_a_cm` y pasa por el filtro. Devuelve cm o `None`. Guarda la última medida bruta en `ultimo_mm` para la pantalla. |
| `cargar_umbral()` | Lee el umbral guardado en el M5. Si no hay o no es válido (fuera de 20-200), devuelve el de por defecto. |
| `guardar_umbral(cm)` | Escribe el umbral en el M5 para que sobreviva al apagado. |

#### BLE

| Función | Qué hace |
|---|---|
| `ble_conectado(args)` | Callback: el móvil se ha conectado. Apunta la hora, porque se esperan 2 s antes de enviar. |
| `ble_desconectado(args)` | Callback: el móvil se ha desconectado. |
| `ble_recibido(args)` | Callback: llega una orden. Ver el protocolo (`PITA` y `UMB`). Comprueba que `UMB` esté entre 20 y 200 y lo guarda. |
| `enviar_evento(tipo, campos)` | Numera el evento, lo añade a la lista de pendientes (máximo 30) y llama a `vaciar_pendientes`. |
| `vaciar_pendientes()` | Si hay móvil conectado desde hace más de 2 s, envía los pendientes en orden por la característica de eventos, con su antigüedad en segundos. Si falla un envío, se detiene y conserva el resto. |

#### Pantalla y estados

| Función | Qué hace |
|---|---|
| `mostrar_evento(texto)` | Escribe el texto en la consola y en la línea amarilla de la pantalla. |
| `mostrar_estado()` | Refresca el estado, la distancia, el umbral y el estado del móvil. |
| `cambiar_estado(nuevo)` | Cambia de estado, apaga los LEDs y refresca la pantalla. |
| `empezar_pregunta()` | Muestra «Posible caída» y pasa a PREGUNTA. |
| `actualizar_proximidad(ahora)` | Enciende los LEDs (verde 1-3, naranja 4-7, rojo 8-10) y pita según `intervalo_pitido`. Si es continuo, renueva un tono de 120 ms cada 80 ms para que no se corte. |
| `actualizar_busqueda(ahora)` | Pitidos de 3000 Hz cada 600 ms y LEDs azules parpadeando. Se para solo a los 60 s. |
| `procesar_botones(ahora)` | Lee los tres botones y aplica la tabla de la sección 1.2. |

#### Programa principal

| Función | Qué hace |
|---|---|
| `setup()` | Se ejecuta una vez. Inicia el M5, carga el umbral guardado, dibuja la pantalla, inicia LEDs y altavoz, el bus I2C con el ToF (pines 21 y 22), crea el detector y los botones, y arranca el servidor BLE anunciándose como `Baston-JJ`. |
| `loop()` | Se repite sin parar. En ACTIVO: lee el ToF cada 60 ms, la IMU cada 20 ms, envía choques y pregunta si hay caída, y hace los pitidos de proximidad (o «buscar bastón»). En PREGUNTA y ALARMA gestiona sus tiempos. Al final vacía los pendientes y refresca la pantalla cada 300 ms. |
| Bloque `__main__` | Llama a `setup()` y a `loop()` en bucle. Si algo falla, cierra el BLE y muestra el error. |

### 1.7 Mensajes de la consola del M5

| Mensaje | Significado |
|---|---|
| `[TOF] Unidad ToF detectada` | El sensor se ha encontrado |
| `[TOF] get_range() = … | get_distance() = …` | Comprobación de unidades al arrancar |
| `[TOF] No disponible…` | No se encuentra el sensor: no habrá aviso de proximidad |
| `[TOF] bruto X mm -> filtrado Y cm` | Medidas, cada 0,5 s (solo con `TOF_DEBUG`) |
| `[BLE] Anunciando como Baston-JJ` | El M5 está visible por Bluetooth |
| `[BLE] Movil conectado` / `desconectado` | Estado de la conexión |
| `[BLE] Orden: …` | Orden recibida de la pasarela |
| `[BLE] -> …` | Evento enviado a la pasarela |
| `[EVENTO] …` | Lo que se muestra en la línea amarilla |
| `[UMBRAL] No se pudo guardar…` | El umbral no se pudo escribir en el M5 |

### 1.8 Valores del sensor: el -1

`get_range()` devuelve **-1 mm** cuando el sensor no obtiene una medida válida: no hay nada dentro de su alcance, la superficie no devuelve luz (negro mate, cristal, espejo), está demasiado cerca (menos de ~3 cm) o hay mucha luz solar. El programa lo trata como «nada delante»: la pantalla muestra `--` y no pita.

---

## 2. Pasarela: `pasarela/pasarela.py`

Hace lo que en el diseño hace la app del móvil.

### 2.1 Qué hace la pasarela (resumen)

1. Recibe por BLE los eventos del bastón.
2. Les añade ubicación (simulada), zona, usuario anónimo e identificador de evento.
3. Avisa al familiar con un SMS simulado en la consola si una caída no se cancela o si se pide ayuda.
4. Sube a ThingsBoard los choques, las caídas y los avisos de vía. **La petición de ayuda no se sube a la nube.**
5. Si no hay conexión, guarda los eventos en disco (hasta 500) y los reintenta en orden, con su hora original. Si ThingsBoard recibiera un evento y se perdiera su confirmación, ese evento podría llegar repetido.
6. **No cuenta nada por zona**: los usuarios distintos de cada zona los cuenta ThingsBoard, que recibe los eventos de todos los usuarios.
7. Atiende los RPC de ThingsBoard («buscar bastón», cambiar umbral) y se los pasa al M5 por BLE. El dashboard ya no tiene botones RPC: estas órdenes se dan desde la web de la pasarela.
8. Permite escribir órdenes por teclado, como si fueran los botones de la app.

### 2.2 Cómo se ejecuta

Con el entorno virtual activado (`.venv`), desde la carpeta `pasarela`:

| Comando | Qué hace |
|---|---|
| `python pasarela.py` | Todo junto: BLE con el M5, ThingsBoard, RPC y reintentos |
| `python pasarela.py --sin-tb` | Solo BLE: imprime los eventos del M5 sin subir nada |
| `python pasarela.py --sin-ble` | Sin M5: escribes mensajes del bastón a mano y se suben a ThingsBoard |

Para salir, `Ctrl+C`.

**Variables de entorno y archivos**

| Elemento | Para qué |
|---|---|
| `TB_TOKEN` (variable) o `pasarela/token.txt` | Token del dispositivo `Baston-JJ` de ThingsBoard. Es obligatorio salvo con `--sin-tb`. |
| `TB_HOST` (variable) | Servidor de ThingsBoard. Por defecto `https://eu.thingsboard.cloud`. |
| `pasarela/cola_eventos.json` | Cola de eventos pendientes de enviar. Se crea y se actualiza sola. |

### 2.3 Comandos que puedes escribir en la consola

**Con el M5 conectado** (modo normal). Son los «botones de la app»:

| Escribes | Efecto |
|---|---|
| `PITA,1` | El M5 pita y parpadea en azul (buscar mi bastón) |
| `PITA,0` | Lo detiene |
| `UMB,60` | Cambia el umbral a 60 cm (de 20 a 200). Fuera de ese rango la pasarela no lo envía y avisa. Para volver al de por defecto: `UMB,100` |

Si el bastón no está conectado, responde `[BLE] El baston no esta conectado`.

**Con `--sin-ble`**: escribes mensajes como si los mandara el bastón.

| Escribes | Simula |
|---|---|
| `CH,1,0,3.2,25` | Un choque de 3,2 g con un obstáculo a 25 cm |
| `CA,2,0,F` | Una caída sin respuesta (`C` sería cancelada) |
| `AV,3,0` | Un aviso de problema en la vía |
| `AY,4,0` | Una petición de ayuda |

### 2.4 Configuración

| Constante | Valor | Significado |
|---|---|---|
| `TB_HOST` | `https://eu.thingsboard.cloud` | Servidor de ThingsBoard |
| `NOMBRE_BLE` | `Baston-JJ` | Nombre del bastón que busca |
| `UUID_EVENTOS`, `UUID_ORDENES` | — | Los mismos que en el M5 |
| `USUARIO` | `u-jj01` | Identificador anónimo de la persona |
| `CONTACTO_EMERGENCIA` | `familiar (+34 600 000 000)` | Destinatario del SMS simulado |
| `TAM_ZONA_GRADOS` | 0.001 | Tamaño de las celdas de la cuadrícula (≈110 × 90 m) |
| `SEGUNDOS_POR_PUNTO` | 15 | La persona simulada avanza un punto de la ruta cada 15 s |
| `TIMEOUT_RPC_MS` | 20000 | Tiempo de espera de cada consulta de órdenes |
| `PERIODO_REINTENTO_S` | 15 | Cada cuánto se reintenta enviar lo pendiente |
| `MAX_COLA` | 500 | Eventos pendientes que guarda la cola en disco |
| `UMBRAL_MIN_CM`, `UMBRAL_MAX_CM`, `UMBRAL_DEFECTO_CM` | 20, 200, 100 | Rango válido del umbral y valor inicial |
| `SITIOS` | 4 sitios | Plaza Circular, Campus de La Merced, Plaza de las Flores y Catedral, separados entre 400 y 900 m. Cada uno es el centro de una celda de la cuadrícula. Son las mismas zonas que usa el simulador, así que nunca se pasa del límite de 5 assets del plan gratuito de ThingsBoard |
| `PASEO` | 4 desplazamientos | El paseo corto (unos 70 m) que da la persona en cada sitio, sin salir de su celda |
| `TIPOS` | `CH→choque`, `CA→caida`, `AV→aviso_via`, `AY→ayuda` | Traducción de los códigos del M5 |
| `RESULTADOS_CAIDA` | `C→cancelada`, `F→aviso_familiar` | Resultado de una caída |

### 2.5 Funciones y clases

#### Ubicación y zonas

| Función o clase | Qué hace |
|---|---|
| `recorrido(sitios, paseo)` | Los puntos del recorrido: el paseo de cada sitio, uno detrás de otro. Entre un sitio y el siguiente la persona «salta», como si fuera en tranvía. Así no pasa por otras celdas, que gastarían assets. |
| `sitio_de(lat, lon)` | Nombre del sitio cuya celda contiene el punto, o `''`. La web de la pasarela lo muestra junto a la zona. |
| `Ruta` | Posición simulada que avanza con el tiempo, de ida y vuelta. |
| `Ruta.posicion(instante)` | Devuelve `(lat, lon)` de dónde estaba la persona en ese instante. Al pasarle la hora del evento, cada evento queda en su sitio. |
| `zona_de(lat, lon)` | Coloca el punto en una celda de la cuadrícula de 0,001° (unos 110 × 90 m) y devuelve el **centro** de la celda como texto (`37.992,-1.131`). ThingsBoard usa ese texto para crear o buscar el asset `Zona 37.992,-1.131` y dibujar la celda en el mapa. |

#### Mensajes

| Función o clase | Qué hace |
|---|---|
| `parsear_mensaje(texto)` | Convierte `CH,7,0,3.1,25` en un diccionario con tipo, seq, edad y datos propios. Devuelve `None` si el mensaje no es válido. |
| `construir_telemetria(evento, ruta, usuario, ahora_ms)` | Crea el paquete `{ts, values}` para ThingsBoard. `ts` es la hora real del evento (ahora menos la edad). Añade usuario, `id_evento`, ubicación y zona. |

**Datos que se suben a ThingsBoard (`values`)**

| Clave | Contenido |
|---|---|
| `evento` | `choque`, `caida` o `aviso_via` |
| `usuario` | Identificador anónimo |
| `id_evento` | `usuario-seq-ts`, único para cada evento |
| `latitude`, `longitude` | Ubicación (la usa el mapa) |
| `zona` | Celda de la cuadrícula (centro, como texto) |
| `intensidad_g`, `distancia_cm` | Solo en choques |
| `resultado` | Solo en caídas: `cancelada` o `aviso_familiar` |

#### Cola en disco

| Función o clase | Qué hace |
|---|---|
| `Cola(archivo, maximo)` | Eventos pendientes de enviar, guardados en `cola_eventos.json` por si se corta la red o se cierra el programa. Guarda como mucho `maximo` (`MAX_COLA` = 500). |
| `Cola.anadir(telemetria)` | Añade un evento y guarda el archivo. Si se pasa del máximo, descarta los más antiguos y avisa con `[COLA] Llena…`. |
| `Cola.vaciar(enviar)` | Envía los eventos en orden. Se detiene en el primer fallo y solo borra cada uno cuando se confirma. Devuelve cuántos se enviaron. |

#### Cliente de ThingsBoard

Usa solo la librería estándar (`urllib`). El token va en la URL.

| Función o clase | Qué hace |
|---|---|
| `ClienteThingsBoard(token, host)` | Prepara la dirección base de la API de dispositivos. |
| `enviar_telemetria(telemetria)` | `POST /telemetry`. Devuelve `True` si se envió. |
| `enviar_atributos(atributos)` | `POST /attributes`. Sirve para estados como `baston_conectado`. |
| `esperar_rpc(timeout_ms)` | *Long polling*: pregunta «¿hay órdenes?» y el servidor responde cuando hay una o pasan 20 s (código 408 = nada nuevo). Así se reciben órdenes sin abrir puertos en el portátil. |
| `responder_rpc(id_rpc, resultado)` | Contesta a ThingsBoard que la orden se ha ejecutado. |
| `leer_token()` | Lee el token de `TB_TOKEN` o de `token.txt`. |
| `orden_para_rpc(rpc)` | Traduce un RPC de ThingsBoard a un mensaje BLE: `buscar_baston` → `PITA,1` o `PITA,0`; `set_umbral` → `UMB,<cm>` (solo de 20 a 200). Devuelve `None` si no la reconoce. |

**Atributos que escribe la pasarela en el dispositivo**

| Atributo | Cuándo |
|---|---|
| `pasarela: "portatil"`, `baston_conectado: false` | Al arrancar |
| `baston_conectado: true` | Cuando se conecta el M5 |
| `baston_conectado: false`, `ultima_latitude`, `ultima_longitude` | Cuando se desconecta (el mapa muestra dónde se perdió) |

**Órdenes que atiende (RPC)**

| Método RPC | Qué hace |
|---|---|
| `buscar_baston` | Manda `PITA,1` o `PITA,0` al M5 |
| `set_umbral` | Manda `UMB,<cm>` al M5 y se acuerda del valor |
| `get_umbral` | Devuelve el último umbral mandado **desde la pasarela** (por teclado, web o RPC). Serviría para un widget de umbral (rueda) que lo preguntara al abrirse. No necesita el M5. Vale 100 hasta que se manda uno, aunque el M5 recuerde otro de antes. |

#### Clase `Pasarela`

| Método | Qué hace |
|---|---|
| `__init__` | Guarda el cliente, la ruta, la cola y el usuario. Crea un candado (`Lock`) porque los eventos pueden llegar desde varios hilos. También guarda el umbral actual (100 por defecto) y la lista de SMS enviados. |
| `procesar(texto)` | Procesa un mensaje del M5 con el candado puesto. |
| `_procesar(texto)` | El centro del programa. Parsea el mensaje, construye la telemetría y aplica las reglas del diseño (ver abajo). |
| `avisar_familiar(motivo, valores)` | Simula el SMS: lo imprime como `[SMS -> familiar (...)] Motivo. Ubicacion: lat, lon` y lo anota en `sms_enviados`. |
| `mandar_orden(orden)` | Único camino de salida hacia el M5 (lo usan el teclado, la web y los RPC). Escribe la orden por BLE. Si es `UMB`, comprueba que esté entre 20 y 200 (si no, no la envía y avisa) y recuerda el valor para `get_umbral`. Devuelve `True` si la envió. |
| `atender_rpc(rpc)` | Atiende un RPC de ThingsBoard: la traduce, la manda al M5 con `mandar_orden` y responde a ThingsBoard con `ok` o con el error («orden no reconocida», «baston no conectado»). |

Reglas de `_procesar` según el evento:

| Evento | SMS al familiar | Sube a ThingsBoard |
|---|---|---|
| Choque | No | Sí |
| Caída cancelada | No | Sí (resultado `cancelada`) |
| Caída sin respuesta | **Sí** | Sí (cuenta para su zona; no hay alarma de caída en la nube) |
| Aviso de vía | No | Sí (cuenta para su zona) |
| Petición de ayuda | **Sí** | **No** (no sube a la nube, como dice el diseño) |

Para subir un evento, primero lo añade a la cola en disco y después intenta vaciarla. Si no hay conexión, se queda guardado.

#### Tareas simultáneas (`asyncio`)

La pasarela ejecuta varias tareas a la vez:

| Tarea | Qué hace |
|---|---|
| `bucle_ble` | Busca el bastón por su nombre (10 s) y se conecta. Se suscribe a sus eventos: cada mensaje va a `procesar`. Define cómo escribir órdenes al M5. Si se desconecta, actualiza los atributos, espera 3 s y vuelve a buscarlo. |
| `bucle_ordenes_teclado` | Lee lo que escribes en la consola y lo manda al M5 como orden. Hace de botones de la app. |
| `bucle_rpc` | Espera órdenes de ThingsBoard sin parar. Si hay un error, reintenta a los 5 s. |
| `bucle_reintentos` | Cada 15 s intenta enviar lo que quede en la cola. |
| `bucle_teclado` | Solo con `--sin-ble`: lee los mensajes del bastón que escribes. |
| `principal(args)` | Decide qué tareas lanzar según los parámetros y las ejecuta juntas. |

### 2.6 Mensajes de la consola de la pasarela

| Prefijo | Significado |
|---|---|
| `[BLE] Buscando Baston-JJ …` | Busca el bastón |
| `[BLE] Conectado al baston` | Conexión establecida |
| `[BLE] <- CH,1,0,3.2,25` | Mensaje recibido del M5 |
| `[BLE] -> PITA,1` | Orden enviada al M5 |
| `[PASARELA] Evento: {...}` | Evento ya completado con ubicación y zona |
| `[SMS -> familiar …] …` | SMS simulado al contacto de emergencia |
| `[TB] Enviados N evento(s). Pendientes: M` | Subida correcta |
| `[TB] Sin conexion: evento guardado` | Sin red: queda en la cola |
| `[TB] Reenviados N evento(s) pendientes` | La cola se ha vaciado sola |
| `[RPC] método params -> resultado` | Orden recibida de ThingsBoard |

### 2.7 Qué pasa con cada acción (de punta a punta)

| Acción | Recorrido |
|---|---|
| Pulsas **C** en el M5 | M5 → `AV` por BLE → pasarela añade ubicación y zona → HTTP → ThingsBoard → rule chain `Zonas` suma el usuario a su zona. Con 3 usuarios distintos con incidencias en la zona: alarma «Zona conflictiva» y notificación al ayuntamiento con la propuesta. |
| Choque | M5 → `CH` → pasarela → ThingsBoard (tabla de eventos; cuenta para su zona). |
| Caída sin respuesta | M5 → `CA,F` → pasarela imprime el SMS al familiar (sin depender de la nube) y sube el evento, que cuenta para su zona. |
| Pulsas **B** 2 s | M5 → `AY` → pasarela imprime el SMS al familiar. No se sube a ThingsBoard. |
| «Buscar mi bastón» en la web de la pasarela | La web pide la orden → `mandar_orden('PITA,1')` → BLE → el M5 pita en azul. Un RPC `buscar_baston` de ThingsBoard hace lo mismo pasando por `bucle_rpc`. |
| Cortas el WiFi | Los eventos se quedan en `cola_eventos.json` y se envían solos en unos 15 s al volver. |
| Apagas el Bluetooth del portátil | El M5 guarda los eventos (hasta 30) y los envía al reconectarse, con su antigüedad para conservar la hora real. |

### 2.8 La pasarela desde el navegador: `pasarela/pasarela_web.py`

Es la «app del móvil» con interfaz: hace lo mismo que `pasarela.py`, porque reutiliza su clase `Pasarela`, pero se maneja desde **http://127.0.0.1:5000**, accesible solo desde el propio portátil.

| Comando | Qué hace |
|---|---|
| `python pasarela_web.py` | M5 por BLE + ThingsBoard |
| `python pasarela_web.py --sin-tb` | Sin nube |
| `python pasarela_web.py --sin-ble` | Sin M5: el bastón se simula desde la web |
| `--puerto N` | Puerto de la web (por defecto 5000) |

Por dentro hay dos hilos:
- el de `asyncio`, con las mismas tareas que `pasarela.py` (BLE, RPC y reintentos);
- el de Flask, que atiende la web. Cuando hay que hablar con el bastón, le pasa la orden al hilo de `asyncio` con `run_coroutine_threadsafe`.

| Elemento | Qué hace |
|---|---|
| `Consola` | Copia lo que se imprime para enseñar las últimas líneas en la web |
| `ClienteVigilado` | El cliente de ThingsBoard, que además recuerda si la última conexión funcionó (línea verde o gris de la nube) y permite simular que el móvil se queda sin cobertura |
| `PasarelaWeb` | La `Pasarela`, guardando los últimos eventos, los SMS y el estado de «buscar mi bastón» para enseñarlos |
| `crear_app(...)` | Las rutas de la web: `/api/estado`, `/api/umbral`, `/api/buscar`, `/api/simular`, `/api/nube/cobertura` y `/api/nube/reintentar` |

En la web, los avisos de vía muestran «Problema en la vía: cuenta para la zona …»: quien cuenta los usuarios distintos es la nube, no el móvil.

---

## 3. Simulador de usuarios: `pasarela/simulador_usuarios.py`

Finge ser otras personas para llenar el mapa y probar la regla de los 3 usuarios distintos con incidencias en una zona. Solo usa HTTP. No necesita el M5 ni Bluetooth.

El escenario es **fijo**: siempre los mismos usuarios, en las mismas zonas y con los mismos tipos de evento. Así la demo sale igual cada vez. No cuenta nada: quien cuenta es ThingsBoard.

| Comando | Qué hace |
|---|---|
| `python simulador_usuarios.py --sin-tb` | Solo imprime los eventos que enviaría, sin enviar nada |
| `python simulador_usuarios.py` | Escenario base: 5 eventos de 5 usuarios en 3 zonas al principio de la ruta, con 1 o 2 usuarios distintos por zona. Ninguna llega a 3 |
| `python simulador_usuarios.py --zona-conflictiva [CAUSA]` | Lo mismo y, además, 3 usuarios distintos en la zona conflictiva (la de la Catedral, 37.984,-1.129), lo que dispara la alarma y la notificación. CAUSA es `aviso_via` (por defecto), `choque`, `caida` o `mixta`, y decide qué incidencia domina y, por tanto, la propuesta. Todas usan la misma zona: para cambiar de causa, primero Clear |
| `--pausa N` | Segundos entre envíos (por defecto 1). Con menos de 0,5 la nube puede perder alguna cuenta (ver la limitación de la rule chain `Zonas`) |

| Elemento | Qué es |
|---|---|
| `zonas_de_la_ruta(ruta)` | Las celdas del recorrido de la pasarela, en orden, con un punto de cada una. El simulador pone sus eventos en esas celdas, así los del M5 real caen en las mismas zonas |
| `ESCENARIO_BASE` | Incidencias (usuario, evento) de las 3 primeras zonas del recorrido: Plaza Circular (naranja), La Merced (verde) y Plaza de las Flores (naranja). La primera es donde está la pasarela el primer minuto después de arrancar: si el M5 deja un evento ahí, el escenario base la vuelve conflictiva |
| `MAX_ZONAS` | 4: las celdas de la ruta. El plan gratuito de ThingsBoard permite 5 assets y cada zona es uno |
| `ZONA_CONFLICTIVA`, `CONFLICTIVAS` | La zona conflictiva (la Catedral, 4.ª del recorrido, la misma para todas las causas) y las incidencias de cada causa. El tercer usuario distinto va el **último**: la alarma salta con él, y para entonces la zona ya tiene todas sus incidencias, así que la propuesta se calcula con ellas |
| `evento_simulado(...)` | Crea un evento de un usuario, con zona y los datos propios del tipo (g y cm en choques; resultado en caídas) |
| `generar(causa, semilla, ahora_ms)` | Devuelve los eventos del escenario base y, si se indica causa, los de su zona conflictiva |
| `usuarios_por_zona(eventos)` | Usuarios distintos por zona en un envío. Solo sirve para el resumen que se imprime al final |
| `main()` | Imprime los eventos, los envía a ThingsBoard y muestra el resumen por zona |

Los datos simulados se guardan en el mismo dispositivo `Baston-JJ` que el bastón real. Se distinguen por el campo `usuario`. Como los usuarios son siempre los mismos, repetir el envío no sube la cuenta de usuarios distintos de ninguna zona.

---

## 4. Pruebas automáticas

```
python -m unittest discover -s pruebas -v
```

| Archivo | Qué comprueba |
|---|---|
| `pruebas/test_baston_logica.py` | El M5 sin hardware (con botones, altavoz y LEDs simulados): pitidos, LEDs, conversión y filtro del sensor, choques, caídas, botones, estados (pregunta → alarma a los 15 s, alarma de 8 s, cancelar con A, apagar con 5 pulsaciones), umbral guardado, cola de eventos del M5 y formato de los mensajes |
| `pruebas/test_pasarela.py` | La pasarela contra un ThingsBoard falso: envío, cola sin conexión y con tope, RPC, umbral (RPC y teclado), SMS, zonas (centro de la celda; la pasarela ya no cuenta) y el escenario del simulador (sin zonas rojas en la base, cabe en el límite de assets, el bastón real solo pasa por las zonas del simulador, zonas separadas con cada paseo dentro de su celda, zona naranja al arrancar la pasarela, una sola zona conflictiva, tipo dominante y tercer usuario al final) |
| `pruebas/test_pasarela_web.py` | La web de la pasarela: estado, umbral, buscar bastón, eventos simulados y cobertura |

Qué no cubren las pruebas automáticas: el ToF, la IMU y el BLE reales, y la pantalla. Eso se comprueba con el M5 en la mano.
