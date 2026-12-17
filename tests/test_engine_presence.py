"""Tests for hold entities, manual adjustments, sensor protection, warning dim, daylight and gliding scenes, buttons."""

from __future__ import annotations

from datetime import datetime

from test_engine import (
    DISCOVERY,
    EVENING,
    NIGHT,
    at,
    daytimes,
    kinds,
    make_engine,
    user_config,
)

from custom_components.roomflow_light.config import LightSetting, build_config, normalize_user_config
from custom_components.roomflow_light.engine import (
    ACTION_DIM,
    ACTION_OFF,
    ACTION_SCENE,
    ACTIVE,
    HOLD,
    IDLE,
    WARMUP,
    Engine,
    blend_settings,
)

GANG_PIR = "binary_sensor.gang_pir"
WOHN_PIR = "binary_sensor.wohn_pir"
TV = "media_player.tv"
NOON = datetime(2026, 10, 30, 12, 0, 0)


def engine_with(room="wohn", **options) -> Engine:
    """Engine without relations where one room carries the given options."""
    cfg = user_config()
    cfg["edges"] = []
    cfg["rooms"][room].update(options)
    return make_engine(cfg)


def state(engine, room, now):
    return engine.snapshot(now)["rooms"][room]["state"]


def switch_on(engine, room, sensor, now):
    """Motion switches the room on and the lights report on as a result of our own call."""
    actions = engine.motion(room, sensor, True, now)
    for light in DISCOVERY["areas"][room]["lights"]:
        engine.light(room, light, True, own=True, now=now)
    return actions


# ------------------------------------------------------------------ hold entities


def test_hold_entity_keeps_room_on_after_motion_ends():
    engine = engine_with(hold_entities=[{"entity_id": TV, "when": "on"}])
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.hold("wohn", TV, True, at(EVENING, 1))
    engine.motion("wohn", WOHN_PIR, False, at(EVENING, 10))
    assert state(engine, "wohn", at(EVENING, 10)) == ACTIVE
    assert engine.tick(at(EVENING, 7200)) == []
    engine.hold("wohn", TV, False, at(EVENING, 7200))
    assert state(engine, "wohn", at(EVENING, 7200)) == HOLD
    assert (ACTION_OFF, "wohn") in kinds(engine.tick(at(EVENING, 7200 + 301)))


def test_hold_entity_resumes_a_running_hold_time():
    engine = engine_with(hold_entities=[{"entity_id": TV, "when": "on"}])
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.motion("wohn", WOHN_PIR, False, at(EVENING, 10))
    assert state(engine, "wohn", at(EVENING, 10)) == HOLD
    engine.hold("wohn", TV, True, at(EVENING, 20))
    assert state(engine, "wohn", at(EVENING, 20)) == ACTIVE


def test_hold_entity_never_switches_an_idle_room_on():
    engine = engine_with(hold_entities=[{"entity_id": TV, "when": "on"}])
    assert engine.hold("wohn", TV, True, EVENING) == []
    assert state(engine, "wohn", EVENING) == IDLE


def test_unavailable_hold_entity_stops_holding_and_is_logged():
    engine = engine_with(hold_entities=[{"entity_id": TV, "when": "on"}])
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.hold("wohn", TV, True, at(EVENING, 1))
    engine.motion("wohn", WOHN_PIR, False, at(EVENING, 5))
    engine.sensor_unavailable("wohn", TV, at(EVENING, 6))
    assert state(engine, "wohn", at(EVENING, 6)) == HOLD
    assert any(e["code"] == "sensor_unavailable" for e in engine.log("wohn"))


def test_hold_entities_are_sanitised():
    cfg = normalize_user_config(
        {"rooms": {"a": {"hold_entities": [
            {"entity_id": TV, "when": "off"},
            {"entity_id": TV},
            {"entity_id": "nodot"},
            {"entity_id": "binary_sensor.bed", "when": "weird"},
            "x",
        ]}}}
    )
    assert cfg["rooms"]["a"]["hold_entities"] == [
        {"entity_id": TV, "when": "off"},
        {"entity_id": "binary_sensor.bed", "when": "on"},
    ]


# -------------------------------------------------------------- manual adjustment


def daytime_change_engine(**options):
    cfg = user_config()
    cfg["edges"] = []
    cfg["rooms"]["wohn"].update(options)
    return make_engine(cfg)


