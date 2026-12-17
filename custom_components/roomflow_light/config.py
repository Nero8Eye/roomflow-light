"""Configuration model: sanitising the stored user config and resolving it against discovery data."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .const import (
    CONFIG_VERSION,
    DEFAULT_DAYTIMES,
    DEFAULT_EDGE_TIMEOUT,
    DEFAULT_PHASES,
    DEFAULT_SUN_STAGES,
    DEFAULT_TRANSITION,
    FALLBACK_DAYTIME,
    MAX_DAYTIMES_PER_ROOM,
    MAX_SUN_STAGES,
)

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_COLOR_MODES = ("none", "temp", "color")
_START_MODES = ("time", "sunrise", "sunset")


class ConfigError(ValueError):
    """Raised when a submitted configuration has an invalid shape."""


@dataclass(frozen=True)
class LightSetting:
    """Desired state of one light within a daytime scene."""

    entity_id: str
    change: bool = True
    on: bool = True
    brightness: int = 100
    color_mode: str = "none"  # none keeps the current colour, temp uses kelvin, color uses a hex colour
    kelvin: int = 2700
    color: str = "#ffffff"
    effect: str = ""
    keep_brightness: bool = False  # only switch the light on; the light restores its own brightness
    onoff_on: bool | None = None  # state of lights that can only be switched on and off; None follows `on`


@dataclass(frozen=True)
class Daytime:
    """One section of a room's daily cycle with its scene."""

    id: str
    name: str
    start_minutes: int
    wait: float
    warmup_dim: int
    settings: tuple[LightSetting, ...] = ()
    mode: str = "time"  # time uses start_minutes; sunrise/sunset use the sun event shifted by offset
    offset: int = 0  # minutes relative to the sun event
    transition: float | None = None  # overrides the global transition when set


@dataclass(frozen=True)
class HoldEntity:
    """Entity that keeps a room switched on while it is in the given condition (media player, door, bed ...)."""

    entity_id: str
    when: str = "on"  # "on": on/playing/open-like states hold; "off": off/closed states hold


@dataclass(frozen=True)
class Button:
    """Wall switch or button of a room."""

    entity_id: str
    short_event: str = ""  # event type of a short press (event entities only)
    long_event: str = ""  # event type of a long press (event entities only)
    long_action: str = "all_off"  # "all_off" switches every managed room off, "room_off" only this room


@dataclass
class Room:
    """A room with all entities resolved."""

    id: str
    name: str
    enabled: bool
    lights: tuple[str, ...]
    motion: tuple[str, ...]
    lux_entity: str
    lux_cutoff: float
    sun_off: bool
    lux_off: float
    sun_off_delay: float
    force_scene_change: bool
    manual_takeover: bool
    daytimes: tuple[Daytime, ...] = ()
    paused: bool = False
    lockout: float = 120.0  # seconds without automatic switch-on after lights were switched off by hand
    hold: tuple[HoldEntity, ...] = ()
    max_on: float = 0.0  # seconds after which the lights are switched off regardless of presence; 0 disables
    stuck_after: float = 0.0  # seconds after which a motion sensor that stays on is ignored; 0 disables
    prewarn: float = 0.0  # seconds before the end of the hold time in which the lights are dimmed; 0 disables
    prewarn_pct: int = 20
    respect_manual: bool = True  # keep brightness changes made by hand until the room is left
    daylight: bool = False  # scale the scene brightness with the daylight measured in the room
    comp_lux_low: float = 50.0  # at or below this illuminance the scene is applied at full brightness
    comp_lux_high: float = 500.0  # at or above this illuminance the scene is scaled down to comp_min_pct
    comp_min_pct: int = 30
    blend: float = 0.0  # minutes before the next daytime in which the scene glides towards the next one
    buttons: tuple[Button, ...] = ()
    mode: str = "own"  # "own" uses the room's daytimes, "sun" the sun simulation, "global" the global phases
    light_sources: dict[str, str] = field(default_factory=dict)  # lights that follow another source than the room
    source_daytimes: dict[str, tuple[Daytime, ...]] = field(default_factory=dict)  # daytimes of those sources


