# Configuración de ThingsBoard

Servidor: ThingsBoard Cloud EU (`https://eu.thingsboard.cloud`), versión PE 4.4.
Este documento describe todo lo que hay configurado, por qué está así y cómo rehacerlo. El dashboard se monta con [GUIA_DASHBOARD_A_MANO.md](GUIA_DASHBOARD_A_MANO.md).

## 0. Visión general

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

Cada pieza tiene un papel:
- La **pasarela** solo dice qué pasó, dónde y a qué usuario anónimo le pasó.
- La **nube** cuenta usuarios distintos por zona, decide cuándo una zona es conflictiva y avisa al ayuntamiento.

Así el conteo junta los eventos de **todos** los usuarios, y no solo los de un móvil.

## 1. Perfil y dispositivo

- **Perfil de dispositivo `Baston`**, sin reglas de alarma (ver las decisiones del apartado 6).
- **Dispositivo `Baston-JJ`** (perfil `Baston`), con credenciales de tipo **Access token**. El token está en `pasarela/token.txt`, que no se sube a git. El simulador de usuarios usa el mismo dispositivo: los eventos se distinguen por `usuario`.

Telemetría que envía la pasarela (`POST /api/v1/{token}/telemetry`):

| Clave | Cuándo | Ejemplo |
|---|---|---|
| `evento` | siempre | `choque`, `caida`, `aviso_via`. La petición de ayuda (`ayuda`) **no se envía**: la atiende la pasarela con un SMS simulado |
| `latitude`, `longitude` | siempre | `37.9917`, `-1.1312` |
| `zona` | siempre | `37.992,-1.131`: centro de la celda de 0,001° (unos 110 × 90 m) |
| `usuario`, `id_evento` | siempre | `u-jj01`, `u-jj01-7-1765...` |
| `intensidad_g`, `distancia_cm` | choque | `3.2`, `25` |
| `resultado` | caída | `cancelada`, `aviso_familiar` |

Atributos de cliente que escribe la pasarela (`POST /api/v1/{token}/attributes`):

| Atributo | Cuándo | Ejemplo |
|---|---|---|
| `pasarela` | al arrancar | `portatil` |
| `baston_conectado` | al arrancar (`false`), al conectar el M5 (`true`) y al desconectarse (`false`) | `true` / `false` |
| `ultima_latitude`, `ultima_longitude` | al desconectarse el M5: dónde se perdió la conexión | `37.9889`, `-1.1281` |

**RPC.** La pasarela sigue atendiendo `buscar_baston`, `set_umbral` y `get_umbral` por *long polling* (`GET /api/v1/{token}/rpc`), aunque el dashboard ya no tiene botones RPC. Esas órdenes se dan desde la web de la pasarela, que hace de app del móvil. Se podrían volver a añadir botones al dashboard sin tocar código.

## 2. Perfil de asset `Zona` y su alarma

Cada zona es un **asset** con el perfil `Zona`, llamado `Zona <lat,lon>` (por ejemplo, `Zona 37.992,-1.131`). No se crean a mano: los crea la rule chain `Zonas` (apartado 3) cuando llega el primer evento de esa zona.

**Asset profiles → `Zona`** (sin rule chain propia) → **Alarm rules** → `Zona conflictiva`:

| Argumento | Clave (latest telemetry) |
|---|---|
| `usuarios` | `usuarios_distintos` |
| `zona` | `zona` |
| `choques` | `choques` |
| `caidas` | `caidas` |
| `avisos` | `avisos` |

- **Condición**: `usuarios >= 3`. Gravedad **Major**. Siempre activa.
- **Additional info**: `Zona ${zona}: ${usuarios} usuarios distintos con incidencias (${choques} choques, ${caidas} caidas, ${avisos} avisos de via)`
- **Sin condición de borrado**: la borra el ayuntamiento a mano (Clear) cuando resuelve el problema.

El texto de *Additional info* se escribe al crearse la alarma y no se reescribe al actualizarse. Los valores actuales de la zona están en su telemetría y en el dashboard.

Telemetría de cada zona:
- `zona`;
- `usuarios`: lista separada por comas;
- `usuarios_distintos`, `choques`, `caidas`, `avisos`;
- `ultimo_evento`;
- `latitude`, `longitude`: centro de la celda;
- `perimetro`: las 4 esquinas de la celda, para el mapa;
- `propuesta`, `motivo`: solo mientras la alarma está activa.

