# Temporal Voice

Bot de Discord de **canales de voz temporales** estilo [tempvoice.xyz](https://tempvoice.xyz/): un usuario entra a un canal "crear voz" y el bot le crea su propio canal privado, que se elimina solo cuando queda vacío.

## Características

- Crea un canal de voz automáticamente al entrar al canal hub.
- **Privado por defecto**: el canal se crea oculto para @everyone; solo el dueño y su whitelist lo ven y pueden entrar.
- Panel de control dentro del canal con:
  - **Renombrar** el canal.
  - **Límite** de usuarios.
  - **Región** de voz (Brasil, Europa, EE. UU., etc.).
  - **Privacidad**: alterna entre **público** (visible para todos) y **privado** (oculto para @everyone, solo dueño y whitelist).
  - **Chat**: abierto para todos, solo whitelist o cerrado.
  - **Sala de espera**: crea un canal de espera y cierra el principal; el dueño admite a quien quiera.
  - **Whitelist** y **blacklist** por usuario.
  - **Invitar** por DM a gente que no está en el canal, incluso si es privado.
  - **Expulsar** gente del canal.
  - **Desbloquear** a usuarios de la blacklist.
  - **Reclamar** el canal solo si el dueño original lo permite.
  - **Permitir reclamo**: activa o desactiva esa opción.
  - **Transferir** el canal a otro miembro conectado.
  - **Eliminar** el canal temporal.
- Solo el **dueño del canal temporal** puede usar su panel (no administradores del servidor).
- Solo el **owner del servidor** puede ejecutar `/setup`.
- Si el dueño se va, otro miembro conectado puede **reclamar** el canal (solo con permiso).
- El canal se elimina automáticamente cuando quedan vacíos tanto el canal principal como la sala de espera.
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

Solo tienes que invitar al bot y ejecutar:

```
/setup
```

El bot crea automáticamente la categoría **Canales temporales** y el canal de voz **➕ Crear canal**. Después solo entra a ese canal y recibirás tu canal temporal.

También puedes indicar tus propios canales:

```
/setup hub:#➕ Crear canal categoria:#Canales temporales plantilla:Sala de {usuario}
```

Todos los parámetros son opcionales.

### Comandos

| Comando | Descripción |
| --- | --- |
| `/setup` | Crea o configura automáticamente la categoría, el canal hub y la plantilla. **Solo owner del servidor**. |
| `/panel` | Vuelve a enviar el panel de control dentro de un canal temporal. |

La plantilla por defecto es `🔊 {usuario}`. Puedes cambiarla en `/setup` con el parámetro `plantilla`, por ejemplo `Sala de {usuario}`.

### Controles del panel

| Botón | Qué hace |
| --- | --- |
| ✏️ Renombrar | Cambia el nombre del canal y de su sala de espera. |
| 👥 Límite | Cambia el número máximo de usuarios (0 = sin límite). |
| 🌍 Región | Cambia la región de voz del canal. |
| 💬 Chat | Alterna entre chat abierto, solo whitelist y cerrado. |
| ⏳ Sala de espera | Crea un canal de espera y cierra el principal; al volver a pulsarlo puedes admitir gente. |
| 🔒 Privacidad | Alterna entre **público** (visible para todos) y **privado** (oculto para @everyone, solo dueño y whitelist). |
| ✅ Whitelist | Permite entrar a usuarios aunque el canal esté privado. |
| ⛔ Blacklist | Bloquea y expulsa a usuarios del canal y de la sala de espera. |
| 📨 Invitar | Da acceso a alguien y le envía un DM con el enlace. |
| 👢 Expulsar | Desconecta a un miembro del canal. |
| 🧹 Desbloquear | Quita a alguien de la blacklist. |
| 🙋 Reclamar | Pide ser dueño si el dueño se fue y lo permitió. |
| 🔑 Permitir reclamo | Activa o desactiva que otros puedan reclamar el canal. |
| 👑 Transferir | Pasa el canal a otro miembro conectado. |
| 🗑️ Eliminar | Borra el canal temporal y su sala de espera. |

**Solo el dueño del canal temporal** puede usar los botones del panel (ni administradores ni otros usuarios).

### Sala de espera

1. Pulsa **⏳ Sala de espera** y después **⏳ Sala de espera** otra vez para abrir la lista de personas.
2. El canal principal se cierra a `@everyone`; solo el dueño, la whitelist y los invitados pueden entrar.
3. Cuando alguien entra a la sala de espera, el bot avisa en el chat del canal principal.
4. Desde el panel de la sala de espera puedes **admitir** a una persona o a todas. Al admitirlas pasan a la whitelist y se mueven al canal principal.
5. Si desactivas la sala de espera, el canal principal vuelve a abrirse (salvo que esté bloqueado).

## 4. Hosting

El bot necesita un proceso que se mantenga encendido (no sirve un hosting web estático). En el panel del hosting:

- Sube los archivos del proyecto (o el ZIP) desde tu PC.
- Comando de inicio: `python bot.py`.
- Variable de entorno: `DISCORD_TOKEN`.
- Opcionalmente `GUILD_ID`.

También puedes desplegarlo con Docker:

```sh
docker build -t temporal-voice .
docker run -e DISCORD_TOKEN=tu_token temporal-voice
```

### Wispbyte

1. Crea una cuenta en [wispbyte.com/client](https://wispbyte.com/client).
2. Crea un servidor y elige la imagen de **Python** (Python 3.12 o superior).
3. Espera a que termine la instalación.
4. Entra a **Files**, sube `Temporal-voice-wispbyte.zip` y pulsa **Unarchive/Extract**. El ZIP ya excluye `.git`, `.env` y `.venv`; no subas esos archivos.
5. En **Startup** configura:
   - **Startup command:** `python bot.py` (si falla, `python3 bot.py`)
   - **Additional Python Packages:** `discord.py python-dotenv` (si el panel no instala `requirements.txt` solo)
   - **Environment Variables:**
     - `PY_FILE` = `bot.py`
     - `REQUIREMENTS_FILE` = `requirements.txt`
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
constants.py      # Plantillas, regiones y textos del panel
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