def test_scene_is_updated_at_daytime_change_without_manual_adjustment():
    engine = daytime_change_engine()
    before = datetime(2026, 10, 30, 17, 59, 0)
    engine.tick(before)
    switch_on(engine, "wohn", WOHN_PIR, before)
    actions = engine.tick(datetime(2026, 10, 30, 18, 0, 5))
    assert (ACTION_SCENE, "wohn") in kinds(actions)


def test_manual_brightness_is_kept_when_the_daytime_changes():
    engine = daytime_change_engine()
    before = datetime(2026, 10, 30, 17, 59, 0)
    engine.tick(before)
    switch_on(engine, "wohn", WOHN_PIR, before)
    engine.manual_adjust("wohn", "light.wohn", at(before, 10))
    actions = engine.tick(datetime(2026, 10, 30, 18, 0, 5))
    assert kinds(actions) == []
    assert engine.log("wohn")[0]["code"] == "daytime_changed_manual"


def test_manual_adjustment_ends_when_the_room_is_left():
    engine = engine_with()
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.manual_adjust("wohn", "light.wohn", at(EVENING, 5))
    assert engine.snapshot(EVENING)["rooms"]["wohn"]["override"] is True
    engine.motion("wohn", WOHN_PIR, False, at(EVENING, 10))
    engine.tick(at(EVENING, 400))
    assert engine.snapshot(at(EVENING, 400))["rooms"]["wohn"]["override"] is False


def test_manual_adjustment_can_be_disabled_per_room():
    engine = engine_with(respect_manual=False)
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.manual_adjust("wohn", "light.wohn", at(EVENING, 5))
    assert engine.snapshot(EVENING)["rooms"]["wohn"]["override"] is False


def test_manual_brightness_during_warmup_survives_the_switch_to_active():
    cfg = user_config()
    engine = make_engine(cfg)
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)
    engine.light("gang", "light.gang_a", True, own=True, now=EVENING)
    assert state(engine, "gang", EVENING) == WARMUP
    engine.manual_adjust("gang", "light.gang_a", at(EVENING, 2))
    actions = engine.motion("gang", GANG_PIR, True, at(EVENING, 4))
    assert (ACTION_SCENE, "gang") not in kinds(actions)
    assert state(engine, "gang", at(EVENING, 4)) == ACTIVE


# --------------------------------------------------------------- sensor protection


def test_stuck_sensor_is_ignored_after_the_limit():
    engine = engine_with(stuck_after=3600)
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.tick(at(EVENING, 3599))
    assert state(engine, "wohn", at(EVENING, 3599)) == ACTIVE
    engine.tick(at(EVENING, 3601))
    assert state(engine, "wohn", at(EVENING, 3601)) == HOLD
    assert any(e["code"] == "sensor_stuck" for e in engine.log("wohn"))
    # The sensor reports "off" and later "on" again: it counts again.
    engine.motion("wohn", WOHN_PIR, False, at(EVENING, 3700))
    engine.motion("wohn", WOHN_PIR, True, at(EVENING, 3800))
    assert state(engine, "wohn", at(EVENING, 3800)) == ACTIVE


def test_stuck_protection_is_off_by_default():
    engine = engine_with()
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.tick(at(EVENING, 86400))
    assert state(engine, "wohn", at(EVENING, 86400)) == ACTIVE


def test_max_on_time_switches_the_room_off_despite_presence():
    engine = engine_with(max_on=1800)
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.tick(at(EVENING, 1))  # the on-time starts with the first tick in the active state
    assert engine.tick(at(EVENING, 1700)) == []
    actions = engine.tick(at(EVENING, 1802))
    assert (ACTION_OFF, "wohn") in kinds(actions)
    assert engine.log("wohn")[0]["code"] == "off_max_on"
    # The sensor never reported "off", so no new event can switch the room back on by itself.
    assert engine.tick(at(EVENING, 1900)) == []
    engine.motion("wohn", WOHN_PIR, False, at(EVENING, 2000))
    assert (ACTION_SCENE, "wohn") in kinds(engine.motion("wohn", WOHN_PIR, True, at(EVENING, 2100)))


def test_unavailable_motion_sensor_is_treated_as_clear_and_logged():
    engine = engine_with()
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.sensor_unavailable("wohn", WOHN_PIR, at(EVENING, 5))
    assert state(engine, "wohn", at(EVENING, 5)) == HOLD
    assert any(e["code"] == "sensor_unavailable" for e in engine.log("wohn"))


