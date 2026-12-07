# Guía: montar el dashboard a mano

Unos 20-30 minutos. Es lo mismo que en la práctica 3: alias, widgets y botones RPC.
Los nombres de menú van en español y, entre paréntesis, en inglés por si tenéis ThingsBoard en inglés.

No hace falta tener la pasarela en marcha para montarlo, porque `Baston-JJ` ya tiene datos. Sí hace falta para **probar** los botones RPC (paso 8).

---

## 1. Crear el dashboard

1. Menú izquierdo → **Paneles** (*Dashboards*) → botón **+** → **Crear nuevo panel** (*Create new dashboard*).
2. Título: el que queráis, por ejemplo `Bastón - grupo JJ`. Pulsad **Añadir**.
3. Abridlo y pulsad **Editar** (el lápiz, abajo a la derecha o arriba).

## 2. Crear el alias del bastón

Un alias le dice a los widgets de qué dispositivo leer.

1. En modo edición, icono **Alias de entidades** (*Entity aliases*), arriba a la derecha → **Añadir alias**.
2. Nombre: `Baston`.
3. Tipo de filtro: **Entidad única** (*Single entity*). Tipo: **Dispositivo**. Dispositivo: `Baston-JJ`.
4. **Añadir** → **Guardar**.

## 3. Mapa

1. **Añadir widget** (*Add widget*) → paquete **Maps** → **Map**.
2. En **Capas** / **Marcadores** (*Overlays → Markers*), añadid un marcador:
   - Origen: entidad del alias `Baston`.
   - Latitud: clave `latitude`. Longitud: clave `longitude`.
   - Etiqueta (opcional): la clave `evento`, para que salga el tipo de evento sobre el marcador.
3. Título del widget: `Ubicación del último evento`. **Añadir**.
4. Hacedlo grande (por ejemplo, media pantalla) arrastrando la esquina.

Si el widget **Map** os resulta lioso, **OpenStreet Map** es la versión clásica: allí solo se añade la fuente de datos `Baston` con las claves `latitude` y `longitude`.

## 4. Tres tarjetas

Para cada una: **Añadir widget** → **Cards** → **Value card**. Fuente de datos: alias `Baston`.

| Título | Clave | Tipo de clave |
|---|---|---|
| `Avisos en la misma zona` | `avisos_misma_zona` | Serie temporal (*Time series*) |
| `Último evento` | `evento` | Serie temporal |
| `Bastón conectado` | `baston_conectado` | **Atributo** (*Attribute*). Lo envía la pasarela como atributo, no como telemetría. |

En la pestaña **Apariencia** podéis quitar las unidades y elegir un icono.

## 5. Botones RPC

**Añadir widget** → **Control widgets** → **RPC Button**. En **Dispositivo destino** (*Target device*) elegid el alias `Baston`.

En los ajustes del botón:

| Botón | Texto | Método RPC (*RPC method*) | Parámetros (*RPC params*) |
|---|---|---|---|
| Buscar | `BUSCAR BASTON` | `buscar_baston` | `true` |
| Parar | `PARAR` | `buscar_baston` | `false` |
| Umbral (opcional) | `Umbral 50 cm` | `set_umbral` | `50` |

- Dejad la llamada como **bidireccional** (*two-way*): **no** marquéis «Es comando de un solo sentido» (*Is one way command*).
- **Tiempo de espera** (*Request timeout*): `10000` ms.
- Si añadís el umbral, repetid el botón con `100` y `150`.
- Alternativa a los tres botones: **Control widgets** → **Knob control**, con **método de escritura** (*Set value method*) `set_umbral`, **método de lectura** (*Get value method*) `get_umbral` y rango de 20 a 200. Al abrir el dashboard, la rueda pregunta el valor actual con `get_umbral`. Los nombres de los ajustes pueden variar un poco según la versión.

Estos nombres de método son los que entiende `orden_para_rpc` en `pasarela/pasarela.py`. Si cambiáis uno aquí, hay que cambiarlo también allí.

## 6. Tabla de alarmas

**Añadir widget** → **Alarm widgets** → **Alarms table**. Fuente de alarmas: alias `Baston`. Título: `Alarmas`.

Saldrán «Zona conflictiva» y «Caida sin respuesta». La regla «Peticion de ayuda» existe en el perfil, pero no salta nunca: la petición de ayuda no sube a ThingsBoard. Desde aquí se reconocen (*acknowledge*) y se borran (*clear*).

## 7. Tabla de eventos

**Añadir widget** → **Tables** → **Time series table**. Fuente de datos: alias `Baston`.

1. Claves: `evento`, `usuario`, `zona`, `resultado`, `intensidad_g`, `distancia_cm`.
2. Ventana de tiempo (*Timewindow*): últimos 7 días, en el reloj de arriba a la derecha del dashboard o del propio widget.
3. Título: `Eventos del bastón`.

## 8. Guardar y probar

1. Colocad los widgets a vuestro gusto y pulsad **Guardar** (el ✓ de abajo).
2. En una terminal, desde `pasarela`, ejecutad `python pasarela.py` con el M5 encendido.
3. Comprobad:
   - Al pulsar C en el M5, sale `aviso_via` en la tabla y el marcador del mapa se mueve.
   - **BUSCAR BASTON** hace pitar el M5. En la consola sale `[RPC] buscar_baston True -> ...`.
   - **Bastón conectado** pasa a `true`.
4. Si un botón RPC da error de tiempo de espera, es que la pasarela no está en marcha o no tiene token.

Cuando funcione, avisad y borro el dashboard antiguo «Baston inteligente».

---

## Cómo explicarlo en la defensa

- **Alias**: el dashboard no apunta a un dispositivo fijo, sino a un alias. Se podría cambiar de bastón sin tocar los widgets.
- **Telemetría frente a atributo**:
  - Los eventos son telemetría (series temporales con fecha).
  - `baston_conectado` es un atributo: es un estado y solo importa su valor actual.
- **RPC**: el botón envía `buscar_baston` al dispositivo. La pasarela lo recibe por HTTP, lo traduce a `PITA,1` y lo manda al M5 por BLE. Después responde a ThingsBoard si ha funcionado.
- **Contador de avisos**: lo calcula la pasarela guardando, por zona, los usuarios distintos que han avisado (`ContadorZonas`). ThingsBoard solo compara `avisos_misma_zona ≥ 3` para lanzar la alarma, y la alarma dispara el correo al ayuntamiento.
