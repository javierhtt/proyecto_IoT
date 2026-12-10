# Guía: montar el dashboard `Bastón - Ayuntamiento`

Unos 30-40 minutos. Lo más rápido es importar `dashboard_baston_ayuntamiento.json` (**Dashboards** → **+** → **Import dashboard**). Esta guía explica cómo se monta a mano y por qué está así.

Antes hace falta tener configurado lo de [CONFIGURACION_THINGSBOARD.md](CONFIGURACION_THINGSBOARD.md), y que haya zonas creadas. Para crearlas, desde `pasarela`: `python simulador_usuarios.py --zona-conflictiva`.

Nombres de menú en inglés, como en la interfaz.

```
┌ Zonas conflictivas activas ┬ Zonas con incidencias ┬ Bastón conectado ┐
├──────────────── Mapa: zonas (cuadrados de color) + último evento ────────────────┤
├──────────────────────────────── Leyenda ────────────────────────────────┤
├────────── Estado de las zonas ──────────┬──────── Avisos al ayuntamiento ────────┤
├────────────────────────────── Eventos del bastón ──────────────────────────────┤
```

## 1. Crear el dashboard y los alias

Un alias le dice a los widgets de qué entidades leer.

1. **Dashboards** → **+** → **Create new dashboard** → título `Bastón - Ayuntamiento` → **Add**.
2. Ábrelo → **Edit** (lápiz) → **Entity aliases** (arriba a la derecha).
3. **Add alias** `Baston`: Filter type **Single entity** → Device → `Baston-JJ`.
4. **Add alias** `Zonas`: Filter type **Asset type** → Asset types `Zona` → marca **Resolve as multiple entities**.
   - Sin esa casilla, el alias se queda con **una** zona y los widgets enseñan solo esa.
   - Con el filtro por tipo entran también las zonas que se creen en el futuro.
5. **Save** y guarda el dashboard (✓).

## 2. Fila de tarjetas (arriba)

**Zonas conflictivas activas**: **Add widget** → **Count widgets** → **Alarm count**.
- Datasource: alias `Zonas`.
- Filtro de estado: solo **Active**. Tipo: `Zona conflictiva`.
- Título `Zonas conflictivas activas`, icono `warning`, color rojo.

**Zonas con incidencias registradas**: **Count widgets** → **Entity count**.
- Datasource: alias `Zonas`.
- Título `Zonas con incidencias registradas`, icono `map`.

**Bastón conectado**: **Cards** → **Markdown/HTML Card**.
- Datasource: alias `Baston`, clave **atributo** `baston_conectado` (sin cambiarle el label).
- Activa **Use markdown/HTML value function** y pega:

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

- Oculta el título del widget.
- Se usa esta tarjeta y no una *Value card* porque esta última no tiene diseño horizontal: en una fila baja solo enseña un `false` diminuto.

Pon las tres en la misma fila, con la misma altura.

## 3. Mapa

**Add widget** → **Maps** → **Map**.

Hay cuatro widgets de mapa. Usamos este porque enseña el **estado actual** de cada entidad:

| Widget | Para qué sirve |
|---|---|
| *Map* | Lo que usamos: el estado actual de cada entidad |
| *Route map* | El camino seguido en el tiempo |
| *Trip map* | El camino seguido, con reproducción animada |
| *Image map* | Las entidades sobre un plano (una imagen) |

**Map type**: Map. Provider OpenStreet, layer Mapnik (o OpenFreeMap: son los mismos datos).

**Overlays → Polygons** (las zonas) → **Add polygon**:
- Source **Entity**, alias `Zonas`.
- Polygon key: `perimetro`, de tipo **Timeseries**. Por defecto pone `perimeter`: hay que cambiarlo.
- ⚙ de la fila:
  - **Additional data keys**: `zona`, `usuarios_distintos`, `choques`, `caidas`, `avisos`, `propuesta`.
  - **Fill → color**, modo **Function**:
    ```js
    var n = parseInt(data.usuarios_distintos, 10) || 0;
    if (n >= 3) { return 'rgba(229, 57, 53, 0.5)'; }   // rojo: conflictiva
    if (n === 2) { return 'rgba(251, 140, 0, 0.5)'; }  // naranja: a punto
    if (n === 1) { return 'rgba(67, 160, 71, 0.4)'; }  // verde: un usuario
    return 'rgba(158, 158, 158, 0.3)';                 // gris: resuelta
    ```
  - **Label**: `${usuarios_distintos:0}`. El `:0` quita los decimales.
  - **Tooltip**: `<b>Zona ${zona}</b><br/>${usuarios_distintos} usuarios distintos<br/>${choques} choques · ${caidas} caídas · ${avisos} avisos<br/><i>${propuesta}</i>`