# ------------------------------------------------------------------ warning dim


def prewarn_engine(**options):
    options.setdefault("prewarn", 20)
    options.setdefault("prewarn_pct", 20)
    return engine_with(**options)


def test_lights_are_dimmed_shortly_before_they_go_off():
    engine = prewarn_engine()
    switch_on(engine, "wohn", WOHN_PIR, NIGHT)  # night: wait 60 s
    engine.motion("wohn", WOHN_PIR, False, at(NIGHT, 5))
    assert engine.tick(at(NIGHT, 30)) == []
    actions = engine.tick(at(NIGHT, 46))
    assert kinds(actions) == [(ACTION_DIM, "wohn")]
    assert actions[0].brightness_pct == 20
    assert engine.tick(at(NIGHT, 50)) == []  # dimmed only once
    assert (ACTION_OFF, "wohn") in kinds(engine.tick(at(NIGHT, 66)))


def test_motion_after_the_warning_restores_the_scene():
    engine = prewarn_engine()
    switch_on(engine, "wohn", WOHN_PIR, NIGHT)
    engine.motion("wohn", WOHN_PIR, False, at(NIGHT, 5))
    engine.tick(at(NIGHT, 46))
    actions = engine.motion("wohn", WOHN_PIR, True, at(NIGHT, 50))
    assert (ACTION_SCENE, "wohn") in kinds(actions)
    assert state(engine, "wohn", at(NIGHT, 50)) == ACTIVE
    assert engine.log("wohn")[0]["code"] == "prewarn_cancelled"


def test_no_warning_dim_after_a_manual_adjustment():
    engine = prewarn_engine()
    switch_on(engine, "wohn", WOHN_PIR, NIGHT)
    engine.manual_adjust("wohn", "light.wohn", at(NIGHT, 2))
    engine.motion("wohn", WOHN_PIR, False, at(NIGHT, 5))
    assert engine.tick(at(NIGHT, 46)) == []
    assert (ACTION_OFF, "wohn") in kinds(engine.tick(at(NIGHT, 66)))


def test_warning_is_shorter_than_half_of_a_short_hold_time():
    engine = prewarn_engine(prewarn=100)
    switch_on(engine, "wohn", WOHN_PIR, NIGHT)  # hold time 60 s: lead is limited to 30 s
    engine.motion("wohn", WOHN_PIR, False, at(NIGHT, 0))
    assert engine.tick(at(NIGHT, 20)) == []
    assert kinds(engine.tick(at(NIGHT, 31))) == [(ACTION_DIM, "wohn")]


# ----------------------------------------------------------------------- daylight


def daylight_engine(lux=None, **options):
    options.setdefault("daylight", True)
    options.setdefault("lux_cutoff", 1000)
    options.setdefault("comp_lux_low", 100)
    options.setdefault("comp_lux_high", 500)
    options.setdefault("comp_min_pct", 40)
    engine = engine_with("gang", **options)
    if lux is not None:
        engine.lux("gang", lux, EVENING)
    return engine


def test_daylight_scales_the_scene_brightness_continuously():
    for lux, expected in [(50, 100), (100, 100), (300, 70), (500, 40), (900, 40)]:
        engine = daylight_engine(lux)
        scene = engine.motion("gang", GANG_PIR, True, EVENING)[0]
        assert scene.brightness_pct == expected, lux


def test_daylight_compensation_is_off_unless_enabled():
    engine = daylight_engine(300, daylight=False)
    assert engine.motion("gang", GANG_PIR, True, EVENING)[0].brightness_pct == 100


def test_lights_follow_changing_daylight_while_the_room_is_in_use():
    engine = daylight_engine(100)
    switch_on(engine, "gang", GANG_PIR, EVENING)
    engine.tick(at(EVENING, 1))
    engine.lux("gang", 300, at(EVENING, 30))
    actions = engine.tick(at(EVENING, 70))
    assert kinds(actions) == [(ACTION_SCENE, "gang")]
    assert actions[0].brightness_pct == 70
    assert actions[0].transition >= 15
    engine.lux("gang", 305, at(EVENING, 100))
    assert engine.tick(at(EVENING, 140)) == []  # a change of 1 point is not worth applying


