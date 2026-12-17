"""RoomFlow Light: room based lighting with a graphical editor for room relations."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PANEL_ELEMENT, PANEL_URL_PATH, STATIC_URL, VERSION
from .manager import RoomFlowLightManager
from .websocket_api import async_register_websocket_commands

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = ["scene", "sensor", "switch"]

type RoomFlowLightConfigEntry = ConfigEntry[RoomFlowLightManager]

_FRONTEND_DIR = Path(__file__).parent / "frontend"
_STATIC_REGISTERED = f"{DOMAIN}_static_registered"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the websocket API and the static frontend files once."""
    async_register_websocket_commands(hass)
    if not hass.data.get(_STATIC_REGISTERED):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(_FRONTEND_DIR), cache_headers=False)]
        )
        hass.data[_STATIC_REGISTERED] = True
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RoomFlowLightConfigEntry) -> bool:
    """Start the manager and register the editor panel."""
    manager = RoomFlowLightManager(hass)
    await manager.async_start()
    entry.runtime_data = manager

    await panel_custom.async_register_panel(
        hass,
        webcomponent_name=PANEL_ELEMENT,
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{STATIC_URL}/roomflow-light-panel.js?v={VERSION}",
        sidebar_title="RoomFlow Light",
        sidebar_icon="mdi:lightbulb-group-outline",
        require_admin=True,
        config={},
        embed_iframe=False,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RoomFlowLightConfigEntry) -> bool:
    """Stop the manager and remove the panel."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    return unloaded
