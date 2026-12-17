"""Scene entities: one triggerable scene per daytime of every enabled room that has lights."""

from __future__ import annotations

from collections.abc import Hashable
from typing import Any

from homeassistant.components.scene import Scene
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowLightConfigEntry
from .entity_sync import assign_scene_category, room_device_info, setup_dynamic_entities
from .manager import RoomFlowLightManager


def _wanted(manager: RoomFlowLightManager) -> dict[Hashable, Any]:
    return {
        (room.id, daytime.id): (room.name, daytime.name)
        for room in manager.rooms.values()
        if room.enabled and room.lights
        for daytime in room.daytimes
    }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create scene entities and keep them in sync with the configured rooms and daytimes."""
    manager = entry.runtime_data
    sync = setup_dynamic_entities(
        hass,
        manager,
        async_add_entities,
        _wanted,
        lambda key, spec: RoomFlowLightScene(manager, entry.entry_id, key[0], key[1], *spec),
        entry_id=entry.entry_id,
        domain="scene",
    )
    entry.async_on_unload(manager.add_listener(sync))


class RoomFlowLightScene(Scene):
    """A room scene for one daytime; activating it applies the configured light settings."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        manager: RoomFlowLightManager,
        entry_id: str,
        room_id: str,
        daytime_id: str,
        room_name: str,
        daytime_name: str,
    ) -> None:
        self._manager = manager
        self._room_id = room_id
        self._daytime_id = daytime_id
        self._attr_name = daytime_name
        self._attr_unique_id = f"{entry_id}_{room_id}_{daytime_id}"
        self._attr_device_info = room_device_info(entry_id, room_id, room_name)

    async def async_added_to_hass(self) -> None:
        assign_scene_category(self.hass, self.entity_id)

    @callback
    def update_spec(self, spec: Any) -> None:
        """Follow a renamed daytime."""
        _room_name, daytime_name = spec
        if self._attr_name != daytime_name:
            self._attr_name = daytime_name
            if self.hass is not None:
                self.async_write_ha_state()

    async def async_activate(self, **kwargs: Any) -> None:
        await self._manager.async_activate_scene(
            self._room_id, self._daytime_id, kwargs.get("transition")
        )