def test_daylight_adjustment_leaves_manually_adjusted_lights_alone():
    engine = daylight_engine(100)
    switch_on(engine, "gang", GANG_PIR, EVENING)
    engine.tick(at(EVENING, 1))
    engine.manual_adjust("gang", "light.gang_a", at(EVENING, 5))
    engine.lux("gang", 400, at(EVENING, 30))
    assert engine.tick(at(EVENING, 70)) == []


def test_lights_switched_on_by_hand_are_not_adjusted_by_daylight():
    engine = daylight_engine(100)
    engine.light("gang", "light.gang_a", True, own=False, now=EVENING)
    engine.motion("gang", GANG_PIR, True, at(EVENING, 1))  # takeover: no scene is applied
    engine.tick(at(EVENING, 2))
    engine.lux("gang", 450, at(EVENING, 30))
    assert engine.tick(at(EVENING, 100)) == []


# ------------------------------------------------------------------ gliding scenes


def glide_engine(blend=120):
    cfg = user_config()
    cfg["edges"] = []
    light = "light.wohn"
    cfg["rooms"]["wohn"]["blend"] = blend
    cfg["rooms"]["wohn"]["daytimes"] = [
        {"id": "day", "name": "Tag", "start": "08:00", "wait": 300, "warmup_dim": 30,
         "lights": {light: {"brightness": 100, "color_mode": "temp", "kelvin": 5000}}},
        {"id": "night", "name": "Nacht", "start": "20:00", "wait": 300, "warmup_dim": 30,
         "lights": {light: {"brightness": 20, "color_mode": "temp", "kelvin": 2000}}},
    ]
    return make_engine(cfg)


def scene_of(actions, room="wohn"):
    return next(a for a in actions if a.kind == ACTION_SCENE and a.room_id == room).settings[0]


def test_scene_is_unchanged_outside_the_gliding_window():
    engine = glide_engine()
    setting = scene_of(engine.motion("wohn", WOHN_PIR, True, datetime(2026, 10, 30, 17, 0, 0)))
    assert (setting.brightness, setting.kelvin) == (100, 5000)


def test_scene_glides_towards_the_next_daytime():
    engine = glide_engine()
    setting = scene_of(engine.motion("wohn", WOHN_PIR, True, datetime(2026, 10, 30, 19, 0, 0)))
    assert (setting.brightness, setting.kelvin) == (60, 3500)  # halfway through the 120 minute window


def test_gliding_ends_exactly_at_the_next_scene():
    engine = glide_engine()
    setting = scene_of(engine.motion("wohn", WOHN_PIR, True, datetime(2026, 10, 30, 19, 59, 59)))
    assert setting.brightness == 20 and setting.kelvin <= 2001


def test_gliding_is_applied_while_the_room_is_in_use():
    engine = glide_engine()
    start = datetime(2026, 10, 30, 18, 0, 0)
    switch_on(engine, "wohn", WOHN_PIR, start)
    engine.tick(at(start, 1))
    actions = engine.tick(datetime(2026, 10, 30, 19, 30, 0))
    setting = scene_of(actions)
    assert 20 < setting.brightness < 100


def test_gliding_is_off_by_default():
    engine = glide_engine(blend=0)
    setting = scene_of(engine.motion("wohn", WOHN_PIR, True, datetime(2026, 10, 30, 19, 0, 0)))
    assert (setting.brightness, setting.kelvin) == (100, 5000)


def test_blend_keeps_the_current_scene_for_lights_that_do_not_match():
    current = (
        LightSetting("light.a", brightness=100, color_mode="temp", kelvin=4000),
        LightSetting("light.b", brightness=80, on=False),
        LightSetting("light.c", brightness=50, color_mode="color", color="#000000"),
    )
    following = (
        LightSetting("light.a", brightness=0 + 20, color_mode="color", color="#ffffff"),
        LightSetting("light.b", brightness=20),
        LightSetting("light.c", brightness=30, color_mode="color", color="#ffffff"),
    )
    result = blend_settings(current, following, 0.5)
    assert (result[0].brightness, result[0].color_mode) == (60, "color")  # temperature and colour glide via RGB
    assert result[1] == current[1]
    assert (result[2].brightness, result[2].color) == (40, "#808080")


# ------------------------------------------------------------------------ buttons


