from __future__ import annotations

DEFAULT_TEMPLATE = "🔊 {usuario}"
WAITING_ROOM_PREFIX = "⏳ Espera · "

CHAT_LABELS = {
    "open": "Abierto",
    "whitelist": "Solo whitelist",
    "closed": "Cerrado",
}

# Regiones estáticas; actualizar manualmente si Discord cambia regiones.
REGION_LABELS = {
    "automatic": "Automática (solo opción válida)",
    "brazil": "Brasil (deprecated)",
    "eu-central": "Europa Central (deprecated)",
    "eu-west": "Europa Occidental (deprecated)",
    "hongkong": "Hong Kong (deprecated)",
    "india": "India (deprecated)",
    "japan": "Japón (deprecated)",
    "rotterdam": "Róterdam (deprecated)",
    "russia": "Rusia (deprecated)",
    "singapore": "Singapur (deprecated)",
    "southafrica": "Sudáfrica (deprecated)",
    "south-korea": "Corea del Sur (deprecated)",
    "sydney": "Sídney (deprecated)",
    "us-central": "EE. UU. Central (deprecated)",
    "us-east": "EE. UU. Este (deprecated)",
    "us-south": "EE. UU. Sur (deprecated)",
    "us-west": "EE. UU. Oeste (deprecated)",
    "dubai": "Dubái (deprecated)",
}
# ⚠️ Discord eliminó la selección manual de región de voz (rtc_region deprecado).
# Solo "Automática" funciona. Las demás se mantienen por compatibilidad visual.