## 3. Rule chain `Zonas`

**Root Rule Chain**: nodo `Save Timeseries` —Success→ nodo *rule chain* `Zonas`.

| # | Nodo | Configuración |
|---|---|---|
| 1 | Filter → script `Es incidencia` | Ver script |
| 2 | Action → create relation `Crear o buscar zona` | From originator to target entity · tipo `IncidenciaEn` · Asset · nombre `Zona $[zona]` · perfil `Zona` · crear si no existe ✅ · cambiar originador ✅ · quitar relaciones ❌ |
| 3 | Enrichment → originator attributes `Leer estado zona` | Latest telemetry `usuarios, choques, caidas, avisos` → Metadata · sin fallo si faltan · sin timestamp |
| 4 | Transformation → script `Contar usuarios e incidencias` | Ver script |
| 5 | Action → save time series `Guardar zona` | **Use server timestamp ✅** |

Conexiones: Input → 1 —True→ 2 —Success→ 3 —Success→ 4 —Success→ 5.

**Cómo funciona:**
- Desde el nodo 2, el *originator* del mensaje ya no es el bastón, sino el asset de la zona. Por eso los nodos 3 y 5 leen y escriben en la zona.
- Usar la hora del servidor en el nodo 5 hace que la zona guarde la hora de llegada. Si guardara la del evento, un evento antiguo sacado de la cola de la pasarela podría quedar «antes» del estado actual y no contar como último valor.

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

**Limitación.** El nodo lee el estado de la zona, lo modifica y lo guarda. Si llegan dos eventos de la misma zona casi a la vez, los dos pueden leer el mismo estado, y uno de los dos se pierde. Con un bastón real no pasa, y el simulador espera 1 s entre envíos para evitarlo. En un despliegue real se resolvería con un campo calculado o una base de datos con escritura atómica.

## 4. Centro de notificaciones y rule chain `Ayuntamiento`

**Destinatario** `Ayuntamiento`: Platform users → Tenant administrators. Es decir, el correo de la cuenta, que hace de ayuntamiento.

**Plantilla** `Propuesta al ayuntamiento`: tipo *Rule node*, solo **Web** (ver el apartado 6 sobre el correo).
- **Asunto**: `Zona conflictiva ${zona}`
- **Mensaje**: `${usuarios_distintos} usuarios distintos han tenido incidencias en esta zona (${desglose}). Causa más probable: ${motivo}. Actuación propuesta: ${propuesta} Se recomienda una inspección técnica antes de actuar.`
- **Icono**: `report_problem` en naranja.
- **Botón** «Ver en el mapa» → Open URL `${mapa}`, que abre OpenStreetMap en la zona.

No hay regla de notificación (*Rules*): el aviso lo manda la rule chain. Si además se creara una regla, el aviso llegaría dos veces.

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

«Alarm Updated» no se conecta a propósito. Mientras la alarma está activa, los avisos nuevos de la zona solo la actualizan, sin mandar más notificaciones.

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

## 5. Dashboard `Bastón - Ayuntamiento`

Se monta con [GUIA_DASHBOARD_A_MANO.md](GUIA_DASHBOARD_A_MANO.md), o se importa del JSON (apartado 7). Está pensado para el ayuntamiento y **no tiene botones RPC**.

| Widget | Qué muestra | Alias |
|---|---|---|
| Tarjeta *Alarm count* | Zonas conflictivas activas | `Zonas` |
| Tarjeta *Entity count* | Zonas con incidencias registradas. Solo crece: una zona resuelta sigue existiendo, con sus contadores a 0 | `Zonas` |
| Tarjeta *Markdown/HTML* | Bastón conectado: atributo `baston_conectado` | `Baston` |
| Mapa (*Map*) | Polígonos de las zonas, de color según los usuarios distintos, y un marcador con el último evento del bastón | `Zonas` y `Baston` |
| Leyenda (*HTML Card*) | Qué significa cada color del mapa | — |
| Tabla de zonas (*Entities table*) | Zona, usuarios distintos, choques, caídas, avisos y propuesta | `Zonas` |
| Tabla de alarmas (*Alarms table*) | Alarmas `Zona conflictiva`. Desde aquí el ayuntamiento hace Clear al resolver una zona | `Zonas` |
| Tabla de eventos (*Timeseries table*) | Historial de eventos del bastón | `Baston` |