@dataclass
class Edge:
    """Directed relation: motion in `source` warms up `target`, or keeps it on when `follow` is set."""

    source: str
    target: str
    enabled: bool
    timeout: float
    full_brightness: bool = False
    warmup_dim: int | None = None  # overrides the warm-up brightness of the target's daytime
    sensors: tuple[str, ...] = ()  # restricts the relation to these motion sensors; empty means all
    follow: bool = False  # target is switched on and kept on as long as the source sees motion
    use_daytimes: bool = False  # restrict the relation to the daytimes listed in `daytimes`
    daytimes: tuple[str, ...] = ()  # ids of the target's daytimes in which the relation reacts


@dataclass
class Config:
    """Runtime configuration consumed by the engine."""

    enabled: bool
    blocker_entity: str
    transition: float
    rooms: dict[str, Room]
    edges: list[Edge]


def _num(value: Any, default: float, low: float, high: float) -> float:
    """Return value as a float clamped to [low, high], or default if not numeric."""
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(low, min(high, number))


def _int(value: Any, default: int, low: int, high: int) -> int:
    return int(round(_num(value, default, low, high)))


def _bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _str_list(value: Any) -> list[str]:
    """Return a de-duplicated list of non-empty strings, preserving order."""
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        text = _str(item)
        if text and text not in result:
            result.append(text)
    return result


