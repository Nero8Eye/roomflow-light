"""Room lighting engine: a pure state machine with no Home Assistant dependencies.

The engine consumes events (motion, hold entities, illuminance, light states, buttons, ticks)
and returns `Action` objects that the integration executes. Every room is in one of four states:

    idle    -> lights are not managed by the engine
    warmup  -> lights were switched on dimmed because a neighbouring room saw motion
    active  -> presence in the room, lights on at the scene of the current daytime
    hold    -> presence ended, lights stay on until the daytime's wait time has passed

Each room has its own daytimes, so every room decides on its own which scene, wait time
and warm-up brightness apply. Warm-up is only ever triggered by real motion, never by
another warm-up, so it cannot cascade through the room graph or ping-pong across a
bidirectional edge.

Presence is more than motion: hold entities (media player, bed sensor, closed door ...) and
rooms that follow another room keep a room active without switching it on. Sensors that
stay on for implausibly long and a maximum on-time protect against stuck devices.

Every decision that is not obvious from the outside (for example a switch-on that did
not happen) is written to a short per-room log, so the user can see why.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
import math
from datetime import datetime, timedelta
from typing import Any

from .config import Config, Daytime, Edge, LightSetting, Room

IDLE = "idle"
WARMUP = "warmup"
ACTIVE = "active"
HOLD = "hold"

ACTION_SCENE = "scene"
ACTION_OFF = "off"
ACTION_DIM = "dim"

LOG_SIZE = 40
DEFAULT_SUN = (6 * 60, 18 * 60)  # sunrise and sunset in minutes after midnight, until known

# Continuous adjustment (daylight compensation and gliding between daytimes).
RETARGET_INTERVAL = 60.0  # seconds between two checks per room
RETARGET_TRANSITION = 15.0  # minimum transition of an adjustment, so that steps are not noticeable
BRIGHTNESS_STEP = 3  # smallest brightness change in percentage points that is worth applying
KELVIN_STEP = 150
RGB_STEP = 12  # smallest change of a colour channel (0..255) that is worth applying

PREWARN_TRANSITION = 2.0


@dataclass(frozen=True)
class Action:
    """A command for the integration to execute."""

    kind: str
    room_id: str
    entities: tuple[str, ...]
    settings: tuple[LightSetting, ...] = ()
    brightness_pct: int = 100
    transition: float = 0.0


@dataclass
class _RoomState:
    """Mutable runtime state of one room."""

    cfg: Room
    state: str = IDLE
    deadline: datetime | None = None
    armed_for: float = 0.0
    active_sensors: set[str] = field(default_factory=set)
    hold_active: set[str] = field(default_factory=set)
    ignored: set[str] = field(default_factory=set)  # sensors and hold entities ignored until they change
    sensor_since: dict[str, datetime] = field(default_factory=dict)
    lights_on: set[str] = field(default_factory=set)
    lux: float | None = None
    prev_lux: float | None = None
    above_since: datetime | None = None
    daytime_id: str | None = None
    lockout_until: datetime | None = None
    on_since: datetime | None = None
    override: bool = False  # a light was adjusted by hand; scene updates are paused until the room is left
    prewarned: bool = False
    last_retarget: datetime | None = None
    applied: tuple[tuple[str, int, int, tuple[int, int, int]], ...] = ()
    log: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=LOG_SIZE))


def start_minutes(daytime: Daytime, sun: tuple[int, int]) -> int:
    """Return the minute of the day at which a daytime starts, resolving sun based starts."""
    if daytime.mode == "sunrise":
        return (sun[0] + daytime.offset) % 1440
    if daytime.mode == "sunset":
        return (sun[1] + daytime.offset) % 1440
    return daytime.start_minutes


def daytime_at(
    daytimes: tuple[Daytime, ...], now: datetime, sun: tuple[int, int] = DEFAULT_SUN
) -> Daytime:
    """Return the daytime that is active at `now`, wrapping around midnight."""
    minutes = now.hour * 60 + now.minute
    ordered = sorted(daytimes, key=lambda d: start_minutes(d, sun))
    current = ordered[-1]  # before the earliest start, the previous day's last section applies
    for daytime in ordered:
        if start_minutes(daytime, sun) <= minutes:
            current = daytime
    return current


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp_color(a: str, b: str, t: float) -> str:
    channels = []
    for i in (1, 3, 5):
        value = round(_lerp(int(a[i : i + 2], 16), int(b[i : i + 2], 16), t))
        channels.append(f"{max(0, min(255, value)):02x}")
    return "#" + "".join(channels)


def kelvin_to_rgb(kelvin: float) -> tuple[int, int, int]:
    """Approximate colour of a black body radiator (colour temperature) as RGB."""
    t = max(1000.0, min(10000.0, kelvin)) / 100
    red = 255.0 if t <= 66 else 329.698727446 * (t - 60) ** -0.1332047592
    green = 99.4708025861 * math.log(t) - 161.1195681661 if t <= 66 else 288.1221695283 * (t - 60) ** -0.0755148492
    if t >= 66:
        blue = 255.0
    elif t <= 19:
        blue = 0.0
    else:
        blue = 138.5177312231 * math.log(t - 10) - 305.0447927307
    return tuple(max(0, min(255, round(c))) for c in (red, green, blue))  # type: ignore[return-value]


def _hex_rgb(color: str) -> tuple[int, int, int]:
    return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))


def _setting_rgb(setting: LightSetting) -> tuple[int, int, int] | None:
    """Colour of a setting as RGB, or None when the setting leaves the colour alone."""
    if setting.color_mode == "temp":
        return kelvin_to_rgb(setting.kelvin)
    if setting.color_mode == "color":
        return _hex_rgb(setting.color)
    return None


def blend_settings(
    current: tuple[LightSetting, ...], following: tuple[LightSetting, ...], t: float
) -> tuple[LightSetting, ...]:
    """Move the scene `current` towards `following` by the fraction `t` (0..1).

    Only lights that are switched on in both scenes are blended. Colour temperature and colour glide
    into each other through RGB; a light that does not set a colour in one of the scenes, or that runs an
    effect, keeps the colour of the current scene. Lights that keep their own brightness stay untouched.
    """
    later = {s.entity_id: s for s in following}
    result = []
    for setting in current:
        other = later.get(setting.entity_id)
        if other is None or not (setting.change and other.change and setting.on and other.on):
            result.append(setting)
            continue
        changes: dict[str, Any] = {}
        if not (setting.keep_brightness or other.keep_brightness):
            changes["brightness"] = round(_lerp(setting.brightness, other.brightness, t))
        if setting.effect == other.effect and not setting.effect:
            if setting.color_mode == other.color_mode == "temp":
                changes["kelvin"] = round(_lerp(setting.kelvin, other.kelvin, t))
            elif setting.color_mode == other.color_mode == "color":
                changes["color"] = _lerp_color(setting.color, other.color, t)
            else:
                start, end = _setting_rgb(setting), _setting_rgb(other)
                if start is not None and end is not None:
                    mixed = tuple(round(_lerp(a, b, t)) for a, b in zip(start, end))
                    changes.update(color_mode="color", color="#{:02x}{:02x}{:02x}".format(*mixed))
        result.append(replace(setting, **changes))
    return tuple(result)


_Signature = tuple[tuple[str, int, int, tuple[int, int, int]], ...]


def signature(settings: tuple[LightSetting, ...], pct: int) -> _Signature:
    """Brightness and colour of every light a scene switches on, for change detection."""
    return tuple(
        (
            s.entity_id,
            0 if s.keep_brightness else max(1, min(100, round(s.brightness * pct / 100))),
            s.kelvin if s.color_mode == "temp" else 0,
            _hex_rgb(s.color) if s.color_mode == "color" else (0, 0, 0),
        )
        for s in settings
        if s.change and s.on
    )


def _differs(old: _Signature, new: _Signature) -> bool:
    if [e[0] for e in old] != [e[0] for e in new]:
        return True
    return any(
        abs(a[1] - b[1]) >= BRIGHTNESS_STEP
        or abs(a[2] - b[2]) >= KELVIN_STEP
        or max(abs(x - y) for x, y in zip(a[3], b[3])) >= RGB_STEP
        for a, b in zip(old, new)
    )


class Engine:
    """Event driven lighting engine for all rooms."""

    def __init__(self, config: Config) -> None:
        self._config = config
        self._rooms: dict[str, _RoomState] = {}
        self._outgoing: dict[str, list[Edge]] = {}
        self._incoming: dict[str, list[Edge]] = {}
        self._blocked = False
        self._enabled = config.enabled
        self._sun = DEFAULT_SUN
        self.update_config(config)

    # ------------------------------------------------------------------ setup

    def update_config(self, config: Config) -> None:
        """Apply a new configuration while keeping the state of rooms that still exist."""
        self._config = config
        self._enabled = config.enabled
        rooms: dict[str, _RoomState] = {}
        for room_id, room in config.rooms.items():
            previous = self._rooms.get(room_id)
            if previous is None:
                rooms[room_id] = _RoomState(cfg=room)
                continue
            previous.cfg = room
            known = set(room.motion) | {h.entity_id for h in room.hold}
            previous.active_sensors &= set(room.motion)
            previous.hold_active &= {h.entity_id for h in room.hold}
            previous.ignored &= known
            previous.sensor_since = {k: v for k, v in previous.sensor_since.items() if k in known}
            previous.lights_on &= set(room.lights)
            if not room.enabled or room.paused:
                previous.state = IDLE
                previous.deadline = None
            rooms[room_id] = previous
        self._rooms = rooms
        self._outgoing = {room_id: [] for room_id in rooms}
        self._incoming = {room_id: [] for room_id in rooms}
        for edge in config.edges:
            if edge.source in rooms and edge.target in rooms:
                self._outgoing[edge.source].append(edge)
                self._incoming[edge.target].append(edge)

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable the whole engine."""
        self._enabled = enabled

    def set_sun(self, sunrise: int, sunset: int) -> None:
        """Set today's sunrise and sunset as minutes after midnight (local time)."""
        self._sun = (sunrise, sunset)

    def set_blocked(self, blocked: bool, now: datetime) -> None:
        """Pause the engine while an external blocker is active; re-arm timers on release."""
        was_blocked = self._blocked
        self._blocked = blocked
        if was_blocked and not blocked:
            for room in self._rooms.values():
                if room.state in (WARMUP, HOLD):
                    room.deadline = now + timedelta(seconds=room.armed_for)

    # ----------------------------------------------------------------- helpers

    def _daytime(self, room: _RoomState, now: datetime) -> Daytime:
        return daytime_at(room.cfg.daytimes, now, self._sun)

    def _runnable(self, room: _RoomState) -> bool:
        return self._enabled and not self._blocked and room.cfg.enabled and not room.cfg.paused

    def _skip_reason(self, room: _RoomState) -> str:
        if not self._enabled:
            return "engine"
        if self._blocked:
            return "blocked"
        if room.cfg.paused:
            return "paused"
        return "room"

    @staticmethod
    def _lux_ok(room: _RoomState) -> bool:
        """Lights may be switched on when the room is dark or no reading is available."""
        if not room.cfg.lux_entity or room.lux is None:
            return True
        return room.lux < room.cfg.lux_cutoff

    @staticmethod
    def _locked(room: _RoomState, now: datetime) -> bool:
        return room.lockout_until is not None and now < room.lockout_until

    def _followed(self, room: _RoomState) -> bool:
        """True while a source room of an enabled follow relation sees motion."""
        for edge in self._incoming.get(room.cfg.id, []):
            if not edge.follow or not edge.enabled:
                continue
            source = self._rooms[edge.source]
            if not self._runnable(source):
                continue
            active = source.active_sensors & set(edge.sensors) if edge.sensors else source.active_sensors
            if active:
                return True
        return False

    def _holds(self, room: _RoomState) -> bool:
        """True while something other than the room's own motion keeps it occupied."""
        return bool(room.hold_active) or self._followed(room)

    @staticmethod
    def _note(room: _RoomState, now: datetime, code: str, **params: Any) -> None:
        room.log.append({"t": now.isoformat(timespec="seconds"), "code": code, "params": params})

    @staticmethod
    def _comp_pct(room: _RoomState) -> int:
        """Brightness percentage of the scene after daylight compensation."""
        cfg = room.cfg
        if not cfg.daylight or room.lux is None:
            return 100
        if room.lux <= cfg.comp_lux_low:
            return 100
        if room.lux >= cfg.comp_lux_high:
            return cfg.comp_min_pct
        fraction = (room.lux - cfg.comp_lux_low) / (cfg.comp_lux_high - cfg.comp_lux_low)
        return round(_lerp(100, cfg.comp_min_pct, fraction))

    def _blended(self, room: _RoomState, daytime: Daytime, now: datetime) -> tuple[LightSetting, ...]:
        """Scene of `daytime` with every light taken from the source it follows, gliding where configured."""
        settings = self._blend_in(room, room.cfg.daytimes, daytime, room.cfg.mode, now)
        sources = room.cfg.light_sources
        if not sources:
            return settings
        result = []
        for setting in settings:
            source = sources.get(setting.entity_id)
            others = room.cfg.source_daytimes.get(source) if source else None
            if not others:
                result.append(setting)
                continue
            other = daytime_at(others, now, self._sun)
            blended = self._blend_in(room, others, other, source, now)
            result.append(next((s for s in blended if s.entity_id == setting.entity_id), setting))
        return tuple(result)

    def _blend_in(
        self, room: _RoomState, daytimes: tuple[Daytime, ...], daytime: Daytime, mode: str, now: datetime
    ) -> tuple[LightSetting, ...]:
        """Scene of `daytime`, gliding towards the next daytime of `daytimes` during the blend window."""
        blend = room.cfg.blend
        if mode == "sun":
            blend = 1440.0  # the sun simulation glides over the whole span between two stages
        if blend <= 0 or len(daytimes) < 2:
            return daytime.settings
        ordered = sorted(daytimes, key=lambda d: start_minutes(d, self._sun))
        index = next(i for i, d in enumerate(ordered) if d.id == daytime.id)
        following = ordered[(index + 1) % len(ordered)]
        start = start_minutes(daytime, self._sun)
        end = start_minutes(following, self._sun)
        length = (end - start) % 1440 or 1440
        window = min(blend, length)
        minute = now.hour * 60 + now.minute + now.second / 60
        remaining = (end - minute) % 1440
        if remaining >= window:
            return daytime.settings
        return blend_settings(daytime.settings, following.settings, 1 - remaining / window)

    def _scene_action(
        self, room: _RoomState, daytime: Daytime, pct: int, now: datetime, transition: float | None = None
    ) -> Action:
        settings = self._blended(room, daytime, now)
        room.applied = signature(settings, pct)
        if transition is None:
            transition = daytime.transition if daytime.transition is not None else self._config.transition
        return Action(
            kind=ACTION_SCENE,
            room_id=room.cfg.id,
            entities=tuple(room.cfg.lights),
            settings=settings,
            brightness_pct=pct,
            transition=transition,
        )

    def _arm(self, room: _RoomState, state: str, seconds: float, now: datetime) -> None:
        room.state = state
        room.armed_for = seconds
        room.deadline = now + timedelta(seconds=seconds)

    def _activate(
        self, room: _RoomState, daytime: Daytime, now: datetime, code: str, **params: Any
    ) -> list[Action]:
        room.state = ACTIVE
        room.deadline = None
        room.prewarned = False
        self._note(room, now, code, daytime=daytime.name, **params)
        return [self._scene_action(room, daytime, self._comp_pct(room), now)]

    def _resume(self, room: _RoomState, now: datetime) -> list[Action]:
        """Bring the lights back to the scene after they were dimmed as a warning before switching off."""
        if not room.prewarned:
            return []
        room.prewarned = False
        self._note(room, now, "prewarn_cancelled")
        return [self._scene_action(room, self._daytime(room, now), self._comp_pct(room), now)]

    def _to_idle(self, room: _RoomState, now: datetime, code: str, **params: Any) -> list[Action]:
        room.state = IDLE
        room.deadline = None
        room.prewarned = False
        room.override = False
        room.applied = ()
        room.last_retarget = None
        room.on_since = None
        room.lights_on.clear()  # optimistic: avoids treating our own pending off as a manual light
        self._note(room, now, code, **params)
        if not room.cfg.lights:
            return []
        return [
            Action(
                kind=ACTION_OFF,
                room_id=room.cfg.id,
                entities=tuple(room.cfg.lights),
                transition=self._config.transition,
            )
        ]

    # ------------------------------------------------------------------ events

    def motion(self, room_id: str, sensor: str, on: bool, now: datetime) -> list[Action]:
        """Handle a motion/occupancy sensor change."""
        room = self._rooms.get(room_id)
        if room is None:
            return []
        if not on:
            room.active_sensors.discard(sensor)
            room.ignored.discard(sensor)
            room.sensor_since.pop(sensor, None)
            actions = [] if room.active_sensors else self._motion_cleared(room, now)
            return actions + self._release_followers(room, now)

        room.ignored.discard(sensor)
        room.sensor_since.setdefault(sensor, now)
        room.active_sensors.add(sensor)
        if not self._runnable(room):
            self._note(room, now, "skip_inactive", reason=self._skip_reason(room))
            return []

        daytime = self._daytime(room, now)
        actions: list[Action] = []
        if room.state == IDLE:
            actions += self._switch_on_for_motion(room, daytime, now)
        elif room.state == WARMUP:
            if room.override:
                room.state = ACTIVE  # the user already set the lights; do not replace that with the scene
                room.deadline = None
            else:
                actions += self._activate(room, daytime, now, "activated_from_warmup")
        else:  # ACTIVE or HOLD
            room.state = ACTIVE
            room.deadline = None
            actions += self._resume(room, now)
        actions += self._propagate(room, sensor, now)
        return actions

    def sensor_unavailable(self, room_id: str, entity_id: str, now: datetime) -> list[Action]:
        """A motion sensor or hold entity became unavailable: treat it as inactive and say so."""
        room = self._rooms.get(room_id)
        if room is None:
            return []
        was_known = entity_id in room.active_sensors or entity_id in room.hold_active or entity_id in room.ignored
        if was_known:
            self._note(room, now, "sensor_unavailable", sensor=entity_id)
        if entity_id in {h.entity_id for h in room.cfg.hold}:
            return self.hold(room_id, entity_id, False, now)
        return self.motion(room_id, entity_id, False, now)

    def hold(self, room_id: str, entity_id: str, active: bool, now: datetime) -> list[Action]:
        """Handle a hold entity (media player, bed sensor, door ...) entering or leaving its holding condition."""
        room = self._rooms.get(room_id)
        if room is None:
            return []
        if active:
            room.ignored.discard(entity_id)
            room.hold_active.add(entity_id)
            if room.state == HOLD and self._runnable(room):
                room.state = ACTIVE
                room.deadline = None
                self._note(room, now, "hold_entity_resumed", entity=entity_id)
                return self._resume(room, now)
            return []
        room.hold_active.discard(entity_id)
        room.ignored.discard(entity_id)
        if (
            self._runnable(room)
            and room.state == ACTIVE
            and not room.active_sensors
            and not self._holds(room)
        ):
            daytime = self._daytime(room, now)
            self._arm(room, HOLD, daytime.wait, now)
            self._note(room, now, "hold", seconds=int(daytime.wait), daytime=daytime.name)
        return []

    def _switch_on_for_motion(self, room: _RoomState, daytime: Daytime, now: datetime) -> list[Action]:
        if self._locked(room, now):
            remaining = int((room.lockout_until - now).total_seconds()) + 1
            self._note(room, now, "skip_locked", seconds=remaining)
            return []
        if room.lights_on:
            if room.cfg.manual_takeover:
                room.state = ACTIVE  # lights were switched on by hand; manage switching them off
                self._note(room, now, "takeover")
            else:
                self._note(room, now, "skip_lights_on")
            return []
        if not self._lux_ok(room):
            self._note(room, now, "skip_bright", lux=room.lux, cutoff=room.cfg.lux_cutoff)
            return []
        return self._activate(room, daytime, now, "activated")

    def _motion_cleared(self, room: _RoomState, now: datetime) -> list[Action]:
        if not self._runnable(room):
            return []
        takeover = room.state == IDLE and room.lights_on and room.cfg.manual_takeover
        if (room.state == ACTIVE or takeover) and not self._holds(room):
            daytime = self._daytime(room, now)
            self._arm(room, HOLD, daytime.wait, now)
            self._note(room, now, "hold", seconds=int(daytime.wait), daytime=daytime.name)
        return []

    def _propagate(self, source: _RoomState, sensor: str, now: datetime) -> list[Action]:
        """Put neighbouring rooms into warm-up mode along the outgoing edges."""
        actions: list[Action] = []
        for edge in self._outgoing.get(source.cfg.id, []):
            if not edge.enabled or (edge.sensors and sensor not in edge.sensors):
                continue
            target = self._rooms[edge.target]
            if not self._runnable(target):
                continue
            name = source.cfg.name
            current = self._daytime(target, now)
            if edge.use_daytimes and current.id not in edge.daytimes:
                self._note(target, now, "edge_skip_daytime", source=name, daytime=current.name)
                continue
            if edge.follow:
                actions += self._follow(target, name, now)
                continue
            if target.state == WARMUP:
                self._arm(target, WARMUP, edge.timeout, now)
                continue
            if target.state != IDLE:
                continue
            if target.lights_on:
                self._note(target, now, "warmup_skip_lights_on", source=name)
                continue
            if self._locked(target, now):
                self._note(target, now, "warmup_skip_locked", source=name)
                continue
            if not self._lux_ok(target):
                self._note(target, now, "warmup_skip_bright", source=name, lux=target.lux, cutoff=target.cfg.lux_cutoff)
                continue
            daytime = self._daytime(target, now)
            if edge.full_brightness:
                pct = 100
            elif edge.warmup_dim is not None:
                pct = edge.warmup_dim
            else:
                pct = daytime.warmup_dim
            if pct <= 0:
                self._note(target, now, "warmup_skip_zero", source=name, daytime=daytime.name)
                continue
            self._arm(target, WARMUP, edge.timeout, now)
            self._note(target, now, "warmup", source=name, pct=pct, daytime=daytime.name)
            actions.append(self._scene_action(target, daytime, pct, now))
        return actions

    def _follow(self, target: _RoomState, source_name: str, now: datetime) -> list[Action]:
        """Switch a target on like for its own motion; it stays on while the source sees motion."""
        daytime = self._daytime(target, now)
        if target.state == WARMUP:
            return self._activate(target, daytime, now, "activated_linked", source=source_name)
        if target.state != IDLE:
            target.state = ACTIVE  # cancels a running hold
            target.deadline = None
            return self._resume(target, now)
        if self._locked(target, now):
            self._note(target, now, "linked_skip_locked", source=source_name)
            return []
        if target.lights_on:
            if target.cfg.manual_takeover:
                target.state = ACTIVE
                self._note(target, now, "takeover")
            else:
                self._note(target, now, "linked_skip_lights_on", source=source_name)
            return []
        if not self._lux_ok(target):
            self._note(target, now, "linked_skip_bright", source=source_name, lux=target.lux, cutoff=target.cfg.lux_cutoff)
            return []
        return self._activate(target, daytime, now, "activated_linked", source=source_name)

    def _release_followers(self, source: _RoomState, now: datetime) -> list[Action]:
        """Start the hold time of targets that no longer have a reason to stay on."""
        for edge in self._outgoing.get(source.cfg.id, []):
            if not edge.follow or not edge.enabled:
                continue
            target = self._rooms[edge.target]
            if (
                self._runnable(target)
                and target.state == ACTIVE
                and not target.active_sensors
                and not self._holds(target)
            ):
                daytime = self._daytime(target, now)
                self._arm(target, HOLD, daytime.wait, now)
                self._note(target, now, "hold", seconds=int(daytime.wait), daytime=daytime.name)
        return []

    def lux(self, room_id: str, value: float | None, now: datetime) -> list[Action]:
        """Handle an illuminance reading (None when unavailable)."""
        room = self._rooms.get(room_id)
        if room is None:
            return []
        room.prev_lux = room.lux
        room.lux = value
        if value is None:
            room.above_since = None
            return []

        if room.cfg.sun_off and value > room.cfg.lux_off:
            if room.above_since is None:
                room.above_since = now
        else:
            room.above_since = None

        crossed_dark = (
            room.prev_lux is not None
            and room.prev_lux >= room.cfg.lux_cutoff
            and value < room.cfg.lux_cutoff
        )
        if (
            crossed_dark
            and self._runnable(room)
            and room.state == IDLE
            and room.active_sensors
            and not room.lights_on
            and not self._locked(room, now)
        ):
            return self._activate(room, self._daytime(room, now), now, "activated_dark")
        return []

    def light(
        self, room_id: str, entity_id: str, on: bool, own: bool, now: datetime
    ) -> list[Action]:
        """Handle a light state change; `own` marks changes caused by the engine itself."""
        room = self._rooms.get(room_id)
        if room is None:
            return []
        had_lights_on = bool(room.lights_on)
        if on:
            room.lights_on.add(entity_id)
        else:
            room.lights_on.discard(entity_id)
        if own:
            return []

        if not on and had_lights_on and not room.lights_on:
            # Everything was switched off by hand.
            if room.state != IDLE:
                room.state = IDLE
                room.deadline = None
            room.prewarned = False
            room.override = False
            room.applied = ()
            if room.cfg.lockout > 0:
                room.lockout_until = now + timedelta(seconds=room.cfg.lockout)
            self._note(room, now, "manual_off", seconds=int(room.cfg.lockout))
        elif on and room.state == WARMUP:
            # Someone switched a light on during warm-up: keep it on while the room is in use.
            self._note(room, now, "manual_on_warmup")
            if room.active_sensors:
                room.state = ACTIVE
                room.deadline = None
            else:
                self._arm(room, HOLD, self._daytime(room, now).wait, now)
        return []

    def manual_adjust(self, room_id: str, entity_id: str, now: datetime) -> list[Action]:
        """A light of an active room was dimmed by hand: keep its brightness until the room is left."""
        room = self._rooms.get(room_id)
        if room is None or not room.cfg.respect_manual or room.state == IDLE or room.override:
            return []
        room.override = True
        self._note(room, now, "manual_adjust", light=entity_id)
        return []

    def scene_activated(self, room_id: str, now: datetime | None = None) -> None:
        """Hand a room over to manual control after a scene was triggered from outside."""
        room = self._rooms.get(room_id)
        if room is None:
            return
        room.state = IDLE
        room.deadline = None
        room.lockout_until = None
        room.prewarned = False
        room.override = False
        room.applied = ()
        if now is not None:
            self._note(room, now, "scene_activated")

    # ---------------------------------------------------------------- buttons

    def button(self, room_id: str, press: str, long_action: str, now: datetime) -> list[Action]:
        """Handle a press of a wall switch: short toggles the room, long switches off (room or everything)."""
        room = self._rooms.get(room_id)
        if room is None:
            return []
        if not self._runnable(room):
            self._note(room, now, "skip_inactive", reason=self._skip_reason(room))
            return []
        if press == "long":
            if long_action == "room_off":
                return self._button_off(room, now, "button_off")
            return self._all_off(now)
        if room.state != IDLE or room.lights_on:
            return self._button_off(room, now, "button_off")
        return self._button_on(room, now)

    def _button_off(self, room: _RoomState, now: datetime, code: str) -> list[Action]:
        actions = self._to_idle(room, now, code)
        if room.cfg.lockout > 0:
            room.lockout_until = now + timedelta(seconds=room.cfg.lockout)  # presence must not undo the press
        return actions

    def _button_on(self, room: _RoomState, now: datetime) -> list[Action]:
        daytime = self._daytime(room, now)
        room.lockout_until = None
        actions = self._activate(room, daytime, now, "activated_button")
        if not room.active_sensors and not self._holds(room):
            self._arm(room, HOLD, daytime.wait, now)  # nobody is detected: do not stay on forever
        return actions

    def _all_off(self, now: datetime) -> list[Action]:
        actions: list[Action] = []
        for room in self._rooms.values():
            if self._runnable(room) and (room.state != IDLE or room.lights_on):
                actions += self._button_off(room, now, "button_all_off")
        return actions

    # ------------------------------------------------------------------- tick

    def tick(self, now: datetime) -> list[Action]:
        """Advance timers; call about once per second."""
        if not self._enabled or self._blocked:
            return []
        actions: list[Action] = []

        for room in self._rooms.values():
            if not room.cfg.enabled or room.cfg.paused:
                continue
            daytime = self._daytime(room, now)
            changed = room.daytime_id is not None and daytime.id != room.daytime_id
            room.daytime_id = daytime.id

            actions += self._release_stuck_sensors(room, now)

            if room.state in (ACTIVE, HOLD):
                if room.on_since is None:
                    room.on_since = now
                if room.cfg.max_on > 0 and (now - room.on_since).total_seconds() >= room.cfg.max_on:
                    room.ignored |= room.active_sensors | room.hold_active
                    room.active_sensors.clear()
                    room.hold_active.clear()
                    actions += self._to_idle(room, now, "off_max_on", minutes=int(room.cfg.max_on // 60))
                    continue
            else:
                room.on_since = None

            if room.state in (WARMUP, HOLD) and room.deadline and now >= room.deadline:
                code = "off_warmup" if room.state == WARMUP else "off_hold"
                actions += self._to_idle(room, now, code)
                continue
            if (
                room.state != IDLE
                and room.cfg.sun_off
                and room.above_since is not None
                and (now - room.above_since).total_seconds() >= room.cfg.sun_off_delay
            ):
                actions += self._to_idle(room, now, "off_sun", lux=room.lux)
                continue

            actions += self._prewarn(room, now)

            if (
                changed
                and room.state in (ACTIVE, HOLD)
                and room.cfg.force_scene_change
                and room.lights_on
            ):
                if room.override:
                    self._note(room, now, "daytime_changed_manual", daytime=daytime.name)
                else:
                    self._note(room, now, "daytime_changed", daytime=daytime.name)
                    actions.append(self._scene_action(room, daytime, self._comp_pct(room), now))
                    room.last_retarget = now
                continue
            actions += self._retarget(room, daytime, now)
        return actions

    def _release_stuck_sensors(self, room: _RoomState, now: datetime) -> list[Action]:
        """Ignore motion sensors that have been on for longer than the room allows."""
        limit = room.cfg.stuck_after
        if limit <= 0 or not room.active_sensors:
            return []
        stuck = [
            sensor
            for sensor in sorted(room.active_sensors)
            if (now - room.sensor_since.get(sensor, now)).total_seconds() >= limit
        ]
        if not stuck:
            return []
        for sensor in stuck:
            room.active_sensors.discard(sensor)
            room.ignored.add(sensor)
            self._note(room, now, "sensor_stuck", sensor=sensor, minutes=int(limit // 60))
        actions = [] if room.active_sensors else self._motion_cleared(room, now)
        return actions + self._release_followers(room, now)

    def _prewarn(self, room: _RoomState, now: datetime) -> list[Action]:
        """Dim the lights shortly before the hold time ends, so nobody is left in the dark."""
        cfg = room.cfg
        if (
            cfg.prewarn <= 0
            or room.state != HOLD
            or room.deadline is None
            or room.prewarned
            or room.override
            or not room.lights_on
        ):
            return []
        lead = min(cfg.prewarn, room.armed_for / 2)
        if (room.deadline - now).total_seconds() > lead:
            return []
        room.prewarned = True
        self._note(room, now, "prewarn", pct=cfg.prewarn_pct)
        return [
            Action(
                kind=ACTION_DIM,
                room_id=cfg.id,
                entities=tuple(cfg.lights),
                brightness_pct=cfg.prewarn_pct,
                transition=min(PREWARN_TRANSITION, lead),
            )
        ]

    def _retarget(self, room: _RoomState, daytime: Daytime, now: datetime) -> list[Action]:
        """Follow daylight and the gliding between daytimes while the room is in use."""
        cfg = room.cfg
        if (
            room.state not in (ACTIVE, HOLD)
            or room.prewarned
            or room.override
            or not room.lights_on
            or not (cfg.blend > 0 or cfg.daylight or cfg.mode == "sun" or cfg.light_sources)
        ):
            return []
        if room.last_retarget is not None and (now - room.last_retarget).total_seconds() < RETARGET_INTERVAL:
            return []
        room.last_retarget = now
        pct = self._comp_pct(room)
        settings = self._blended(room, daytime, now)
        wanted = signature(settings, pct)
        if not room.applied:
            # Lights were switched on by hand: leave them alone until the room is left.
            room.applied = wanted
            room.override = True
            return []
        if not _differs(room.applied, wanted):
            return []
        transition = max(
            daytime.transition if daytime.transition is not None else self._config.transition,
            RETARGET_TRANSITION,
        )
        return [self._scene_action(room, daytime, pct, now, transition)]

    def scene_at(self, room_id: str, now: datetime) -> tuple[Daytime, tuple[LightSetting, ...]] | None:
        """Daytime and light settings the room would use at `now` (before daylight compensation)."""
        room = self._rooms.get(room_id)
        if room is None:
            return None
        daytime = self._daytime(room, now)
        return daytime, self._blended(room, daytime, now)

    # ---------------------------------------------------------------- snapshot

    def log(self, room_id: str) -> list[dict[str, Any]]:
        """Return the decision log of a room, newest entry first."""
        room = self._rooms.get(room_id)
        return list(reversed(room.log)) if room else []

    def snapshot(self, now: datetime) -> dict[str, Any]:
        """Return the current state for the UI."""
        return {
            "enabled": self._enabled,
            "blocked": self._blocked,
            "rooms": {
                room_id: {
                    "state": room.state,
                    "motion": bool(room.active_sensors),
                    "held": bool(room.hold_active),
                    "lights_on": len(room.lights_on),
                    "lux": room.lux,
                    "daytime": self._daytime(room, now).name,
                    "locked": self._locked(room, now),
                    "paused": room.cfg.paused,
                    "override": room.override,
                    "last": room.log[-1] if room.log else None,
                }
                for room_id, room in self._rooms.items()
            },
        }
