"""Glue between Home Assistant and the lighting engine."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)
from homeassistant.helpers import sun as sun_helper
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .config import Config, build_config, light_settings_from_user, normalize_user_config
from .const import OWN_CHANGE_WINDOW, STORAGE_KEY, STORAGE_VERSION
from .discovery import discover
from .engine import ACTION_DIM, ACTION_OFF, ACTION_SCENE, Action, Engine
from .scenes import scene_service_calls

_LOGGER = logging.getLogger(__name__)

# Debounce for registry changes, so that bulk edits cause a single rebuild.
_REBUILD_DEBOUNCE_SECONDS = 2.0

# A brightness deviating more than this (0..255) from the last own command counts as a manual adjustment.
_MANUAL_TOLERANCE = 13

# States of hold entities that count as "on" (media players, covers, locks, presence-like entities).
_ON_LIKE = {"on", "playing", "buffering", "open", "opening", "unlocked", "home", "occupied", "detected", "heat", "cool"}
_OFF_LIKE = {"off", "closed", "closing", "locked", "not_home", "clear", "idle", "paused", "standby"}

# Press length (seconds) from which a switch or binary sensor press counts as long.
_LONG_PRESS_SECONDS = 1.0


class RoomFlowLightManager:
    """Owns the engine, feeds it with state changes and executes its actions."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.user_config: dict[str, Any] = normalize_user_config({})
        self.discovery: dict[str, Any] = {"floors": [], "areas": {}}
        self._config: Config | None = None
        self._engine: Engine | None = None
        self._roles: dict[str, list[tuple[str, str]]] = {}
        self._unsub_states: CALLBACK_TYPE | None = None
        self._unsub_tick: CALLBACK_TYPE | None = None
        self._unsub_registry: list[CALLBACK_TYPE] = []
        self._rebuild_handle: asyncio.TimerHandle | None = None
        self._own_until: dict[str, float] = {}
        self._expected: dict[str, int | None] = {}  # brightness (0..255) of the last own command per light
        self._pressed_at: dict[str, float] = {}
        self._predim: dict[str, int] = {}  # brightness (0..255) of lights before a warning dim
        self._exec_lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []
        self._state_listeners: list[Callable[[], None]] = []
        self._last_states: dict[str, tuple[Any, ...]] = {}
        self._last_sun_minute: int | None = None
        self.sun_minutes: tuple[int, int] = (6 * 60, 18 * 60)

    # -------------------------------------------------------------- lifecycle

    async def async_start(self) -> None:
        """Load the stored configuration and start listening."""
        stored = await self._store.async_load()
        self.user_config = normalize_user_config(stored)
        self._rebuild()

        self._unsub_tick = async_track_time_interval(self.hass, self._async_tick, timedelta(seconds=1))
        for event_type in (
            ar.EVENT_AREA_REGISTRY_UPDATED,
            fr.EVENT_FLOOR_REGISTRY_UPDATED,
            er.EVENT_ENTITY_REGISTRY_UPDATED,
            dr.EVENT_DEVICE_REGISTRY_UPDATED,
        ):
            self._unsub_registry.append(
                self.hass.bus.async_listen(event_type, self._on_registry_update)
            )

    async def async_stop(self) -> None:
        """Stop listening and drop all timers."""
        if self._rebuild_handle is not None:
            self._rebuild_handle.cancel()
            self._rebuild_handle = None
        if self._unsub_tick:
            self._unsub_tick()
            self._unsub_tick = None
        if self._unsub_states:
            self._unsub_states()
            self._unsub_states = None
        for unsub in self._unsub_registry:
            unsub()
        self._unsub_registry.clear()

    @callback
    def add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Register a callback for configuration changes (used by the switch entity)."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    @callback
    def add_state_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Register a callback for changes of any room's state (used by the status sensors)."""
        self._state_listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._state_listeners:
                self._state_listeners.remove(listener)

        return remove

    @callback
    def _publish_states(self) -> None:
        """Notify state listeners when a room's state, daytime or motion flag changed."""
        if self._engine is None:
            return
        rooms = self._engine.snapshot(dt_util.now())["rooms"]
        states = {
            room_id: (room["state"], room["daytime"], room["motion"]) for room_id, room in rooms.items()
        }
        if states != self._last_states:
            self._last_states = states
            for listener in list(self._state_listeners):
                listener()

    @callback
    def _update_sun(self, now: datetime) -> None:
        """Pass today's sunrise and sunset to the engine; refreshed once per minute."""
        if self._engine is None:
            return
        minute = now.hour * 60 + now.minute
        if minute == self._last_sun_minute:
            return
        self._last_sun_minute = minute

        def minutes_of(event: str, default: int) -> int:
            moment = sun_helper.get_astral_event_date(self.hass, event, now.date())
            if moment is None:  # polar day or night
                return default
            local = dt_util.as_local(moment)
            return local.hour * 60 + local.minute

        self.sun_minutes = (minutes_of("sunrise", self.sun_minutes[0]), minutes_of("sunset", self.sun_minutes[1]))
        self._engine.set_sun(*self.sun_minutes)

    # ---------------------------------------------------------------- config

    @property
    def enabled(self) -> bool:
        return bool(self.user_config["settings"]["enabled"])

    async def async_set_enabled(self, enabled: bool) -> None:
        """Toggle the engine and persist the choice."""
        config = {**self.user_config, "settings": {**self.user_config["settings"], "enabled": enabled}}
        await self.async_save_user_config(config)

    async def async_set_room_paused(self, room_id: str, paused: bool) -> None:
        """Pause or resume the automation of one room and persist the choice."""
        rooms = {k: dict(v) for k, v in self.user_config["rooms"].items()}
        if room_id not in rooms:
            return
        rooms[room_id]["paused"] = paused
        await self.async_save_user_config({**self.user_config, "rooms": rooms})

    async def async_save_user_config(self, raw: Any) -> dict[str, Any]:
        """Validate, persist and apply a new user configuration."""
        self.user_config = normalize_user_config(raw)
        await self._store.async_save(self.user_config)
        self._rebuild()
        return self.user_config

    def refresh_discovery(self) -> dict[str, Any]:
        self.discovery = discover(self.hass)
        return self.discovery

    @callback
    def _on_registry_update(self, _event: Event) -> None:
        if self._rebuild_handle is not None:
            self._rebuild_handle.cancel()
        self._rebuild_handle = self.hass.loop.call_later(
            _REBUILD_DEBOUNCE_SECONDS, self._rebuild_from_timer
        )

    def _rebuild_from_timer(self) -> None:
        self._rebuild_handle = None
        self._rebuild()

    def _rebuild(self) -> None:
        """Resolve the configuration against current discovery data and re-subscribe."""
        self.refresh_discovery()
        self._config = build_config(self.user_config, self.discovery)
        if self._engine is None:
            self._engine = Engine(self._config)
        else:
            self._engine.update_config(self._config)

        roles: dict[str, list[tuple[str, str]]] = {}
        for room in self._config.rooms.values():
            for entity_id in room.lights:
                roles.setdefault(entity_id, []).append(("light", room.id))
            for entity_id in room.motion:
                roles.setdefault(entity_id, []).append(("motion", room.id))
            for hold in room.hold:
                roles.setdefault(hold.entity_id, []).append(("hold", room.id))
            for button in room.buttons:
                roles.setdefault(button.entity_id, []).append(("button", room.id))
            if room.lux_entity:
                roles.setdefault(room.lux_entity, []).append(("lux", room.id))
        if self._config.blocker_entity:
            roles.setdefault(self._config.blocker_entity, []).append(("blocker", ""))
        self._roles = roles

        if self._unsub_states:
            self._unsub_states()
        self._unsub_states = async_track_state_change_event(
            self.hass, list(roles), self._on_state_event
        )

        self._engine.set_enabled(self._config.enabled)
        self._update_sun(dt_util.now())
        self._sync_initial_states()
        for listener in list(self._listeners):
            listener()
        self._publish_states()

    def _sync_initial_states(self) -> None:
        """Feed the engine with current states without triggering any switching."""
        assert self._engine is not None
        now = dt_util.now()
        for entity_id, roles in self._roles.items():
            state = self.hass.states.get(entity_id)
            for role, room_id in roles:
                if role == "blocker":
                    self._engine.set_blocked(state is not None and state.state == STATE_ON, now)
                elif role == "light":
                    self._engine.light(room_id, entity_id, _is_on(state), True, now)
                elif role == "lux":
                    self._engine.lux(room_id, _to_float(state), now)
                elif role == "hold":
                    hold = self._hold_config(room_id, entity_id)
                    if hold is not None and state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                        self._engine.hold(room_id, entity_id, _hold_active(state, hold.when), now)
                # Motion sensors already active at start are not treated as events.

    # --------------------------------------------------------------- events

    @callback
    def _on_state_event(self, event: Event[EventStateChangedData]) -> None:
        if self._engine is None:
            return
        entity_id = event.data["entity_id"]
        new_state = event.data["new_state"]
        now = dt_util.now()
        actions: list[Action] = []
        own = self._own_until.get(entity_id, 0.0) > time.monotonic()
        for role, room_id in self._roles.get(entity_id, []):
            if role == "blocker":
                self._engine.set_blocked(new_state is not None and new_state.state == STATE_ON, now)
            elif role == "motion":
                if _unreachable(new_state):
                    actions += self._engine.sensor_unavailable(room_id, entity_id, now)
                else:
                    actions += self._engine.motion(room_id, entity_id, _is_on(new_state), now)
            elif role == "hold":
                hold = self._hold_config(room_id, entity_id)
                if hold is None:
                    continue
                if _unreachable(new_state):
                    actions += self._engine.sensor_unavailable(room_id, entity_id, now)
                else:
                    actions += self._engine.hold(room_id, entity_id, _hold_active(new_state, hold.when), now)
            elif role == "button":
                actions += self._on_button(room_id, entity_id, event.data["old_state"], new_state, now)
            elif role == "lux":
                actions += self._engine.lux(room_id, _to_float(new_state), now)
            elif role == "light":
                if new_state is None or new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                    continue  # an unreachable light is not a light that was switched off
                was_on = _is_on(event.data["old_state"])
                actions += self._engine.light(room_id, entity_id, _is_on(new_state), own, now)
                if not own and was_on and _is_on(new_state) and self._is_manual_adjust(entity_id, new_state):
                    actions += self._engine.manual_adjust(room_id, entity_id, now)
        self._dispatch(actions)
        self._publish_states()

    def _is_onoff_only(self, entity_id: str) -> bool:
        """Tell whether a light can only be switched on and off (no brightness, no colour)."""
        state = self.hass.states.get(entity_id)
        modes = state.attributes.get("supported_color_modes") if state else None
        return bool(modes) and set(modes) <= {"onoff"}

    def _hold_config(self, room_id: str, entity_id: str) -> Any:
        room = self.rooms.get(room_id)
        return next((h for h in room.hold if h.entity_id == entity_id), None) if room else None

    def _is_manual_adjust(self, entity_id: str, state: Any) -> bool:
        """Tell whether a light that stayed on has a brightness other than the one we commanded."""
        expected = self._expected.get(entity_id)
        brightness = state.attributes.get("brightness")
        if expected is None or not isinstance(brightness, (int, float)):
            return False
        return abs(brightness - expected) > _MANUAL_TOLERANCE

    def _on_button(self, room_id: str, entity_id: str, old: Any, new: Any, now: datetime) -> list[Action]:
        """Translate a state change of a button entity into a short or long press."""
        room = self.rooms.get(room_id)
        button = next((b for b in room.buttons if b.entity_id == entity_id), None) if room else None
        if button is None or self._engine is None or new is None or _unreachable(new):
            return []
        if old is None or _unreachable(old):
            return []  # startup or reconnect, not a press
        press = self._press_kind(entity_id, button, old, new)
        if press is None:
            return []
        return self._engine.button(room_id, press, button.long_action, now)

    def _press_kind(self, entity_id: str, button: Any, old: Any, new: Any) -> str | None:
        domain = entity_id.split(".", 1)[0]
        if domain == "event":
            if old.state == new.state:
                return None  # attribute-only update without a new event
            event_type = new.attributes.get("event_type")
            if button.long_event and event_type == button.long_event:
                return "long"
            if button.short_event and event_type == button.short_event:
                return "short"
            return None
        if domain in ("button", "input_button"):
            return "short" if old.state != new.state else None
        # Switches and binary sensors: the length of the "on" phase decides.
        if new.state == STATE_ON and old.state != STATE_ON:
            self._pressed_at[entity_id] = time.monotonic()
            return None
        if new.state != STATE_ON and old.state == STATE_ON:
            started = self._pressed_at.pop(entity_id, None)
            if started is None:
                return None
            return "long" if time.monotonic() - started >= _LONG_PRESS_SECONDS else "short"
        return None

    @callback
    def _async_tick(self, _now: datetime) -> None:
        if self._engine is None:
            return
        now = dt_util.now()
        self._update_sun(now)
        self._dispatch(self._engine.tick(now))
        self._publish_states()

    def _dispatch(self, actions: list[Action]) -> None:
        if not actions:
            return
        for action in actions:
            self._mark_own(action)
        self.hass.async_create_task(self._async_execute(actions))

    def _mark_own(self, action: Action) -> None:
        """Remember which entities change because of this action."""
        until = time.monotonic() + OWN_CHANGE_WINDOW + action.transition
        for entity_id in action.entities:
            self._own_until[entity_id] = until
        if action.kind == ACTION_OFF:
            return
        if action.kind == ACTION_DIM:
            for entity_id in action.entities:
                self._expected[entity_id] = round(action.brightness_pct * 2.55)
            return
        for setting in action.settings:
            if setting.on and not setting.keep_brightness:
                self._expected[setting.entity_id] = round(setting.brightness * action.brightness_pct / 100 * 2.55)
            else:
                self._expected[setting.entity_id] = None

    @property
    def rooms(self) -> dict[str, Any]:
        """Resolved rooms of the current configuration."""
        return self._config.rooms if self._config else {}

    def status(self) -> dict[str, Any]:
        if self._engine is None:
            return {"enabled": False, "blocked": False, "rooms": {}}
        return self._engine.snapshot(dt_util.now())

    # ------------------------------------------------------------ execution

    async def async_activate_scene(
        self, room_id: str, daytime_id: str, transition: float | None = None
    ) -> bool:
        """Apply the scene of a room daytime on request (scene entity, automation or test button).

        The room is handed over to manual control: pending warm-up or hold timers are cancelled.
        """
        room = self.rooms.get(room_id)
        if room is None or self._engine is None:
            return False
        daytime = next((d for d in room.daytimes if d.id == daytime_id), None)
        if daytime is None:
            return False
        action = Action(
            kind=ACTION_SCENE,
            room_id=room_id,
            entities=tuple(room.lights),
            settings=daytime.settings,
            brightness_pct=100,
            transition=self._config.transition if transition is None else transition,
        )
        self._engine.scene_activated(room_id, dt_util.now())
        self._dispatch([action])
        self._publish_states()
        return True

    async def async_preview_scene(
        self, room_id: str, lights: Any, transition: float | None = None
    ) -> None:
        """Apply unsaved scene settings from the editor so the user can judge them.

        Raises ConfigError for malformed settings.
        """
        settings = light_settings_from_user(lights)
        if not settings:
            return
        if self._engine is not None:
            self._engine.scene_activated(room_id, dt_util.now())
        default = self._config.transition if self._config else 1.0
        self._dispatch(
            [
                Action(
                    kind=ACTION_SCENE,
                    room_id=room_id,
                    entities=tuple(s.entity_id for s in settings),
                    settings=settings,
                    brightness_pct=100,
                    transition=default if transition is None else transition,
                )
            ]
        )
        self._publish_states()

    def preview_at(self, raw_config: Any, room_id: str, minute: int) -> dict[str, Any] | None:
        """Scene a room would apply at a minute of the day, computed for an unsaved configuration."""
        config = build_config(raw_config, self.discovery)
        engine = Engine(config)
        engine.set_sun(*self.sun_minutes)
        now = dt_util.now().replace(hour=minute // 60, minute=minute % 60, second=0, microsecond=0)
        result = engine.scene_at(room_id, now)
        if result is None:
            return None
        daytime, settings = result
        return {
            "daytime": daytime.name,
            "wait": daytime.wait,
            "warmup_dim": daytime.warmup_dim,
            "lights": [
                {
                    "entity_id": s.entity_id,
                    "change": s.change,
                    "on": s.on and s.onoff_on is not False,
                    "keep_brightness": s.keep_brightness,
                    "brightness": s.brightness,
                    "color_mode": s.color_mode,
                    "kelvin": s.kelvin,
                    "color": s.color,
                }
                for s in settings
            ],
        }

    def room_log(self, room_id: str) -> list[dict[str, Any]]:
        """Decision log of a room, newest entry first."""
        return self._engine.log(room_id) if self._engine else []

    async def _async_execute(self, actions: list[Action]) -> None:
        # The lock keeps actions in the order in which the engine produced them.
        async with self._exec_lock:
            for action in actions:
                try:
                    if action.kind == ACTION_OFF:
                        await self._async_turn_off(action)
                    elif action.kind == ACTION_SCENE:
                        await self._async_apply_scene(action)
                    elif action.kind == ACTION_DIM:
                        await self._async_dim(action)
                except Exception:  # noqa: BLE001 - one failing room must not stop the others
                    _LOGGER.exception("Failed to execute %s for room %s", action.kind, action.room_id)

    async def _async_turn_off(self, action: Action) -> None:
        await self.hass.services.async_call(
            "homeassistant", "turn_off", {"entity_id": list(action.entities)}, blocking=False
        )

    async def _async_dim(self, action: Action) -> None:
        """Dim the lights that are on and brighter than the target; never switch a light on."""
        target = round(action.brightness_pct * 2.55)
        entities = []
        for entity_id in action.entities:
            state = self.hass.states.get(entity_id)
            if not _is_on(state) or self._is_onoff_only(entity_id):
                continue
            brightness = state.attributes.get("brightness")
            if isinstance(brightness, (int, float)) and brightness <= target:
                continue
            if isinstance(brightness, (int, float)):
                self._predim[entity_id] = int(brightness)
            entities.append(entity_id)
        if not entities:
            return
        await self.hass.services.async_call(
            "light",
            "turn_on",
            {
                "entity_id": entities,
                "brightness_pct": action.brightness_pct,
                "transition": action.transition,
            },
            blocking=False,
        )

    async def _async_apply_scene(self, action: Action) -> None:
        for domain, service, data in scene_service_calls(
            action.settings,
            action.brightness_pct,
            action.transition,
            self._predim,
            {s.entity_id for s in action.settings if self._is_onoff_only(s.entity_id)},
        ):
            await self.hass.services.async_call(domain, service, data, blocking=False)
        for setting in action.settings:
            self._predim.pop(setting.entity_id, None)


def _unreachable(state: Any) -> bool:
    return state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)


def _hold_active(state: Any, when: str) -> bool:
    """Tell whether a hold entity is in the condition that keeps its room on."""
    value = state.state
    if when == "off":
        return value in _OFF_LIKE
    return value in _ON_LIKE


def _is_on(state: Any) -> bool:
    return state is not None and state.state == STATE_ON


def _to_float(state: Any) -> float | None:
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        return float(state.state)
    except ValueError:
        return None
