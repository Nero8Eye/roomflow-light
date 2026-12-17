"""Constants shared by the RoomFlow Light integration (free of Home Assistant imports)."""

from __future__ import annotations

DOMAIN = "roomflow_light"
VERSION = "0.8.5"

STORAGE_KEY = "roomflow_light.config"
STORAGE_VERSION = 1
CONFIG_VERSION = 3

PANEL_URL_PATH = "roomflow-light"
STATIC_URL = "/roomflow_light_static"
PANEL_ELEMENT = "roomflow-light-panel"

# Daytimes a room starts with until the user changes them. `wait` is the hold time in seconds
# after the last motion; `warmup_dim` is the brightness in percent used for warm-up (0 disables it).
DEFAULT_DAYTIMES = (
    {"id": "morning", "name": "Morgen", "start": "06:00", "wait": 300, "warmup_dim": 30},
    {"id": "day", "name": "Tag", "start": "09:00", "wait": 300, "warmup_dim": 30},
    {"id": "evening", "name": "Abend", "start": "18:00", "wait": 300, "warmup_dim": 30},
    {"id": "night", "name": "Nacht", "start": "22:00", "wait": 60, "warmup_dim": 15},
)

# Used when a room is left without any daytime; it then applies all day.
FALLBACK_DAYTIME = {"id": "day", "name": "Tag", "start": "00:00", "wait": 300, "warmup_dim": 30}

MAX_DAYTIMES_PER_ROOM = 12

# Stages of the sun simulation that rooms in "sun" mode share. Brightness and colour glide from stage to
# stage, so a stage describes the state at its start. Times relative to sunrise and sunset move with the seasons.
_DAWN_LIGHT = {"brightness": 10, "color_mode": "color", "kelvin": 2000, "color": "#ff3d00"}


def _stage(stage_id, name, mode, offset, brightness, kelvin, wait=300, warmup_dim=30, light=None):
    return {
        "id": stage_id,
        "name": name,
        "mode": mode,
        "start": "00:00",
        "offset": offset,
        "wait": wait,
        "warmup_dim": warmup_dim,
        "transition": None,
        "light": light or {"brightness": brightness, "color_mode": "temp", "kelvin": kelvin, "color": "#ffffff"},
    }


DEFAULT_SUN_STAGES = (
    _stage("night_end", "Nacht Ende", "sunrise", -120, 5, 2000, wait=60, warmup_dim=15),
    _stage("dawn", "Morgenrot", "sunrise", -60, 10, 2000, light=_DAWN_LIGHT),
    _stage("morning", "Morgen", "sunrise", 60, 60, 2700),
    _stage("day", "Tag", "sunrise", 180, 100, 4500),
    _stage("evening", "Abend", "sunset", -120, 80, 3500),
    _stage("dusk", "Abendrot", "sunset", 0, 40, 2300),
    _stage("night", "Nacht", "sunset", 90, 5, 2000, wait=60, warmup_dim=15),
)

MAX_SUN_STAGES = 12

# Global daytime phases: the default for newly set up rooms. Each phase applies one setting to all lights
# of a room; unlike the sun simulation the values change in one step when a phase starts.
DEFAULT_PHASES = (
    _stage("morning", "Morgen", "time", 0, 60, 2700) | {"start": "06:00"},
    _stage("day", "Tag", "time", 0, 100, 4500) | {"start": "09:00"},
    _stage("evening", "Abend", "time", 0, 70, 2700) | {"start": "18:00"},
    _stage("night", "Nacht", "time", 0, 15, 2200, wait=60, warmup_dim=15) | {"start": "22:00"},
)

DEFAULT_TRANSITION = 1.0
DEFAULT_EDGE_TIMEOUT = 20

# Seconds after an own service call during which state changes count as our own.
OWN_CHANGE_WINDOW = 5.0

MOTION_DEVICE_CLASSES = ("motion", "occupancy", "presence")
