"""Sensor showing the current state of every enabled room."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowLightConfigEntry
from .engine import ACTIVE, HOLD, IDLE, WARMUP
from .entity_sync import enabled_rooms, room_device_info, setup_dynamic_entities
from .manager import RoomFlowLightManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one state sensor per enabled room."""
    manager = entry.runtime_data
    sync = setup_dynamic_entities(
        hass,
        manager,
        async_add_entities,
        enabled_rooms,
        lambda room_id, room_name: RoomFlowLightRoomSensor(manager, entry.entry_id, room_id, room_name),
        entry_id=entry.entry_id,
        domain="sensor",
    )
    entry.async_on_unload(manager.add_listener(sync))


class RoomFlowLightRoomSensor(SensorEntity):
    """Idle, warm-up, active or hold state of a room."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "room_state"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [IDLE, WARMUP, ACTIVE, HOLD]

    def __init__(self, manager: RoomFlowLightManager, entry_id: str, room_id: str, room_name: str) -> None:
        self._manager = manager
        self._room_id = room_id
        self._attr_unique_id = f"{entry_id}_{room_id}_state"
        self._attr_device_info = room_device_info(entry_id, room_id, room_name)

    @property
    def _room(self) -> dict[str, Any]:
        return self._manager.status()["rooms"].get(self._room_id, {})

    @property
    def native_value(self) -> str | None:
        return self._room.get("state")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        room = self._room
        return {
            "daytime": room.get("daytime"),
            "motion": room.get("motion"),
            "locked_after_manual_off": room.get("locked"),
        }

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.add_state_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @callback
    def update_spec(self, spec: Any) -> None:
        """Rooms keep their entity when renamed; only the state changes."""