def test_short_press_switches_an_idle_room_on_and_a_lit_room_off():
    engine = engine_with()
    actions = engine.button("wohn", "short", "all_off", EVENING)
    assert kinds(actions) == [(ACTION_SCENE, "wohn")]
    assert engine.log("wohn")[0]["code"] == "activated_button"
    # Nobody is detected, so the room does not stay on forever.
    assert state(engine, "wohn", EVENING) == HOLD
    engine.light("wohn", "light.wohn", True, own=True, now=EVENING)
    off = engine.button("wohn", "short", "all_off", at(EVENING, 5))
    assert kinds(off) == [(ACTION_OFF, "wohn")]
    # The room does not react to the presence that is still detected right after the press.
    assert engine.motion("wohn", WOHN_PIR, True, at(EVENING, 6)) == []


def test_press_on_a_room_with_presence_keeps_it_active():
    engine = engine_with()
    engine.motion("wohn", WOHN_PIR, True, EVENING)
    engine.light("wohn", "light.wohn", True, own=True, now=EVENING)
    engine.button("wohn", "short", "all_off", at(EVENING, 5))  # off
    engine.button("wohn", "short", "all_off", at(EVENING, 10))  # on again, sensor still active
    assert state(engine, "wohn", at(EVENING, 10)) == ACTIVE


def test_long_press_switches_every_managed_room_off():
    engine = make_engine()
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)
    engine.motion("wohn", WOHN_PIR, True, EVENING)
    actions = engine.button("wohn", "long", "all_off", at(EVENING, 5))
    assert {a.room_id for a in actions if a.kind == ACTION_OFF} >= {"schlaf", "wohn"}


def test_long_press_can_be_limited_to_the_room():
    engine = engine_with()
    engine.motion("wohn", WOHN_PIR, True, EVENING)
    cfg = user_config()
    cfg["edges"] = []
    engine = make_engine(cfg)
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)
    engine.motion("wohn", WOHN_PIR, True, EVENING)
    actions = engine.button("wohn", "long", "room_off", at(EVENING, 5))
    assert [a.room_id for a in actions if a.kind == ACTION_OFF] == ["wohn"]
    assert state(engine, "schlaf", at(EVENING, 5)) == ACTIVE


def test_button_does_nothing_in_a_paused_room():
    cfg = user_config()
    cfg["rooms"]["wohn"]["paused"] = True
    engine = make_engine(cfg)
    assert engine.button("wohn", "short", "all_off", EVENING) == []


# ----------------------------------------------------------------------- config


def test_new_room_options_are_sanitised_and_resolved():
    cfg = normalize_user_config(
        {"rooms": {"gang": {
            "max_on": -5, "stuck_after": "x", "prewarn": 9999, "prewarn_pct": 0,
            "comp_lux_low": 300, "comp_lux_high": 100, "comp_min_pct": 500, "blend": 99999,
            "daylight": True,
            "buttons": [
                {"entity_id": "event.knopf", "short_event": "single", "long_event": "hold", "long_action": "x"},
                {"entity_id": "event.knopf"},
                {"entity_id": "nodot"},
            ],
        }}}
    )
    room = cfg["rooms"]["gang"]
    assert (room["max_on"], room["stuck_after"], room["prewarn"], room["prewarn_pct"]) == (0, 0, 120, 1)
    assert room["comp_lux_high"] > room["comp_lux_low"] and room["comp_min_pct"] == 100 and room["blend"] == 720
    assert room["buttons"] == [
        {"entity_id": "event.knopf", "short_event": "single", "long_event": "hold", "long_action": "all_off"}
    ]
    resolved = build_config({"rooms": {"gang": {"enabled": True, "daylight": True}}}, DISCOVERY).rooms["gang"]
    assert resolved.daylight is True
    no_sensor = build_config({"rooms": {"wohn": {"enabled": True, "daylight": True}}}, DISCOVERY).rooms["wohn"]
    assert no_sensor.daylight is False  # without an illuminance sensor there is nothing to compensate


def test_snapshot_reports_hold_override_and_the_last_decision():
    engine = engine_with(hold_entities=[{"entity_id": TV, "when": "on"}])
    switch_on(engine, "wohn", WOHN_PIR, EVENING)
    engine.hold("wohn", TV, True, at(EVENING, 1))
    room = engine.snapshot(at(EVENING, 1))["rooms"]["wohn"]
    assert room["held"] is True and room["override"] is False
    assert room["last"]["code"] == "activated"


