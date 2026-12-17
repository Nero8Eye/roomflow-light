"""Switches: one for the whole engine and one per enabled room to pause its automation."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowLightConfigEntry
from .const import DOMAIN
from .entity_sync import enabled_rooms, room_device_info, setup_dynamic_entities
from .manager import RoomFlowLightManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the global switch and the per-room switches."""
    manager = entry.runtime_data
    async_add_entities([RoomFlowLightEnabledSwitch(manager, entry.entry_id)])
    sync = setup_dynamic_entities(
        hass,
        manager,
        async_add_entities,
        enabled_rooms,
        lambda room_id, room_name: RoomFlowLightRoomSwitch(manager, entry.entry_id, room_id, room_name),
        entry_id=entry.entry_id,
        domain="switch",
        keep_unique_ids=frozenset({f"{entry.entry_id}_enabled"}),
    )
    entry.async_on_unload(manager.add_listener(sync))


class RoomFlowLightEnabledSwitch(SwitchEntity):
    """Turns room lighting automation on or off."""

    _attr_has_entity_name = True
    _attr_translation_key = "enabled"
    _attr_should_poll = False

    def __init__(self, manager: RoomFlowLightManager, entry_id: str) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry_id}_enabled"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="RoomFlow Light",
        )

    @property
    def is_on(self) -> bool:
        return self._manager.enabled

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.add_listener(self._handle_manager_update))

    @callback
    def _handle_manager_update(self) -> None:
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._manager.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._manager.async_set_enabled(False)


class RoomFlowLightRoomSwitch(SwitchEntity):
    """Turns the automation of a single room on or off."""

    _attr_has_entity_name = True
    _attr_translation_key = "room_enabled"
    _attr_should_poll = False

    def __init__(self, manager: RoomFlowLightManager, entry_id: str, room_id: str, room_name: str) -> None:
        self._manager = manager
        self._room_id = room_id
        self._attr_unique_id = f"{entry_id}_{room_id}_automation"
        self._attr_device_info = room_device_info(entry_id, room_id, room_name)

    @property
    def is_on(self) -> bool:
        room = self._manager.rooms.get(self._room_id)
        return room is not None and not room.paused

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.add_listener(self._handle_manager_update))

    @callback
    def _handle_manager_update(self) -> None:
        self.async_write_ha_state()

    @callback
    def update_spec(self, spec: Any) -> None:
        """Nothing to update; the state follows the manager."""

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._manager.async_set_room_paused(self._room_id, False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._manager.async_set_room_paused(self._room_id, True)