**Overlays → Markers** (el bastón) → **Add marker**:
- Source **Entity**, alias `Baston`. Claves `latitude` / `longitude` de tipo **Timeseries**. El widget las trae escritas por defecto, pero pueden venir como atributo, y entonces el marcador no aparece: quítalas y elígelas otra vez bajo *Timeseries*.
- El marcador enseña el **último evento recibido** por `Baston-JJ`, sea del M5 o del simulador, porque los dos usan el mismo dispositivo.
- ⚙ de la fila:
  - **Additional data keys**: `evento`, `usuario`, `zona`.
  - Marcador **Shape**, color fijo `#1e88e5`.
  - **Label** `${evento}`.
  - **Tooltip** `<b>Último evento: ${evento}</b><br/>Usuario: ${usuario}<br/>Zona: ${zona}`.

**Map settings**: zoom `16`, centro `37.988,-1.1305` (en medio de los 4 sitios del recorrido simulado) y, si existe, ajuste automático a los datos desactivado.

Título del widget: `Zonas conflictivas y último evento`. Ocupa todo el ancho y media pantalla de alto.

## 4. Leyenda

**Cards** → **HTML Card**, sin fuente de datos. En el campo **HTML**:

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

Sin título, en una fila baja justo debajo del mapa.

## 5. Tablas

**Estado de las zonas**: **Tables** → **Entities table**.
- Datasource: alias `Zonas`.
- Columnas (*Timeseries*): `zona`, `usuarios_distintos`, `choques`, `caidas`, `avisos`, `propuesta`, con labels legibles (lápiz de cada clave).
- La propuesta solo aparece mientras la zona tiene la alarma activa.

**Avisos al ayuntamiento**: **Alarm widgets** → **Alarms table**.
- Fuente: alias **`Zonas`**. La alarma la tiene cada zona, no el dispositivo: con el alias `Baston` la tabla saldría vacía.
- Todos los estados, así se ven también las resueltas. Columnas por defecto: *Originator* es el nombre de la zona.
- El botón de detalles de cada fila enseña el *Additional info*.
- Deja activadas las acciones *acknowledge* y *clear*.

**Eventos del bastón**: **Tables** → **Timeseries table**.
- Datasource: alias `Baston`.
- Claves: `evento`, `usuario`, `zona`, `resultado`, `intensidad_g`, `distancia_cm`.
- Ventana de tiempo de **7 días** con agregación **None**. Con medias (*Average*), las columnas de texto salen vacías.
- Las celdas vacías son normales: cada tipo de evento solo manda sus datos.

La ventana de tiempo del dashboard (el reloj de arriba a la derecha) afecta también a la tabla de alarmas y al contador de alarmas. Déjala en los últimos 7 días.

## 6. Probar el ciclo completo

Desde `pasarela`:
1. `python simulador_usuarios.py`
   - Salen 3 zonas (naranja, verde y naranja), ninguna roja.
   - *Zonas conflictivas activas* = 0.
2. `python simulador_usuarios.py --zona-conflictiva choque`
   - La zona de la Catedral (37.984,-1.129) se pone roja.
   - Llega una notificación a la campanita con la propuesta de mobiliario y vegetación.
   - El contador sube a 1.
3. En **Avisos al ayuntamiento**, **Clear** sobre esa alarma:
   - la zona pasa a gris y sus contadores a 0;
   - el contador baja a 0.
4. Repite el paso 2: alarma y notificación nuevas.

Para enseñar otra propuesta: **Clear** y después `--zona-conflictiva caida`, `aviso_via` o `mixta`. Todas usan la misma zona, para no pasar del límite de 5 assets del plan gratuito.

Si quieres empezar de cero (por ejemplo, antes de grabar): **Entities → Assets**, filtra por el perfil `Zona` y borra todas. La rule chain las vuelve a crear con los eventos nuevos.

Si falta alguna zona aunque sus eventos aparezcan en la tabla del bastón, mira **Usage** (uso del plan): con **Assets 5 / 5** la rule chain no puede crear más zonas.

---

## Cómo explicarlo en la defensa

- **Alias**: el dashboard no apunta a entidades fijas, sino a alias. El alias `Zonas` es un filtro por tipo, así que las zonas nuevas aparecen solas.
- **Assets y dispositivos**:
  - El bastón es un **dispositivo**: manda datos.
  - Cada zona es un **asset**: un objeto lógico que no manda nada. Lo crea y actualiza la rule chain a partir de los eventos.
- **Telemetría y atributos**:
  - Los eventos son **telemetría**: una serie con fecha. Por eso la tabla de eventos tiene historial.
  - `baston_conectado` es un **atributo**: un estado del que solo importa el valor actual.
- **Quién cuenta**: la nube, en la rule chain `Zonas`. Así se juntan los eventos de todos los usuarios, que es lo que permite decir «3 personas distintas han tenido problemas aquí».
- **Por qué no hay botones RPC**: el dashboard es del ayuntamiento. «Buscar mi bastón» y el umbral son del usuario, y están en su app (la web de la pasarela).