def test_room_without_lights_still_triggers_related_rooms():
    cfg = user_config()
    cfg["rooms"]["schlaf"]["excluded"] = list(DISCOVERY["areas"]["schlaf"]["lights"])
    engine = make_engine(cfg)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)
    assert not any(a.room_id == "schlaf" and a.entities for a in actions if a.kind != ACTION_SCENE)
    assert any(a.room_id == "gang" and a.kind == ACTION_SCENE for a in actions)


# ----------------------------------------------------------- sun simulation / keep brightness


def sun_engine(**room_options):
    cfg = user_config()
    cfg["edges"] = []
    cfg["sun"] = {"stages": [
        {"id": "a", "name": "Rot", "mode": "time", "start": "06:00", "wait": 120, "warmup_dim": 20,
         "light": {"brightness": 10, "color_mode": "color", "color": "#ff0000"}},
        {"id": "b", "name": "Tag", "mode": "time", "start": "12:00", "wait": 300, "warmup_dim": 30,
         "light": {"brightness": 100, "color_mode": "temp", "kelvin": 4000}},
        {"id": "c", "name": "Nacht", "mode": "time", "start": "20:00", "wait": 60, "warmup_dim": 15,
         "light": {"brightness": 20, "color_mode": "temp", "kelvin": 2000}},
    ]}
    cfg["rooms"]["wohn"].update(mode="sun", **room_options)
    return make_engine(cfg)


def test_sun_mode_glides_between_the_stages():
    engine = sun_engine()
    setting = scene_of(engine.motion("wohn", WOHN_PIR, True, datetime(2026, 10, 30, 9, 0, 0)))
    assert setting.brightness == 55
    assert setting.color_mode == "color" and setting.color not in ("#ff0000", "#000000")
    exact = scene_of(sun_engine().motion("wohn", WOHN_PIR, True, datetime(2026, 10, 30, 12, 0, 0)))
    assert exact.brightness == 100 and exact.color_mode == "temp" and exact.kelvin == 4000


def test_sun_mode_uses_wait_time_of_the_current_stage_and_wraps_over_midnight():
    engine = sun_engine()
    night = datetime(2026, 10, 30, 23, 0, 0)
    switch_on(engine, "wohn", WOHN_PIR, night)
    engine.motion("wohn", WOHN_PIR, False, at(night, 1))
    assert (ACTION_OFF, "wohn") not in kinds(engine.tick(at(night, 30)))
    assert (ACTION_OFF, "wohn") in kinds(engine.tick(at(night, 62)))
    setting = scene_of(sun_engine().motion("wohn", WOHN_PIR, True, datetime(2026, 10, 30, 3, 0, 0)))
    assert 10 < setting.brightness < 20  # between the night stage and the red stage of the next morning


def test_sun_mode_follows_the_curve_while_the_room_is_in_use():
    engine = sun_engine()
    start = datetime(2026, 10, 30, 9, 0, 0)
    switch_on(engine, "wohn", WOHN_PIR, start)
    engine.tick(at(start, 1))
    actions = engine.tick(at(start, 1800))
    setting = scene_of(actions)
    assert setting.brightness > 55


def test_own_daytimes_stay_stored_while_the_room_uses_the_sun_simulation():
    cfg = user_config()
    own = normalize_user_config(cfg)["rooms"]["wohn"]["daytimes"]
    cfg["rooms"]["wohn"]["mode"] = "sun"
    stored = normalize_user_config(cfg)["rooms"]["wohn"]
    assert stored["mode"] == "sun" and stored["daytimes"] == own
    resolved = build_config(cfg, DISCOVERY).rooms["wohn"]
    assert [d.id for d in resolved.daytimes] == [st["id"] for st in stored_stages(cfg)]


def stored_stages(cfg):
    return normalize_user_config(cfg)["sun"]["stages"]


def test_sun_stages_are_sanitised():
    assert len(stored_stages({})) == 7
    assert len(stored_stages({"sun": {"stages": []}})) == 1
    stage = stored_stages({"sun": {"stages": [{"id": "x", "light": {"color_mode": "none", "brightness": 500}}]}})[0]
    assert stage["light"]["color_mode"] == "temp" and stage["light"]["brightness"] == 100
    assert normalize_user_config({"rooms": {"a": {"mode": "weird"}}})["rooms"]["a"]["mode"] == "own"


