"""Discovery of floors, areas and their lights, motion sensors and illuminance sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

from .const import MOTION_DEVICE_CLASSES


def discover(hass: HomeAssistant) -> dict[str, Any]:
    """Return floors and areas with the entities that belong to each area.

    An entity belongs to an area when it is assigned to it directly or, without its own
    assignment, through its device.
    """
    area_reg = ar.async_get(hass)
    floor_reg = fr.async_get(hass)
    entity_reg = er.async_get(hass)
    device_reg = dr.async_get(hass)

    floors = [
        {"id": floor.floor_id, "name": floor.name, "level": floor.level}
        for floor in floor_reg.floors.values()
    ]
    floors.sort(key=lambda f: (f["level"] if f["level"] is not None else 0, f["name"]))

    areas: dict[str, dict[str, Any]] = {
        area.id: {
            "name": area.name,
            "floor_id": area.floor_id,
            "lights": [],
            "motion": [],
            "lux": [],
        }
        for area in area_reg.areas.values()
    }

    names: dict[str, str] = {}
    for entry in entity_reg.entities.values():
        if entry.disabled_by:
            continue
        area_id = entry.area_id
        if not area_id and entry.device_id:
            device = device_reg.async_get(entry.device_id)
            area_id = device.area_id if device else None
        area = areas.get(area_id) if area_id else None
        if area is None:
            continue

        names[entry.entity_id] = entry.name or entry.original_name or entry.entity_id
        device_class = entry.device_class or entry.original_device_class
        if entry.domain == "light":
            area["lights"].append(entry.entity_id)
        elif entry.domain == "binary_sensor" and device_class in MOTION_DEVICE_CLASSES:
            area["motion"].append(entry.entity_id)
        elif entry.domain == "sensor" and device_class == "illuminance":
            area["lux"].append(entry.entity_id)

    for area in areas.values():
        for key in ("lights", "motion", "lux"):
            area[key].sort()

    return {"floors": floors, "areas": areas, "names": names}