def _time(value: Any, default: str) -> str:
    """Return a normalised HH:MM string."""
    match = _TIME_RE.match(_str(value))
    if not match:
        return default
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def _coordinate(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value else None


def _sanitize_light(raw: Any) -> dict[str, Any]:
    """Sanitise the settings of one light in a scene."""
    raw = raw if isinstance(raw, dict) else {}
    color = _str(raw.get("color"))
    color_mode = _str(raw.get("color_mode"))
    return {
        "change": _bool(raw.get("change"), True),
        "on": _bool(raw.get("on"), True),
        "brightness": _int(raw.get("brightness"), 100, 1, 100),
        "color_mode": color_mode if color_mode in _COLOR_MODES else "none",
        "kelvin": _int(raw.get("kelvin"), 2700, 1000, 10000),
        "color": color.lower() if _HEX_RE.match(color) else "#ffffff",
        "effect": _str(raw.get("effect")),
        "keep_brightness": _bool(raw.get("keep_brightness"), False),
        "onoff_on": raw.get("onoff_on") if isinstance(raw.get("onoff_on"), bool) else None,
    }


def _sanitize_daytime(raw: dict[str, Any], daytime_id: str) -> dict[str, Any]:
    raw_lights = raw.get("lights") if isinstance(raw.get("lights"), dict) else {}
    mode = _str(raw.get("mode"))
    raw_transition = raw.get("transition")
    has_transition = isinstance(raw_transition, (int, float)) and not isinstance(raw_transition, bool)
    return {
        "id": daytime_id,
        "name": _str(raw.get("name"))[:40] or daytime_id,
        "mode": mode if mode in _START_MODES else "time",
        "start": _time(raw.get("start"), "00:00"),
        "offset": _int(raw.get("offset"), 0, -360, 360),
        "wait": _num(raw.get("wait"), 300, 1, 86400),
        "warmup_dim": _int(raw.get("warmup_dim"), 30, 0, 100),
        "transition": _num(raw_transition, 0, 0, 300) if has_transition else None,
        "lights": {
            entity_id: _sanitize_light(light)
            for entity_id, light in raw_lights.items()
            if isinstance(entity_id, str) and entity_id
        },
    }


def _sanitize_daytimes(raw: Any) -> list[dict[str, Any]]:
    """Sanitise a room's daytime list.

    A missing list yields the default daytimes; an empty or invalid one yields a single
    all-day daytime, so that every room always has a scene to apply.
    """
    if raw is None:
        raw = [dict(d) for d in DEFAULT_DAYTIMES]
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    items = raw if isinstance(raw, list) else []
    for index, item in enumerate(items[:MAX_DAYTIMES_PER_ROOM]):
        if not isinstance(item, dict):
            continue
        daytime_id = _str(item.get("id")) or f"dt{index + 1}"
        while daytime_id in seen:
            daytime_id += "_"
        seen.add(daytime_id)
        result.append(_sanitize_daytime(item, daytime_id))
    if not result:
        result.append(_sanitize_daytime(dict(FALLBACK_DAYTIME), FALLBACK_DAYTIME["id"]))
    return result


_ROOM_MODES = ("own", "sun", "global")
_LIGHT_SOURCES = ("inherit",) + _ROOM_MODES
MAX_LIGHT_RULES = 60


def _sanitize_light_rules(raw: Any) -> dict[str, dict[str, Any]]:
    """Per light: which source of daytimes it follows and in which periods (by id) it stays off."""
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return result
    for entity_id, rule in list(raw.items())[:MAX_LIGHT_RULES]:
        if not isinstance(entity_id, str) or "." not in entity_id or not isinstance(rule, dict):
            continue
        source = _str(rule.get("source"))
        source = source if source in _LIGHT_SOURCES else "inherit"
        off = _str_list(rule.get("off"))[:MAX_SUN_STAGES]
        looks = _sanitize_looks(rule.get("looks"))
        if source == "inherit" and not off and not looks:
            continue
        result[entity_id] = {"source": source, "off": off, "looks": looks}
    return result


def _sanitize_looks(raw: Any) -> dict[str, dict[str, Any]]:
    """Brightness and colour a light uses in individual periods instead of those of its source."""
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return result
    for period_id, look in list(raw.items())[:MAX_SUN_STAGES]:
        if not isinstance(period_id, str) or not period_id or not isinstance(look, dict):
            continue
        light = _sanitize_light(look)
        result[period_id] = {
            key: light[key] for key in ("brightness", "color_mode", "kelvin", "color", "keep_brightness")
        }
    return result


def _sanitize_stage(raw: dict[str, Any], stage_id: str, allow_keep_colour: bool = False) -> dict[str, Any]:
    """Sanitise one shared stage or phase: timing like a daytime, one setting for all lights.

    `light.on` is the state of lights that cannot dim (sun stages) or of all lights (phases).
    """
    base = _sanitize_daytime(raw, stage_id)
    light = _sanitize_light(raw.get("light"))
    if light["color_mode"] == "none" and not allow_keep_colour:
        light["color_mode"] = "temp"
    light.update(change=True, onoff_on=None)
    if not allow_keep_colour:
        light.update(keep_brightness=False, effect="")
    base.pop("lights")
    base["light"] = light
    return base


def _sanitize_stages(
    raw: Any, defaults: tuple[dict[str, Any], ...], allow_keep_colour: bool = False
) -> list[dict[str, Any]]:
    """Sanitise a stage list; a missing list yields the defaults, an empty one a single all-day stage."""
    if raw is None:
        raw = [dict(stage) for stage in defaults]
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw[:MAX_SUN_STAGES] if isinstance(raw, list) else []):
        if not isinstance(item, dict):
            continue
        stage_id = _str(item.get("id")) or f"stage{index + 1}"
        while stage_id in seen:
            stage_id += "_"
        seen.add(stage_id)
        result.append(_sanitize_stage(item, stage_id, allow_keep_colour))
    if not result:
        fallback = {**FALLBACK_DAYTIME, "light": {"brightness": 100, "color_mode": "temp"}}
        result.append(_sanitize_stage(fallback, "day", allow_keep_colour))
    return result


_HOLD_WHEN = ("on", "off")
_LONG_ACTIONS = ("all_off", "room_off")
MAX_HOLD_ENTITIES = 10
MAX_BUTTONS = 8


def _sanitize_hold_entities(raw: Any) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw[:MAX_HOLD_ENTITIES] if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        entity_id = _str(item.get("entity_id"))
        if "." not in entity_id or entity_id in seen:
            continue
        seen.add(entity_id)
        when = _str(item.get("when"))
        result.append({"entity_id": entity_id, "when": when if when in _HOLD_WHEN else "on"})
    return result


