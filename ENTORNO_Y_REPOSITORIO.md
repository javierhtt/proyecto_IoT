# Entorno de la pasarela y subida al repositorio

Este documento tiene tres partes:

1. [Replicar el entorno en Linux](#1-replicar-el-entorno-en-linux) (para Javi).
2. [Subir el proyecto al repositorio](#2-subir-el-proyecto-al-repositorio) (para quien lo sube).
3. [Instrucciones para el Claude de Javi](#3-instrucciones-para-el-claude-de-javi): cómo crear en su equipo los archivos que **no** están en el repositorio.

## Archivos que NO se suben al repositorio

| Archivo o carpeta | Por qué no se sube | Quién lo crea |
|---|---|---|
| `pasarela/token.txt` | Es una credencial (token del dispositivo `Baston-JJ` de ThingsBoard) | A mano, cada persona (ver parte 3) |
| `pasarela/cola_eventos.json` | Son datos locales de eventos pendientes de enviar | La pasarela, sola |
| `.venv/` | Es el entorno virtual de Python, distinto en cada equipo | `python3 -m venv .venv` |
| `__pycache__/` y `*.pyc` | Caché que genera Python | Python, solo |

Todos ellos están en el archivo `.gitignore`, así que `git add .` no los incluye.

---

## 1. Replicar el entorno en Linux

Los comandos sirven para Ubuntu o Debian. Se ejecutan desde la carpeta del proyecto (`proyecto_IoT`).

```bash
# 1. Una sola vez: Python con venv y Bluetooth (BlueZ)
sudo apt install python3 python3-venv bluez

# 2. Crear el entorno virtual dentro del proyecto
cd proyecto_IoT
python3 -m venv .venv

# 3. Activarlo (en cada terminal nueva)
source .venv/bin/activate

# 4. Instalar las dependencias (solo la primera vez)
pip install -r pasarela/requirements.txt

# 5. Arrancar la pasarela
cd pasarela
python pasarela.py
```

- Sabrás que el entorno está activo porque aparece `(.venv)` al principio de la línea de comandos.
- Para salir de él: `deactivate`.
- En Windows, el paso 3 es `.\.venv\Scripts\Activate.ps1`. Lo demás es igual.

### Otros modos de la pasarela

```bash
python pasarela.py --sin-tb       # solo Bluetooth, sin ThingsBoard
python pasarela.py --sin-ble      # sin M5: se escriben los mensajes a mano
python simulador_usuarios.py --sin-tb               # simulador: solo imprime
python simulador_usuarios.py --zona-conflictiva     # simulador: envía a ThingsBoard
```

### Pruebas automáticas (desde la carpeta del proyecto)

```bash
python -m unittest discover -s pruebas -v
```

### Token de ThingsBoard

La pasarela lo lee de `pasarela/token.txt` o de la variable de entorno `TB_TOKEN`:

```bash
# Opción A: archivo (la que usa el proyecto)
echo "EL_TOKEN" > pasarela/token.txt

# Opción B: variable de entorno (solo dura mientras la terminal esté abierta)
export TB_TOKEN="EL_TOKEN"
```

El token se pasa por un canal privado. No va en el repositorio ni en capturas.

### Bluetooth en Linux

```bash
systemctl status bluetooth        # debe aparecer "active (running)"
sudo systemctl start bluetooth    # si no está activo
bluetoothctl list                 # debe aparecer un adaptador
```

- `bleak` usa BlueZ por D-Bus y normalmente no necesita `sudo`. Si da error de permisos, ejecutarlo desde una sesión de escritorio normal, no por SSH.
- Si el portátil no tiene adaptador Bluetooth, `--sin-ble` y el simulador funcionan igual.

---

## 2. Subir el proyecto al repositorio

Desde la carpeta `proyecto_IoT`. Sustituye `<URL_DEL_REPOSITORIO>` por la dirección del repositorio, por ejemplo `https://github.com/usuario/proyecto_IoT.git`.

### 2.1 Primera vez

```bash
cd proyecto_IoT

# Identidad (solo si git no la conoce todavía)
git config --global user.name "Tu nombre"
git config --global user.email "tu_correo@ejemplo.com"

# Crear el repositorio local
git init
git branch -M main

# Comprobar qué se va a subir (NO deben salir token.txt, cola_eventos.json, .venv ni __pycache__)
git status
git add .
git status

# Primer commit
git commit -m "Prototipo del baston inteligente: M5, pasarela, simulador y documentacion"

# Conectar con el repositorio remoto y subir
git remote add origin <URL_DEL_REPOSITORIO>
git push -u origin main
```

### 2.2 Comprobar que no se cuela nada sensible

Antes del `git commit`:

```bash
git status --short                     # lista lo que va a subirse
git ls-files | grep -E "token|cola_eventos|\.venv|__pycache__"
```

El segundo comando **no debe imprimir nada**. Si imprime algo, ese archivo está dentro del repositorio:

```bash
git rm --cached pasarela/token.txt     # lo saca del repositorio sin borrarlo del disco
```

Y si ya se hizo un commit con el token, ese token hay que **renovarlo en ThingsBoard**. Borrarlo después del commit no basta, porque queda en el historial.

### 2.3 Cambios posteriores

```bash
git status
git add .
git commit -m "Descripcion corta del cambio"
git push
```

### 2.4 Descargar el proyecto en otro equipo (Javi)

```bash
git clone <URL_DEL_REPOSITORIO>
cd proyecto_IoT
# y continuar con la parte 1 (entorno) y la parte 3 (archivos que faltan)
```

Para actualizar un clon que ya existe:

```bash
git pull
```

### 2.5 Si Git dice que no puede subir

| Mensaje | Qué hacer |
|---|---|
| `rejected ... fetch first` | Alguien subió antes: `git pull --rebase` y después `git push` |
| `Authentication failed` | En GitHub hace falta un token personal o una clave SSH, no la contraseña de la cuenta |
| `fatal: not a git repository` | No estás en la carpeta del proyecto, o falta `git init` |

---

## 3. Instrucciones para el Claude de Javi

Este bloque está escrito para pegárselo a Claude (o seguirlo a mano) después de clonar el repositorio. Explica cómo crear en el equipo los archivos que `.gitignore` deja fuera.

> **Contexto.** Estás en el proyecto `proyecto_IoT` (bastón inteligente: M5Stack + pasarela Python + ThingsBoard). El repositorio no incluye cuatro cosas, porque están en `.gitignore`. Prepáralas en este equipo (Linux) siguiendo estos pasos, desde la raíz del proyecto.
>
> **1. Entorno virtual `.venv/`.** Comprueba que hay Python 3.10 o superior (`python3 --version`). Si falta `venv`, instala `python3-venv` y `bluez` con `sudo apt install python3 python3-venv bluez` (pide confirmación al usuario antes de usar `sudo`). Después ejecuta:
> ```bash
> python3 -m venv .venv
> source .venv/bin/activate
> pip install -r pasarela/requirements.txt
> python -c "import bleak; print('bleak ok')"
> ```
> La última línea debe imprimir `bleak ok`.
>
> **2. `pasarela/token.txt`.** Es el token del dispositivo `Baston-JJ` de ThingsBoard. **No lo inventes ni lo busques en otros archivos.** Pídeselo al usuario. Si lo tiene, créalo con una sola línea y sin espacios ni saltos de línea de más:
> ```bash
> printf '%s' "TOKEN_QUE_DA_EL_USUARIO" > pasarela/token.txt
> chmod 600 pasarela/token.txt
> ```
> No repitas el token en tus respuestas. Si el usuario aún no lo tiene, puedes arrancar la pasarela con `--sin-tb` o `--sin-ble` hasta que lo consiga. Comprueba que el archivo está ignorado con `git check-ignore pasarela/token.txt` (debe imprimir la ruta).
>
> **3. `pasarela/cola_eventos.json`.** Lo crea la pasarela sola al guardar el primer evento pendiente. No hace falta crearlo. Si el usuario lo quiere vacío de antemano: `echo "[]" > pasarela/cola_eventos.json`.
>
> **4. `__pycache__/` y `*.pyc`.** Los genera Python sin que hagas nada al ejecutar los programas. No los crees ni los subas.
>
> **5. Comprobación final.** Ejecuta las pruebas, que no necesitan hardware ni token:
> ```bash
> python -m unittest discover -s pruebas -v
> ```
> Todas deben pasar. Después, `git status` no debe mostrar ninguno de los cuatro elementos anteriores como archivos nuevos.
>
> **Reglas.** No subas nunca `token.txt`. No uses `sudo` sin que el usuario lo apruebe. Si algo falla, enseña el error completo en vez de adivinar.

### Comprobación rápida en el equipo de Javi

```bash
source .venv/bin/activate
cd pasarela
python pasarela.py --sin-tb          # debe decir "[BLE] Buscando Baston-JJ ..."
```

Si busca el bastón sin dar error, el entorno está bien. Para la prueba completa con ThingsBoard hace falta además `token.txt` y el M5 encendido.
