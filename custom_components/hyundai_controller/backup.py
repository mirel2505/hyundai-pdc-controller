"""Forward native HA backup preparation to the embedded advisory engine."""
from .thermelyvo_bridge import available

async def async_pre_backup(hass):
    if available():
        from .thermelyvo_engine.backup import async_pre_backup as prepare
        await prepare(hass)

async def async_post_backup(hass):
    if available():
        from .thermelyvo_engine.backup import async_post_backup as finish
        await finish(hass)