def test_keep_brightness_is_not_scaled_blended_or_resent():
    from custom_components.roomflow_light.scenes import scene_service_calls

    keep = LightSetting("light.a", brightness=80, keep_brightness=True)
    other = LightSetting("light.a", brightness=20)
    assert blend_settings((keep,), (other,), 0.5)[0].brightness == 80
    (call,) = scene_service_calls((keep,), 50, 1.0)
    assert "brightness_pct" not in call[2] and "brightness" not in call[2]
    (restored,) = scene_service_calls((keep,), 50, 1.0, restore={"light.a": 200})
    assert restored[2]["brightness"] == 200
    assert signature_of(keep, 100) == signature_of(keep, 40)


def signature_of(setting, pct):
    from custom_components.roomflow_light.engine import signature

    return signature((setting,), pct)


# ------------------------------------------------------------ global phases and on/off lights


def test_global_phases_are_the_default_and_rooms_can_adopt_them():
    from custom_components.roomflow_light.const import DEFAULT_PHASES

    cfg = normalize_user_config({})
    assert [p["id"] for p in cfg["phases"]] == [p["id"] for p in DEFAULT_PHASES]
    assert all(p["light"]["color_mode"] in ("temp", "color", "none") for p in cfg["phases"])
    user = user_config()
    user["rooms"]["wohn"]["mode"] = "global"
    resolved = build_config(user, DISCOVERY).rooms["wohn"]
    assert [d.id for d in resolved.daytimes] == [p["id"] for p in cfg["phases"]]
    assert all(s.on for d in resolved.daytimes for s in d.settings)
    assert build_config(user_config(), DISCOVERY).rooms["wohn"].mode == "own"


def test_phases_keep_the_choice_not_to_change_colour_and_brightness():
    cfg = normalize_user_config({"phases": [
        {"id": "a", "light": {"color_mode": "none", "keep_brightness": True, "on": False}}]})
    light = cfg["phases"][0]["light"]
    assert (light["color_mode"], light["keep_brightness"], light["on"]) == ("none", True, False)
    sun = normalize_user_config({"sun": {"stages": [{"id": "a", "light": {"color_mode": "none", "keep_brightness": True}}]}})
    assert sun["sun"]["stages"][0]["light"]["color_mode"] == "temp"
    assert sun["sun"]["stages"][0]["light"]["keep_brightness"] is False


def test_sun_stage_state_only_concerns_lights_that_cannot_dim():
    from custom_components.roomflow_light.scenes import scene_service_calls

    user = user_config()
    user["rooms"]["wohn"]["mode"] = "sun"
    user["sun"] = {"stages": [{"id": "n", "light": {"brightness": 5, "on": False}}]}
    setting = build_config(user, DISCOVERY).rooms["wohn"].daytimes[0].settings[0]
    assert setting.on and setting.onoff_on is False
    dimmable = scene_service_calls((setting,), 100, 1.0)
    assert dimmable[0][1] == "turn_on" and dimmable[0][2]["brightness_pct"] == 5
    onoff = scene_service_calls((setting,), 100, 1.0, onoff_only={setting.entity_id})
    assert onoff == [("light", "turn_off", {"entity_id": [setting.entity_id], "transition": 1.0})]
    on_state = LightSetting("light.a", onoff_on=True, brightness=50)
    assert scene_service_calls((on_state,), 100, 0, onoff_only={"light.a"}) == [("light", "turn_on", {"entity_id": "light.a", "brightness_pct": 50})]


def test_phase_scene_switches_lights_off_when_the_phase_says_so():
    user = user_config()
    user["edges"] = []
    user["rooms"]["wohn"]["mode"] = "global"
    user["phases"] = [{"id": "off", "start": "00:00", "light": {"on": False}}]
    engine = make_engine(user)
    scene = next(a for a in engine.motion("wohn", WOHN_PIR, True, EVENING) if a.kind == ACTION_SCENE)
    assert scene.settings[0].on is False


# ------------------------------------------------------------------ per-light sources


