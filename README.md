# Temporal Voice

Bot de Discord de **canales de voz temporales** estilo [tempvoice.xyz](https://tempvoice.xyz/): un usuario entra a un canal "crear voz" y el bot le crea su propio canal privado, que se elimina solo cuando queda vacío.

## Características

- Crea un canal de voz automáticamente al entrar al canal hub.
- El dueño puede **renombrar**, cambiar el **límite de usuarios**, **bloquear/desbloquear** y **eliminar** su canal.
- Si el dueño se va, otro miembro conectado puede **reclamar** el canal.
- El canal se elimina automáticamente unos segundos después de quedar vacío.
- Panel de control con botones dentro del propio canal.
- Configuración por servidor con `/setup`, guardada en `data/state.json`.

## Requisitos

- Python **3.10 o superior**.
- Una aplicación de bot en el [Discord Developer Portal](https://discord.com/developers/applications).

## 1. Crear la aplicación en Discord

1. Entra al Developer Portal y crea una **New Application**.
2. Ve a **Bot** y pulsa **Reset Token**. Copia el token (no lo compartas).
3. No hace falta activar intents privilegiados: el bot solo usa `GUILD_VOICE_STATES`.
4. Para invitar al bot, usa este enlace:

```
https://discord.com/oauth2/authorize?client_id=1581314166717943892&permissions=286346256&scope=bot%20applications.commands
```

También puedes generarlo en **OAuth2 → URL Generator** con los scopes `bot` y `applications.commands`, y estos permisos:

- Gestionar canales
- Gestionar roles
- Ver canales
- Enviar mensajes
- Insertar enlaces
- Leer historial de mensajes
- Conectar
- Mover miembros

## 2. Ejecutar en local

```sh
git clone git@github.com:maxNik98/Temporal-voice.git
cd Temporal-voice

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Crea tu archivo `.env` a partir del ejemplo:

```sh
cp .env.example .env
```

Edita `.env` y pega el token:

```env
DISCORD_TOKEN=tu_token_aqui

# Opcional pero recomendado: los comandos aparecen al instante
GUILD_ID=ID_DE_TU_SERVIDOR
```

Arranca el bot:

```sh
python bot.py
```

## 3. Configurar el servidor

1. Crea una categoría, por ejemplo **Canales temporales**.
2. Dentro, crea un canal de voz, por ejemplo **➕ Crear canal**.
3. Asegúrate de que el bot pueda ver y conectarse a ese canal.
4. Ejecuta el comando:

```
/setup hub:#➕ Crear canal categoria:#Canales temporales
```

5. Entra al canal hub: el bot creará tu canal temporal y moverá automáticamente.

### Comandos

| Comando | Descripción |
| --- | --- |
| `/setup` | Configura el canal hub, la categoría y la plantilla de nombres. Solo administradores. |
| `/panel` | Vuelve a enviar el panel de control dentro de un canal temporal. |

La plantilla por defecto es `🔊 {usuario}`. Puedes cambiarla en `/setup` con el parámetro `plantilla`, por ejemplo `Sala de {usuario}`.

## 4. Hosting

El bot necesita un proceso que se mantenga encendido (no sirve un hosting web estático). En el panel del hosting:

- Conecta este repositorio de GitHub.
- Comando de inicio: `python bot.py`.
- Variable de entorno: `DISCORD_TOKEN`.
- Opcionalmente `GUILD_ID`.

También puedes desplegarlo con Docker:

```sh
docker build -t temporal-voice .
docker run -e DISCORD_TOKEN=tu_token temporal-voice
```

### Wispbyte

Tu repo es público, así que Wispbyte puede leerlo sin token de GitHub:

1. Crea una cuenta en [wispbyte.com/client](https://wispbyte.com/client).
2. Crea un servidor y elige la imagen de **Python** (Python 3.12 o superior).
3. Espera a que termine la instalación.
4. Entra a **Files → GitHub** y conecta este repositorio:
   `https://github.com/maxNik98/Temporal-voice`
5. En **Startup** configura:
   - **Startup command:** `python bot.py` (si falla, `python3 bot.py`)
   - **Additional Python Packages:** `discord.py python-dotenv` (si el panel no instala `requirements.txt` solo)
   - **Environment Variables:**
     - `DISCORD_TOKEN` = el token de tu bot
     - `GUILD_ID` = el ID de tu servidor (opcional)
6. Abre la **Console** y pulsa **Start**.
7. Revisa la consola: debe aparecer `Conectado como ...` y el enlace de invitación.

Si la consola dice `No module named 'discord'`, instala las dependencias desde la consola del servidor:

```sh
pip install -r requirements.txt
```

### Nota sobre persistencia

La configuración se guarda en `data/state.json`, que está en `.gitignore`. Si el hosting borra los archivos en cada despliegue, tendrás que ejecutar `/setup` otra vez después de cada actualización. Para evitarlo, usa un hosting con disco persistente o ejecuta `/setup` de nuevo.

## Estructura

```
bot.py            # Eventos, comandos y lógica principal
state.py          # Configuración persistente en JSON
views.py          # Botones, modales y panel de control
requirements.txt
Dockerfile
Procfile
```

## Seguridad

- **Nunca** subas el archivo `.env` al repositorio.
- Si el token se filtra, pulsa **Reset Token** en el Developer Portal inmediatamente.
- El bot no necesita el permiso de Administrador; usa solo los permisos indicados.

## Licencia

MIT
