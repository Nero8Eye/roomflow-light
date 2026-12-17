"""Translation of room scene settings into Home Assistant service calls (no HA imports)."""

from __future__ import annotations

from typing import Any

from .config import LightSetting

ServiceCall = tuple[str, str, dict[str, Any]]


def scale_brightness(brightness: int, pct: int) -> int:
    """Scale a 1..100 brightness by a percentage, never going below 1."""
    return max(1, min(100, round(brightness * pct / 100)))


def _hex_to_rgb(color: str) -> list[int]:
    return [int(color[i : i + 2], 16) for i in (1, 3, 5)]


def scene_service_calls(
    settings: tuple[LightSetting, ...],
    pct: int,
    transition: float,
    restore: dict[str, int] | None = None,
    onoff_only: frozenset[str] | set[str] = frozenset(),
) -> list[ServiceCall]:
    """Build the service calls that apply a scene with its brightness scaled to `pct` percent.

    Lights marked as unchanged are skipped. Lights that are switched off are grouped per domain.
    A light effect takes precedence over a colour or temperature, since effects set their own colours.
    Lights that keep their brightness are only switched on; `restore` maps such lights to a brightness
    (0..255) they should get back, e.g. after a warning dim. Lights in `onoff_only` (and entities that
    are not lights) take `onoff_on` as their state when the scene sets one.
    """
    calls: list[ServiceCall] = []
    off_by_domain: dict[str, list[str]] = {}

    for setting in settings:
        if not setting.change:
            continue
        domain = setting.entity_id.split(".", 1)[0]
        is_on = setting.on
        if setting.onoff_on is not None and (domain != "light" or setting.entity_id in onoff_only):
            is_on = setting.onoff_on
        if not is_on:
            off_by_domain.setdefault(domain, []).append(setting.entity_id)
            continue
        if domain != "light":
            calls.append((domain, "turn_on", {"entity_id": setting.entity_id}))
            continue

        data: dict[str, Any] = {"entity_id": setting.entity_id}
        if not setting.keep_brightness:
            data["brightness_pct"] = scale_brightness(setting.brightness, pct)
        elif restore and setting.entity_id in restore:
            data["brightness"] = restore[setting.entity_id]
        if setting.effect:
            data["effect"] = setting.effect
        elif setting.color_mode == "temp":
            data["color_temp_kelvin"] = setting.kelvin
        elif setting.color_mode == "color":
            data["rgb_color"] = _hex_to_rgb(setting.color)
        if transition:
            data["transition"] = transition
        calls.append(("light", "turn_on", data))

    for domain, entity_ids in off_by_domain.items():
        data = {"entity_id": entity_ids}
        if domain == "light" and transition:
            data["transition"] = transition
        calls.append((domain, "turn_off", data))
    return calls
