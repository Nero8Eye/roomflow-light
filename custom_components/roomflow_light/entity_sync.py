"""Helpers for entities that exist once per room (or per room daytime) and follow the config."""

from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import Any, Protocol

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    category_registry as cr,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .manager import RoomFlowLightManager


class DynamicEntity(Protocol):
    """Entity that can be updated when its specification changes."""

    entity_id: str
    unique_id: str | None

    def update_spec(self, spec: Any) -> None: ...


def room_device_info(entry_id: str, room_id: str, room_name: str) -> DeviceInfo:
    """Device that groups all entities of one room."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_{room_id}")},
        name=_room_device_name(room_name),
        suggested_area=room_name,
    )


def enabled_rooms(manager: RoomFlowLightManager) -> dict[Hashable, Any]:
    """Specification (the room name) for every enabled room, keyed by room id."""
    return {room.id: room.name for room in manager.rooms.values() if room.enabled}


def _room_device_name(room_name: str) -> str:
    return f"RoomFlow Light {room_name}"


SCENE_CATEGORY_NAME = "RoomFlow Light"


@callback
def assign_scene_category(hass: HomeAssistant, entity_id: str) -> None:
    """Put a scene of this integration into the «RoomFlow Light» scene category.

    The category is created on demand. A scene that already has a category keeps it, so a
    different choice of the user is respected.
    """
    categories = cr.async_get(hass)
    category = next(
        (c for c in categories.async_list_categories(scope="scene") if c.name == SCENE_CATEGORY_NAME),
        None,
    )
    if category is None:
        category = categories.async_create(name=SCENE_CATEGORY_NAME, scope="scene")
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is not None and "scene" not in entry.categories:
        registry.async_update_entity(entity_id, categories={**entry.categories, "scene": category.category_id})


@callback
def sync_room_devices(hass: HomeAssistant, manager: RoomFlowLightManager, entry_id: str) -> None:
    """Keep the room devices in line with the rooms.

    A room is a Home Assistant area, so its device is placed in that area (only while the device has
    none, so a later choice of the user stays). A renamed room renames its device (unless the user
    chose a name of their own), and the device of a room that no longer has any entity is removed.
    """
    registry = dr.async_get(hass)
    areas = ar.async_get(hass)
    entities = er.async_get(hass)
    prefix = f"{entry_id}_"
    rooms = {room.id: room for room in manager.rooms.values()}
    for device in dr.async_entries_for_config_entry(registry, entry_id):
        room_id = next(
            (
                ident[len(prefix):]
                for domain, ident in device.identifiers
                if domain == DOMAIN and ident.startswith(prefix)
            ),
            None,
        )
        if room_id is None:
            continue  # the main device of the integration
        room = rooms.get(room_id)
        if room is not None and room.enabled:
            wanted = _room_device_name(room.name)
            if device.name != wanted and device.name_by_user is None:
                registry.async_update_device(device.id, name=wanted)
            if device.area_id is None and areas.async_get_area(room_id) is not None:
                registry.async_update_device(device.id, area_id=room_id)
        elif not er.async_entries_for_device(entities, device.id, include_disabled_entities=True):
            registry.async_remove_device(device.id)


@callback
def setup_dynamic_entities(
    hass: HomeAssistant,
    manager: RoomFlowLightManager,
    async_add_entities: AddConfigEntryEntitiesCallback,
    wanted: Callable[[RoomFlowLightManager], dict[Hashable, Any]],
    factory: Callable[[Hashable, Any], DynamicEntity],
    *,
    entry_id: str,
    domain: str,
    keep_unique_ids: frozenset[str] = frozenset(),
) -> Callable[[], None]:
    """Create, update and remove entities whenever the configuration changes.

    On the first run, entities of this platform that remain in the registry from an earlier
    configuration (a room or daytime deleted while Home Assistant was not running) are removed,
    except those listed in `keep_unique_ids`.

    Returns the sync callback; register it with `manager.add_listener` to follow later changes.
    """
    known: dict[Hashable, DynamicEntity] = {}
    purged = False

    @callback
    def sync() -> None:
        nonlocal purged
        specs = wanted(manager)
        registry = er.async_get(hass)
        for key in [k for k in known if k not in specs]:
            entity = known.pop(key)
            if entity.entity_id:
                registry.async_remove(entity.entity_id)

        new: list[DynamicEntity] = []
        for key, spec in specs.items():
            entity = known.get(key)
            if entity is None:
                entity = factory(key, spec)
                known[key] = entity
                new.append(entity)
            else:
                entity.update_spec(spec)

        if not purged:
            purged = True
            valid = {e.unique_id for e in known.values()} | set(keep_unique_ids)
            for item in list(er.async_entries_for_config_entry(registry, entry_id)):
                if item.domain == domain and item.platform == DOMAIN and item.unique_id not in valid:
                    registry.async_remove(item.entity_id)

        if new:
            async_add_entities(new)  # type: ignore[arg-type]
        sync_room_devices(hass, manager, entry_id)

    sync()
    return sync