## 6. Decisiones de diseño

- **El conteo se hace en la nube.** Antes lo hacía la pasarela (`ContadorZonas`), que solo veía los eventos de su propio móvil, y había una única alarma en el dispositivo compartida por todas las zonas. Eso provocaba avisos repetidos. Ahora cada zona es un asset con su propia alarma.
- **Cuentan choques, caídas y avisos de vía**, no solo los avisos del botón C, como dice `funcionalidad_general.txt`. Cada usuario cuenta **una sola vez** por zona.
- **Ciclo de una zona:**
  1. Se cuentan los usuarios distintos.
  2. Al llegar a 3 se crea la alarma, con **un solo** aviso al ayuntamiento.
  3. Los eventos posteriores solo actualizan la alarma.
  4. El ayuntamiento la borra (Clear) al resolver el problema, y la zona vuelve a 0.
  5. Si el problema reaparece, hay un aviso nuevo.
- **La propuesta es una deducción, no un diagnóstico.** Se elige por el tipo de incidencia que domina, y el empate equivale a inspección técnica. El sistema sabe dónde y cómo tropiezan los usuarios, pero la causa la confirma un técnico.
- **Sin alarma de caída en la nube.** El aviso urgente al familiar lo da el móvil (SMS simulado) sin depender de la nube. La nube solo registra la caída para el análisis de zonas.
- **Sin correo.** La cuenta gratuita de ThingsBoard Cloud lo bloquea: el nodo de envío devuelve `"Email sending is disabled due to API limits!"`, y el nodo *Send email* con SMTP propio también aparece deshabilitado. Se usa la notificación Web del centro de notificaciones. En un despliegue real se activaría el correo con un servidor propio.
- **Sin botones RPC en el dashboard.** El dashboard es para el ayuntamiento. «Buscar mi bastón» y el umbral son cosas del usuario, y se hacen desde la web de la pasarela (`pasarela/pasarela_web.py`).
- **Límites del plan gratuito** (página *Usage*):
  - **5 assets**: como mucho 5 zonas. A partir de la sexta, el nodo `Crear o buscar zona` falla y el evento no cuenta para ninguna zona, aunque se guarda en el bastón. Por eso la ubicación simulada de la pasarela solo recorre 4 sitios del casco antiguo (Plaza Circular, Campus de La Merced, Plaza de las Flores y Catedral), con un paseo corto que no sale de la celda de cada uno, y el simulador usa esas mismas 4 zonas: los eventos del M5 real y los simulados caen siempre en las mismas zonas. En un despliegue real no existiría este límite.
  - **3 rule chains**: Root, `Zonas` y `Ayuntamiento`. Ya no cabe ninguna más, y por eso todo está repartido entre esas tres.
- **Trabajo futuro: categoría en los avisos de vía.** Que el usuario elija en la app qué ha encontrado (obra, acera estrecha, mobiliario, vegetación, bordillo o pavimento), para que la propuesta sea concreta y no deducida.

## 7. Copia de la configuración (JSON)

En esta carpeta están las exportaciones:

| Archivo | Qué es | Cómo se importa |
|---|---|---|
| `dashboard_baston_ayuntamiento.json` | El dashboard | **Dashboards** → **+** → **Import dashboard** |
| `rule_chain_zonas.json` | Rule chain `Zonas` | **Rule chains** → **+** → **Import rule chain** |
| `rule_chain_ayuntamiento.json` | Rule chain `Ayuntamiento` | Igual |
| `rule_chain_root.json` | Root Rule Chain con las dos llamadas | Igual, y después marcarla como raíz (*Make root*) |

Orden para rehacerlo en una cuenta nueva:
1. Perfil `Baston` y dispositivo `Baston-JJ` (apartado 1).
2. Perfil de asset `Zona` con su alarma (apartado 2).
3. Destinatario y plantilla (apartado 4).
4. Importar las rule chains `Zonas` y `Ayuntamiento`, y después la Root.
5. Importar el dashboard y revisar sus alias (`Baston` → `Baston-JJ`, `Zonas` → tipo de asset `Zona`).

En la cuenta gratuita no se pueden importar rule chains sin borrar antes las que hay, por el límite de 3.

Al importar una rule chain, ThingsBoard puede pedir que se vuelvan a elegir las referencias a otras rule chains, a la plantilla o al destinatario, porque sus identificadores cambian de una cuenta a otra.
