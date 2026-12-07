# Configuración de ThingsBoard

Servidor: ThingsBoard Cloud EU (`https://eu.thingsboard.cloud`), versión PE 4.4.
Todo está ya creado y probado en la cuenta del grupo. Este documento describe qué hay y cómo rehacerlo.

## 1. Perfil y dispositivo

- **Perfil de dispositivo `Baston`**: contiene las 3 reglas de alarma.
- **Dispositivo `Baston-JJ`** (perfil `Baston`), con credenciales de tipo **Access token**. El token está en `pasarela/token.txt`, que no se sube a git.

Claves que envía la pasarela (API HTTP de dispositivos, `POST /api/v1/{token}/telemetry`):

| Clave | Cuándo | Ejemplo |
|---|---|---|
| `evento` | siempre | `choque`, `caida`, `aviso_via` (la petición de ayuda `ayuda` no se envía: la atiende la pasarela con un SMS simulado) |
| `latitude`, `longitude` | siempre | `37.99195`, `-1.13055` |
| `zona` / `zona_id` | siempre | `37.992,-1.131` / `37992178869` |
| `usuario`, `id_evento` | siempre | `u-jj01`, `u-jj01-7-1765...` |
| `intensidad_g`, `distancia_cm` | choque | `3.2`, `25` |
| `resultado` | caída | `cancelada`, `aviso_familiar` |
| `avisos_misma_zona` | solo aviso de vía | `3` (usuarios distintos que han avisado en esa zona) |

Atributos de cliente que escribe la pasarela (`POST /api/v1/{token}/attributes`):

| Atributo | Cuándo | Ejemplo |
|---|---|---|
| `pasarela` | al arrancar | `portatil` |
| `baston_conectado` | al arrancar (`false`), al conectar el M5 (`true`) y al desconectarse (`false`) | `true` / `false` |
| `ultima_latitude`, `ultima_longitude` | al desconectarse el M5: dónde se perdió la conexión | `37.98940`, `-1.13030` |

## 2. Conteo de avisos por zona (en la pasarela)

El conteo **no se hace en ThingsBoard**, sino en Python, en la clase `ContadorZonas` de `pasarela/pasarela.py`. Guarda, para cada zona, el **conjunto de usuarios distintos** que han avisado:
- Cada aviso de vía añade su usuario al conjunto de su zona. Si el mismo usuario avisa dos veces en la zona, cuenta una sola vez.
- Se envía el tamaño del conjunto en la clave `avisos_misma_zona`.
- ThingsBoard solo tiene que comparar ese número con 3 (alarma «Zona conflictiva», más abajo).

El simulador de usuarios usa el mismo contador.

El contador vive en la memoria del programa: al reiniciar la pasarela vuelve a cero. En el diseño final el conteo lo haría la nube con los avisos de todos los usuarios; para el prototipo basta con esto.

## 3. Reglas de alarma

**Perfiles de dispositivos → Baston → Reglas de alarma → pestaña «Real»**. Son las reglas nuevas de la 4.4; las de la pestaña «Antiguo» no se ejecutan en esta cuenta.

| Alarma | Se crea cuando | Se borra cuando | Gravedad | Detalles |
|---|---|---|---|---|
| `Zona conflictiva` | `avisos_misma_zona` ≥ 3 | `avisos_misma_zona` < 3 | Mayor | `Zona ${zona}: ${avisos} avisos de problemas en la via` |
| `Caida sin respuesta` | `evento` = `caida` y `resultado` = `aviso_familiar` | `evento` ≠ `caida` | Crítica | `Caida sin respuesta. Ubicacion: ${lat}, ${lon}` |
| `Peticion de ayuda` (**no salta nunca**: ver el final del apartado 4) | `evento` = `ayuda` | `evento` ≠ `ayuda` | Crítica | `Peticion de ayuda. Ubicacion: ${lat}, ${lon}` |

Si una alarma ya está activa, no se crea otra. Para repetir una prueba en el vídeo, borradla antes (botón ✓ o *Borrar* en la tabla de alarmas).

## 4. Centro de notificaciones (extra)

- **Destinatarios**: `Ayuntamiento` y `Familiar`. Ahora mismo los dos apuntan a los administradores del inquilino, es decir, a vuestro propio correo. Para que vaya a otra persona, cread un usuario con su correo y cambiad el destinatario a «Lista de usuarios».
- **Plantillas** (Web y Email): `Propuesta al ayuntamiento` y `Aviso al familiar`.
- **Reglas**:
  - `Zona conflictiva -> ayuntamiento` (**activa**). Se dispara al crearse la alarma.
  - `Caida o ayuda -> familiar` (**desactivada**). Para parecerse al diseño, el aviso al familiar lo hace la pasarela («el móvil») con un SMS simulado en la consola, sin pasar por la nube. Se puede reactivar si se quiere enseñar también el correo.

La petición de ayuda ya no sube a ThingsBoard (RF5), así que la alarma `Peticion de ayuda` no salta. La alarma `Caida sin respuesta` sigue saltando, porque las caídas sí se registran en la nube para el análisis.

## 5. Dashboard

Se monta a mano siguiendo [GUIA_DASHBOARD_A_MANO.md](GUIA_DASHBOARD_A_MANO.md). Debe quedar así:

| Widget | Qué muestra o hace |
|---|---|
| Mapa (OpenStreetMap, centrado en Murcia) | Dónde ocurrió el último evento (`latitude`/`longitude`), con la etiqueta del tipo de evento. |
| Tarjetas | `avisos_misma_zona`, `baston_conectado` (atributo) y último `evento`. |
| Botones RPC «BUSCAR BASTON» / «PARAR» | RPC bidireccional `buscar_baston` con `true` o `false`. La pasarela lo convierte en `PITA,1` o `PITA,0` por BLE. |
| Botones RPC «Umbral 50/100/150 cm» | RPC `set_umbral` con 50, 100 o 150. La pasarela lo convierte en `UMB,<cm>`. |
| Rueda de umbral (opcional, *Knob control*) | Alternativa a los tres botones: método de escritura `set_umbral` (rango 20-200) y método de lectura `get_umbral`, con el que se muestra el valor actual al abrir el dashboard. |
| Tabla de alarmas | Las alarmas que se activen (en la práctica, «Zona conflictiva» y «Caida sin respuesta»). Desde aquí se pueden reconocer y borrar. |
| Tabla de eventos | `evento`, `usuario`, `zona`, `resultado`, `intensidad_g` y `distancia_cm` de la última semana. |

La pasarela recibe los RPC por *long polling* HTTP (`GET /api/v1/{token}/rpc?timeout=20000`) y responde por `POST /api/v1/{token}/rpc/{id}`:
- Si el bastón está conectado, responde `{"ok": true, "orden": "PITA,1"}`.
- Si no lo está, responde `{"ok": false, "error": "baston no conectado"}`.

El RPC `get_umbral` lo responde la pasarela sin hablar con el M5. Devuelve el último umbral que se mandó **desde la pasarela** (por teclado o desde el dashboard). Vale 100 hasta que se manda uno, aunque el M5 recuerde otro de antes: el M5 guarda su umbral al apagarse, pero no se lo dice a la pasarela.

Los botones RPC solo funcionan con la pasarela en marcha. Sin ella, el dashboard muestra un error de tiempo de espera agotado.