def mixed_config():
    """Room `gang` with two lights: one follows the global phases, one the sun simulation."""
    cfg = user_config()
    cfg["edges"] = []
    cfg["phases"] = [
        {"id": "day", "name": "Tag", "start": "06:00", "light": {"brightness": 80, "color_mode": "temp", "kelvin": 4000}},
        {"id": "night", "name": "Nacht", "start": "22:00", "light": {"brightness": 20, "color_mode": "temp", "kelvin": 2200}},
    ]
    cfg["sun"] = {"stages": [{"id": "s", "name": "Sonne", "start": "00:00",
                              "light": {"brightness": 50, "color_mode": "temp", "kelvin": 3000}}]}
    cfg["rooms"]["gang"].update(mode="global", light_rules={"light.gang_b": {"source": "sun", "off": []}})
    return cfg


def test_each_light_follows_its_own_source():
    engine = make_engine(mixed_config())
    scene = next(a for a in engine.motion("gang", GANG_PIR, True, NIGHT) if a.kind == ACTION_SCENE)
    by_light = {s.entity_id: s for s in scene.settings}
    assert (by_light["light.gang_a"].brightness, by_light["light.gang_a"].kelvin) == (20, 2200)  # phase "Nacht"
    assert (by_light["light.gang_b"].brightness, by_light["light.gang_b"].kelvin) == (50, 3000)  # sun


def test_a_light_can_be_off_in_chosen_periods_of_its_source():
    cfg = mixed_config()
    cfg["rooms"]["gang"]["light_rules"] = {"light.gang_a": {"source": "inherit", "off": ["night"]}}
    engine = make_engine(cfg)
    night = next(a for a in engine.motion("gang", GANG_PIR, True, NIGHT) if a.kind == ACTION_SCENE)
    assert {s.entity_id: s.on for s in night.settings} == {"light.gang_a": False, "light.gang_b": True}
    day = next(a for a in make_engine(cfg).motion("gang", GANG_PIR, True, NOON) if a.kind == ACTION_SCENE)
    assert all(s.on for s in day.settings)


def test_light_rules_are_sanitised_and_do_not_change_other_lights():
    cfg = normalize_user_config({"rooms": {"a": {"light_rules": {
        "light.x": {"source": "bogus", "off": ["n", "n", 3]},
        "light.y": {"source": "inherit", "off": []},
        "nodot": {"source": "sun"},
    }}}})
    assert cfg["rooms"]["a"]["light_rules"] == {"light.x": {"source": "inherit", "off": ["n"], "looks": {}}}
    resolved = build_config(mixed_config(), DISCOVERY).rooms["gang"]
    assert resolved.light_sources == {"light.gang_b": "sun"} and set(resolved.source_daytimes) == {"sun"}


def test_lights_with_another_source_are_updated_when_their_period_changes():
    engine = make_engine(mixed_config())
    start = datetime(2026, 10, 30, 21, 59, 0)
    switch_on(engine, "gang", GANG_PIR, start)
    engine.tick(at(start, 1))
    actions = engine.tick(datetime(2026, 10, 30, 22, 1, 5))
    scene = next(a for a in actions if a.kind == ACTION_SCENE)
    assert {s.entity_id: s.brightness for s in scene.settings}["light.gang_a"] == 20


def test_a_light_can_override_brightness_and_colour_per_period_but_keeps_the_timing():
    cfg = mixed_config()
    cfg["rooms"]["gang"]["light_rules"] = {"light.gang_a": {"source": "inherit", "looks": {
        "night": {"brightness": 5, "color_mode": "color", "color": "#ff0000"}, "bogus": {"brightness": 1}}}}
    engine = make_engine(cfg)
    night = engine.scene_at("gang", NIGHT)
    by_light = {s.entity_id: s for s in night[1]}
    assert (by_light["light.gang_a"].brightness, by_light["light.gang_a"].color) == (5, "#ff0000")
    assert by_light["light.gang_b"].brightness == 20 and night[0].name == "Nacht"
    day = {s.entity_id: s for s in engine.scene_at("gang", NOON)[1]}
    assert day["light.gang_a"].brightness == 80  # periods without an override keep the global values


def test_scene_at_reports_none_for_unknown_rooms_and_old_configs_keep_working():
    engine = make_engine()
    assert engine.scene_at("nope", NOON) is None
    old = user_config()
    old["version"] = 2
    assert normalize_user_config(old)["version"] == 3
    assert build_config(old, DISCOVERY).rooms["wohn"].mode == "own"
