"""Websocket commands used by the editor panel."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .config import ConfigError
from .const import DOMAIN
from .manager import RoomFlowLightManager


def _manager(hass: HomeAssistant) -> RoomFlowLightManager | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        manager = getattr(entry, "runtime_data", None)
        if manager is not None:
            return manager
    return None


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register all commands of this integration."""
    websocket_api.async_register_command(hass, ws_get_state)
    websocket_api.async_register_command(hass, ws_save_config)
    websocket_api.async_register_command(hass, ws_status)
    websocket_api.async_register_command(hass, ws_preview_scene)
    websocket_api.async_register_command(hass, ws_get_log)
    websocket_api.async_register_command(hass, ws_preview_at)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_state"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get_state(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the stored configuration, fresh discovery data and the live status."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", "RoomFlow Light is not loaded")
        return
    connection.send_result(
        msg["id"],
        {
            "config": manager.user_config,
            "discovery": manager.refresh_discovery(),
            "status": manager.status(),
            "sun": list(manager.sun_minutes),
                    },
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/save_config", vol.Required("config"): dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_config(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Validate, store and apply a configuration."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", "RoomFlow Light is not loaded")
        return
    try:
        saved = await manager.async_save_user_config(msg["config"])
    except ConfigError as err:
        connection.send_error(msg["id"], "invalid_config", str(err))
        return
    connection.send_result(msg["id"], {"config": saved})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/status"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_status(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the live state of all rooms."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", "RoomFlow Light is not loaded")
        return
    connection.send_result(msg["id"], manager.status())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/preview_scene",
        vol.Required("room_id"): str,
        vol.Required("lights"): dict,
        vol.Optional("transition"): vol.All(vol.Coerce(float), vol.Range(min=0, max=300)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview_scene(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Apply unsaved scene settings of a room for a live preview in the editor."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", "RoomFlow Light is not loaded")
        return
    try:
        await manager.async_preview_scene(msg["room_id"], msg["lights"], msg.get("transition"))
    except ConfigError as err:
        connection.send_error(msg["id"], "invalid_config", str(err))
        return
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/get_log", vol.Required("room_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get_log(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the decision log of a room."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", "RoomFlow Light is not loaded")
        return
    connection.send_result(msg["id"], {"log": manager.room_log(msg["room_id"])})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/preview_at",
        vol.Required("config"): dict,
        vol.Required("room_id"): str,
        vol.Required("minute"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1439)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview_at(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return what a room would apply at a minute of the day, for the unsaved configuration."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", "RoomFlow Light is not loaded")
        return
    try:
        result = manager.preview_at(msg["config"], msg["room_id"], msg["minute"])
    except ConfigError as err:
        connection.send_error(msg["id"], "invalid_config", str(err))
        return
    connection.send_result(msg["id"], {"preview": result})