def _sanitize_buttons(raw: Any) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw[:MAX_BUTTONS] if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        entity_id = _str(item.get("entity_id"))
        if "." not in entity_id or entity_id in seen:
            continue
        seen.add(entity_id)
        action = _str(item.get("long_action"))
        result.append(
            {
                "entity_id": entity_id,
                "short_event": _str(item.get("short_event")),
                "long_event": _str(item.get("long_event")),
                "long_action": action if action in _LONG_ACTIONS else "all_off",
            }
        )
    return result


def _sanitize_room(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    comp_low = _num(raw.get("comp_lux_low"), 50, 0, 100000)
    comp_high = _num(raw.get("comp_lux_high"), 500, 0, 100000)
    return {
        "enabled": _bool(raw.get("enabled"), False),
        "x": _coordinate(raw.get("x")),
        "y": _coordinate(raw.get("y")),
        "extra_lights": _str_list(raw.get("extra_lights")),
        "extra_motion": _str_list(raw.get("extra_motion")),
        "excluded": _str_list(raw.get("excluded")),
        "lux_sensor": _str(raw.get("lux_sensor")),
        "use_lux": _bool(raw.get("use_lux"), True),
        "lux_cutoff": _num(raw.get("lux_cutoff"), 50, 0, 100000),
        "sun_off": _bool(raw.get("sun_off"), False),
        "lux_off": _num(raw.get("lux_off"), 200, 0, 100000),
        "sun_off_delay": _num(raw.get("sun_off_delay"), 300, 0, 86400),
        "force_scene_change": _bool(raw.get("force_scene_change"), True),
        "manual_takeover": _bool(raw.get("manual_takeover"), True),
        "paused": _bool(raw.get("paused"), False),
        "lockout": _num(raw.get("lockout"), 120, 0, 3600),
        "hold_entities": _sanitize_hold_entities(raw.get("hold_entities")),
        "max_on": _num(raw.get("max_on"), 0, 0, 86400),
        "stuck_after": _num(raw.get("stuck_after"), 0, 0, 86400),
        "prewarn": _num(raw.get("prewarn"), 0, 0, 120),
        "prewarn_pct": _int(raw.get("prewarn_pct"), 20, 1, 100),
        "respect_manual": _bool(raw.get("respect_manual"), True),
        "daylight": _bool(raw.get("daylight"), False),
        "comp_lux_low": comp_low,
        "comp_lux_high": comp_high if comp_high > comp_low else comp_low + 1,
        "comp_min_pct": _int(raw.get("comp_min_pct"), 30, 1, 100),
        "blend": _num(raw.get("blend"), 0, 0, 720),
        "buttons": _sanitize_buttons(raw.get("buttons")),
        "mode": _str(raw.get("mode")) if _str(raw.get("mode")) in _ROOM_MODES else "own",
        "light_rules": _sanitize_light_rules(raw.get("light_rules")),
        "daytimes": _sanitize_daytimes(raw.get("daytimes")),
    }


def _sanitize_edge(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    source = _str(raw.get("from"))
    target = _str(raw.get("to"))
    if not source or not target or source == target:
        return None
    raw_dim = raw.get("warmup_dim")
    has_dim = (
        isinstance(raw_dim, (int, float))
        and not isinstance(raw_dim, bool)
        and raw_dim == raw_dim
    )
    return {
        "from": source,
        "to": target,
        "enabled": _bool(raw.get("enabled"), True),
        "timeout": _num(raw.get("timeout"), DEFAULT_EDGE_TIMEOUT, 1, 3600),
        "full_brightness": _bool(raw.get("full_brightness"), False),
        "follow": _bool(raw.get("follow"), False),
        "use_daytimes": _bool(raw.get("use_daytimes"), bool(_str_list(raw.get("daytimes")))),
        "daytimes": _str_list(raw.get("daytimes")),
        "warmup_dim": _int(raw_dim, 0, 0, 100) if has_dim else None,
        "sensors": _str_list(raw.get("sensors")),
    }


def normalize_user_config(raw: Any) -> dict[str, Any]:
    """Return a sanitised copy of a user config with all defaults filled in."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("Configuration must be an object")

    raw_settings = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}

    raw_rooms = raw.get("rooms") if isinstance(raw.get("rooms"), dict) else {}
    rooms = {
        room_id: _sanitize_room(room)
        for room_id, room in raw_rooms.items()
        if isinstance(room_id, str) and room_id
    }

    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw_edge in raw.get("edges") if isinstance(raw.get("edges"), list) else []:
        edge = _sanitize_edge(raw_edge)
        if edge is None:
            continue
        key = (edge["from"], edge["to"])
        if key in seen:
            continue
        seen.add(key)
        edges.append(edge)

    return {
        "version": CONFIG_VERSION,
        "settings": {
            "enabled": _bool(raw_settings.get("enabled"), True),
            "blocker_entity": _str(raw_settings.get("blocker_entity")),
            "transition": _num(raw_settings.get("transition"), DEFAULT_TRANSITION, 0, 300),
        },
        "sun": {
            "stages": _sanitize_stages(
                raw["sun"].get("stages") if isinstance(raw.get("sun"), dict) else None, DEFAULT_SUN_STAGES
            )
        },
        "phases": _sanitize_stages(raw.get("phases"), DEFAULT_PHASES, allow_keep_colour=True),
        "rooms": rooms,
        "edges": edges,
    }


def _merge(*groups: list[str], exclude: set[str]) -> tuple[str, ...]:
    """Concatenate entity lists, dropping duplicates and excluded entries."""
    result: list[str] = []
    for group in groups:
        for entity_id in group:
            if entity_id not in exclude and entity_id not in result:
                result.append(entity_id)
    return tuple(result)


def _resolve_daytime(daytime: dict[str, Any], lights: tuple[str, ...]) -> Daytime:
    """Build a Daytime with one LightSetting per room light; unset lights use the defaults."""
    hours, minutes = daytime["start"].split(":")
    stored = daytime["lights"]
    return Daytime(
        id=daytime["id"],
        name=daytime["name"],
        start_minutes=int(hours) * 60 + int(minutes),
        wait=daytime["wait"],
        warmup_dim=daytime["warmup_dim"],
        mode=daytime["mode"],
        offset=daytime["offset"],
        transition=daytime["transition"],
        settings=tuple(
            LightSetting(entity_id=entity_id, **(stored.get(entity_id) or _sanitize_light({})))
            for entity_id in lights
        ),
    )


def _stage_as_daytime(stage: dict[str, Any], lights: tuple[str, ...], sun: bool) -> dict[str, Any]:
    """Express a shared stage or phase as a daytime whose scene applies one setting to every light.

    In the sun simulation the stage's on/off flag only concerns lights that cannot dim; dimmable lights
    stay on and follow the curve. In a phase the flag is the state of every light.
    """
    daytime = {key: value for key, value in stage.items() if key != "light"}
    light = dict(stage["light"])
    if sun:
        light.update(on=True, onoff_on=stage["light"]["on"])
    daytime["lights"] = {entity_id: dict(light) for entity_id in lights}
    return daytime


def _effective_source(room: dict[str, Any], entity_id: str) -> str:
    rule = room["light_rules"].get(entity_id)
    return rule["source"] if rule and rule["source"] != "inherit" else room["mode"]


def _light_sources(room: dict[str, Any], lights: tuple[str, ...]) -> dict[str, str]:
    """Lights that follow another source than the room's mode."""
    return {e: _effective_source(room, e) for e in lights if _effective_source(room, e) != room["mode"]}


def _room_daytimes(
    mode: str, room: dict[str, Any], cfg: dict[str, Any], lights: tuple[str, ...]
) -> list[dict[str, Any]]:
    """Daytimes of one source (own, sun stages or global phases) with the per-light "off" periods applied."""
    if mode == "own":
        return room["daytimes"]
    sun = mode == "sun"
    stages = cfg["sun"]["stages"] if sun else cfg["phases"]
    result = [_stage_as_daytime(stage, lights, sun) for stage in stages]
    for entity_id in lights:
        rule = room["light_rules"].get(entity_id)
        if not rule or _effective_source(room, entity_id) != mode:
            continue
        for daytime in result:
            if daytime["id"] in rule["looks"]:
                daytime["lights"][entity_id].update(rule["looks"][daytime["id"]], effect="")
            if daytime["id"] in rule["off"]:
                daytime["lights"][entity_id].update(on=False, onoff_on=False)
    return result


def _resolved_daytimes(
    mode: str, room: dict[str, Any], cfg: dict[str, Any], lights: tuple[str, ...]
) -> tuple[Daytime, ...]:
    return tuple(_resolve_daytime(d, lights) for d in _room_daytimes(mode, room, cfg, lights))


def light_settings_from_user(raw_lights: Any) -> tuple[LightSetting, ...]:
    """Convert a mapping of entity id to raw light settings, e.g. from the editor's preview."""
    if not isinstance(raw_lights, dict):
        raise ConfigError("Lights must be an object")
    return tuple(
        LightSetting(entity_id=entity_id, **_sanitize_light(light))
        for entity_id, light in raw_lights.items()
        if isinstance(entity_id, str) and "." in entity_id
    )


def build_config(user: Any, discovery: dict[str, Any]) -> Config:
    """Resolve a user config against discovery data into the engine configuration."""
    cfg = normalize_user_config(user)
    areas: dict[str, Any] = discovery.get("areas", {})
    settings = cfg["settings"]

    rooms: dict[str, Room] = {}
    for room_id, room in cfg["rooms"].items():
        area = areas.get(room_id)
        if area is None:
            continue
        excluded = set(room["excluded"])
        lux_entity = ""
        if room["use_lux"]:
            lux_entity = room["lux_sensor"] or next(
                (e for e in area.get("lux", []) if e not in excluded), ""
            )
        lights = _merge(area.get("lights", []), room["extra_lights"], exclude=excluded)
        rooms[room_id] = Room(
            id=room_id,
            name=str(area.get("name", room_id)),
            enabled=room["enabled"],
            lights=lights,
            motion=_merge(area.get("motion", []), room["extra_motion"], exclude=excluded),
            lux_entity=lux_entity,
            lux_cutoff=room["lux_cutoff"],
            sun_off=room["sun_off"] and bool(lux_entity),
            lux_off=room["lux_off"],
            sun_off_delay=room["sun_off_delay"],
            force_scene_change=room["force_scene_change"],
            manual_takeover=room["manual_takeover"],
            paused=room["paused"],
            lockout=room["lockout"],
            hold=tuple(HoldEntity(h["entity_id"], h["when"]) for h in room["hold_entities"]),
            max_on=room["max_on"],
            stuck_after=room["stuck_after"],
            prewarn=room["prewarn"],
            prewarn_pct=room["prewarn_pct"],
            respect_manual=room["respect_manual"],
            daylight=room["daylight"] and bool(lux_entity),
            comp_lux_low=room["comp_lux_low"],
            comp_lux_high=room["comp_lux_high"],
            comp_min_pct=room["comp_min_pct"],
            blend=room["blend"],
            buttons=tuple(
                Button(b["entity_id"], b["short_event"], b["long_event"], b["long_action"])
                for b in room["buttons"]
            ),
            mode=room["mode"],
            daytimes=_resolved_daytimes(room["mode"], room, cfg, lights),
        )
        rooms[room_id].light_sources = _light_sources(room, lights)
        rooms[room_id].source_daytimes = {
            source: _resolved_daytimes(source, room, cfg, lights)
            for source in set(rooms[room_id].light_sources.values())
        }

    edges = [
        Edge(
            source=e["from"],
            target=e["to"],
            enabled=e["enabled"],
            timeout=e["timeout"],
            full_brightness=e["full_brightness"],
            follow=e["follow"],
            use_daytimes=e["use_daytimes"],
            daytimes=tuple(e["daytimes"]),
            warmup_dim=e["warmup_dim"],
            sensors=tuple(e["sensors"]),
        )
        for e in cfg["edges"]
        if e["from"] in rooms and e["to"] in rooms
    ]

    return Config(
        enabled=settings["enabled"],
        blocker_entity=settings["blocker_entity"],
        transition=settings["transition"],
        rooms=rooms,
        edges=edges,
    )
