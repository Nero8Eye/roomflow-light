"""Tests for the configuration model and the room lighting engine."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from custom_components.roomflow_light.config import ConfigError, build_config, normalize_user_config
from custom_components.roomflow_light.engine import (
    ACTION_OFF,
    ACTION_SCENE,
    ACTIVE,
    HOLD,
    IDLE,
    WARMUP,
    Engine,
    daytime_at,
)

EVENING = datetime(2026, 10, 30, 19, 0, 0)
NIGHT = datetime(2026, 10, 30, 23, 0, 0)
MORNING = datetime(2026, 10, 30, 7, 0, 0)
EARLY = datetime(2026, 10, 30, 3, 0, 0)

DISCOVERY = {
    "areas": {
        "schlaf": {
            "name": "Schlafzimmer 1",
            "floor_id": "og",
            "lights": ["light.schlaf"],
            "motion": ["binary_sensor.schlaf_pir"],
            "lux": [],
        },
        "gang": {
            "name": "Gang",
            "floor_id": "og",
            "lights": ["light.gang_a", "light.gang_b"],
            "motion": ["binary_sensor.gang_pir"],
            "lux": ["sensor.gang_lux"],
        },
        "wohn": {
            "name": "Wohnzimmer",
            "floor_id": "eg",
            "lights": ["light.wohn"],
            "motion": ["binary_sensor.wohn_pir"],
            "lux": [],
        },
    }
}

# id, start, scene brightness, wait seconds, warm-up brightness
FOUR_DAYTIMES = (
    ("morning", "06:00", 70, 300, 30),
    ("day", "09:00", 90, 300, 30),
    ("evening", "18:00", 60, 300, 30),
    ("night", "22:00", 20, 60, 15),
)


def daytimes(rid: str, spec=FOUR_DAYTIMES) -> list[dict]:
    return [
        {
            "id": dt_id,
            "name": dt_id.capitalize(),
            "start": start,
            "wait": wait,
            "warmup_dim": warmup,
            "lights": {DISCOVERY["areas"][rid]["lights"][0]: {"brightness": brightness}},
        }
        for dt_id, start, brightness, wait, warmup in spec
    ]


def user_config(**overrides):
    cfg = {
        "settings": {"transition": 2},
        "rooms": {
            rid: {"enabled": True, "daytimes": daytimes(rid)} for rid in ("schlaf", "gang", "wohn")
        },
        "edges": [
            {"from": "schlaf", "to": "gang", "timeout": 20},
            {"from": "gang", "to": "wohn", "timeout": 20},
            {"from": "wohn", "to": "gang", "timeout": 20},
        ],
    }
    cfg.update(overrides)
    return cfg


def make_engine(cfg=None) -> Engine:
    return Engine(build_config(cfg or user_config(), DISCOVERY))


def solo_engine() -> Engine:
    """Engine without edges, for tests that must not involve warm-up."""
    cfg = user_config()
    cfg["edges"] = []
    return make_engine(cfg)


def at(base: datetime, seconds: float) -> datetime:
    return base + timedelta(seconds=seconds)


def kinds(actions):
    return [(a.kind, a.room_id) for a in actions]


# ------------------------------------------------------------------ config


def test_normalize_defaults_and_clamping():
    cfg = normalize_user_config(
        {
            "rooms": {"a": {"lux_cutoff": "abc", "daytimes": [{"id": "x", "start": "25:99", "wait": -5, "warmup_dim": 400}]}},
            "edges": [
                {"from": "a", "to": "a"},
                {"from": "a", "to": "b"},
                {"from": "a", "to": "b"},
                "junk",
            ],
        }
    )
    room = cfg["rooms"]["a"]
    assert room["lux_cutoff"] == 50
    assert room["daytimes"][0]["start"] == "00:00"
    assert room["daytimes"][0]["wait"] == 1
    assert room["daytimes"][0]["warmup_dim"] == 100
    assert len(cfg["edges"]) == 1


def test_normalize_rejects_non_object():
    with pytest.raises(ConfigError):
        normalize_user_config([])


def test_room_without_daytimes_key_gets_defaults():
    room = normalize_user_config({"rooms": {"a": {}}})["rooms"]["a"]
    assert [d["id"] for d in room["daytimes"]] == ["morning", "day", "evening", "night"]


def test_room_with_empty_daytime_list_gets_one_all_day_daytime():
    room = normalize_user_config({"rooms": {"a": {"daytimes": []}}})["rooms"]["a"]
    assert len(room["daytimes"]) == 1
    assert room["daytimes"][0]["start"] == "00:00"


def test_daytime_ids_are_made_unique():
    room = normalize_user_config(
        {"rooms": {"a": {"daytimes": [{"id": "x"}, {"id": "x"}, {"name": "No id"}]}}}
    )["rooms"]["a"]
    ids = [d["id"] for d in room["daytimes"]]
    assert len(set(ids)) == 3


def test_edge_warmup_dim_is_optional_number():
    edges = normalize_user_config(
        {
            "edges": [
                {"from": "a", "to": "b", "warmup_dim": 40},
                {"from": "b", "to": "a", "warmup_dim": {"night": 5}},
                {"from": "a", "to": "c", "warmup_dim": ""},
            ]
        }
    )["edges"]
    assert [e["warmup_dim"] for e in edges] == [40, None, None]


def test_build_config_resolves_entities():
    cfg = user_config()
    cfg["rooms"]["gang"]["extra_lights"] = ["light.extra", "light.gang_a"]
    cfg["rooms"]["gang"]["excluded"] = ["light.gang_b"]
    config = build_config(cfg, DISCOVERY)
    assert config.rooms["gang"].lights == ("light.gang_a", "light.extra")
    assert config.rooms["gang"].lux_entity == "sensor.gang_lux"
    assert config.rooms["schlaf"].lux_entity == ""
    settings = config.rooms["gang"].daytimes[0].settings
    assert [s.entity_id for s in settings] == ["light.gang_a", "light.extra"]


def test_build_config_drops_unknown_rooms_and_edges():
    cfg = user_config()
    cfg["rooms"]["ghost"] = {"enabled": True}
    cfg["edges"].append({"from": "ghost", "to": "gang"})
    config = build_config(cfg, DISCOVERY)
    assert "ghost" not in config.rooms
    assert all(e.source != "ghost" for e in config.edges)


def test_daytime_at_wraps_around_midnight():
    config = build_config(user_config(), DISCOVERY)
    daytimes_of_gang = config.rooms["gang"].daytimes
    assert daytime_at(daytimes_of_gang, EARLY).id == "night"
    assert daytime_at(daytimes_of_gang, MORNING).id == "morning"
    assert daytime_at(daytimes_of_gang, EVENING).id == "evening"
    assert daytime_at(daytimes_of_gang, NIGHT).id == "night"


# ------------------------------------------------------------ per-room daytimes


def no_edges(cfg):
    cfg["edges"] = []
    return cfg


def two_daytime_cfg():
    cfg = user_config()
    cfg["rooms"]["wohn"]["daytimes"] = daytimes(
        "wohn", (("tag", "06:00", 80, 600, 25), ("nacht", "20:00", 10, 30, 5))
    )
    return cfg


def test_rooms_use_their_own_daytimes():
    engine = make_engine(two_daytime_cfg())
    # At 19:00 the Wohnzimmer is still in "tag" while the Gang is already in "evening".
    gang = engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    assert gang[0].settings[0].brightness == 60
    wohn = engine.motion("wohn", "binary_sensor.wohn_pir", True, EVENING)[0]
    assert wohn.settings[0].brightness == 80
    assert engine.snapshot(EVENING)["rooms"]["wohn"]["daytime"] == "Tag"
    assert engine.snapshot(NIGHT)["rooms"]["wohn"]["daytime"] == "Nacht"
    assert engine.snapshot(NIGHT)["rooms"]["gang"]["daytime"] == "Night"


def test_wait_time_comes_from_the_rooms_current_daytime():
    engine = make_engine(no_edges(two_daytime_cfg()))
    engine.motion("wohn", "binary_sensor.wohn_pir", True, NIGHT)
    engine.motion("wohn", "binary_sensor.wohn_pir", False, NIGHT)
    assert engine.tick(at(NIGHT, 29)) == []
    assert (ACTION_OFF, "wohn") in kinds(engine.tick(at(NIGHT, 31)))

    engine = make_engine(no_edges(two_daytime_cfg()))
    engine.motion("wohn", "binary_sensor.wohn_pir", True, EVENING)
    engine.motion("wohn", "binary_sensor.wohn_pir", False, EVENING)
    assert engine.tick(at(EVENING, 400)) == []
    assert (ACTION_OFF, "wohn") in kinds(engine.tick(at(EVENING, 601)))


def test_warmup_uses_target_rooms_daytime_dim():
    engine = make_engine(two_daytime_cfg())
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT)
    wohn = [a for a in actions if a.room_id == "wohn"][0]
    assert wohn.brightness_pct == 5
    assert wohn.settings[0].brightness == 10


def test_single_daytime_room_applies_all_day():
    cfg = user_config()
    cfg["rooms"]["wohn"]["daytimes"] = daytimes("wohn", (("immer", "00:00", 50, 120, 20),))
    engine = make_engine(cfg)
    for moment in (EARLY, MORNING, EVENING, NIGHT):
        engine = make_engine(cfg)
        action = engine.motion("wohn", "binary_sensor.wohn_pir", True, moment)[0]
        assert action.settings[0].brightness == 50


# ------------------------------------------------------------------ switching


def test_motion_switches_on_scene_of_current_daytime():
    engine = make_engine()
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    first = actions[0]
    assert (first.kind, first.room_id) == (ACTION_SCENE, "gang")
    assert first.brightness_pct == 100
    assert first.transition == 2
    by_entity = {s.entity_id: s for s in first.settings}
    assert set(by_entity) == {"light.gang_a", "light.gang_b"}
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == ACTIVE


def test_scene_settings_follow_the_daytime():
    engine = make_engine()
    assert engine.motion("wohn", "binary_sensor.wohn_pir", True, EVENING)[0].settings[0].brightness == 60
    engine = make_engine()
    assert engine.motion("wohn", "binary_sensor.wohn_pir", True, NIGHT)[0].settings[0].brightness == 20


def test_no_switch_on_when_bright():
    engine = make_engine()
    engine.lux("gang", 500, EVENING)
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    assert all(a.room_id != "gang" for a in actions)
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == IDLE


def test_manually_lit_room_is_taken_over():
    engine = make_engine()
    engine.light("gang", "light.gang_a", True, own=False, now=EVENING)
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    assert all(a.room_id != "gang" for a in actions)
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == ACTIVE


def test_hold_then_off_after_wait_time():
    engine = solo_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.light("gang", "light.gang_a", True, own=True, now=EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 10))
    assert engine.snapshot(at(EVENING, 10))["rooms"]["gang"]["state"] == HOLD
    assert engine.tick(at(EVENING, 10 + 299)) == []
    actions = engine.tick(at(EVENING, 10 + 301))
    assert kinds(actions) == [(ACTION_OFF, "gang")]
    assert engine.snapshot(at(EVENING, 400))["rooms"]["gang"]["state"] == IDLE


def test_night_uses_its_shorter_wait_time():
    engine = solo_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT)
    engine.motion("gang", "binary_sensor.gang_pir", False, NIGHT)
    assert kinds(engine.tick(at(NIGHT, 61))) == [(ACTION_OFF, "gang")]


def test_new_motion_during_hold_cancels_timer():
    engine = solo_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 5))
    engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, 100))
    assert engine.tick(at(EVENING, 1000)) == []
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == ACTIVE


def test_second_sensor_keeps_room_active():
    cfg = user_config()
    cfg["edges"] = []
    cfg["rooms"]["gang"]["extra_motion"] = ["binary_sensor.gang_pir2"]
    engine = make_engine(cfg)
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir2", True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 5))
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == ACTIVE
    engine.motion("gang", "binary_sensor.gang_pir2", False, at(EVENING, 6))
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == HOLD


# ------------------------------------------------------------------ warm-up


def test_warmup_follows_edge_direction_only():
    engine = make_engine()
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert kinds(actions) == [(ACTION_SCENE, "schlaf"), (ACTION_SCENE, "gang")]
    assert actions[1].brightness_pct == 15

    # Gang -> Schlafzimmer has no edge: motion in the hallway must not warm up the bedroom.
    engine2 = make_engine()
    actions = engine2.motion("gang", "binary_sensor.gang_pir", True, NIGHT)
    assert "schlaf" not in [a.room_id for a in actions]


def test_warmup_does_not_cascade():
    engine = make_engine()
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    snap = engine.snapshot(NIGHT)["rooms"]
    assert snap["gang"]["state"] == WARMUP
    assert snap["wohn"]["state"] == IDLE


def test_bidirectional_edges_do_not_ping_pong():
    engine = make_engine()
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT)
    assert kinds(actions) == [(ACTION_SCENE, "gang"), (ACTION_SCENE, "wohn")]
    snap = engine.snapshot(NIGHT)["rooms"]
    assert snap["gang"]["state"] == ACTIVE
    assert snap["wohn"]["state"] == WARMUP
    actions = engine.motion("wohn", "binary_sensor.wohn_pir", True, at(NIGHT, 3))
    assert kinds(actions) == [(ACTION_SCENE, "wohn")]
    assert engine.snapshot(NIGHT)["rooms"]["wohn"]["state"] == ACTIVE
    assert actions[0].brightness_pct == 100


def test_warmup_times_out():
    engine = make_engine()
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert engine.tick(at(NIGHT, 19)) == []
    actions = engine.tick(at(NIGHT, 21))
    assert kinds(actions) == [(ACTION_OFF, "gang")]
    assert engine.snapshot(at(NIGHT, 21))["rooms"]["gang"]["state"] == IDLE


def test_repeated_motion_refreshes_warmup_deadline():
    engine = make_engine()
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    engine.motion("schlaf", "binary_sensor.schlaf_pir", False, at(NIGHT, 1))
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, at(NIGHT, 15))
    assert engine.tick(at(NIGHT, 25)) == []
    assert (ACTION_OFF, "gang") in kinds(engine.tick(at(NIGHT, 36)))


def test_warmup_skipped_when_bright_or_lights_on_or_disabled_edge():
    engine = make_engine()
    engine.lux("gang", 400, NIGHT)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert [a.room_id for a in actions] == ["schlaf"]

    engine = make_engine()
    engine.light("gang", "light.gang_a", True, own=False, now=NIGHT)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert [a.room_id for a in actions] == ["schlaf"]

    cfg = user_config()
    cfg["edges"][0]["enabled"] = False
    engine = make_engine(cfg)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert [a.room_id for a in actions] == ["schlaf"]


def test_daytime_warmup_dim_zero_disables_warmup():
    cfg = user_config()
    cfg["rooms"]["gang"]["daytimes"] = daytimes(
        "gang", tuple((i, s, b, w, 0) for i, s, b, w, _ in FOUR_DAYTIMES)
    )
    engine = make_engine(cfg)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert [a.room_id for a in actions] == ["schlaf"]


def test_edge_dim_override_beats_daytime_default():
    cfg = user_config()
    cfg["edges"][0]["warmup_dim"] = 5
    engine = make_engine(cfg)
    assert engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)[1].brightness_pct == 5
    engine = make_engine(cfg)
    assert engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)[1].brightness_pct == 5


def test_edge_without_override_uses_daytime_default():
    engine = make_engine()
    assert engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)[1].brightness_pct == 30


def test_disabled_room_is_not_warmed_up():
    cfg = user_config()
    cfg["rooms"]["gang"]["enabled"] = False
    engine = make_engine(cfg)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert [a.room_id for a in actions] == ["schlaf"]


def test_prepared_room_with_edges_is_inert_until_enabled():
    cfg = user_config()
    cfg["rooms"]["gang"]["enabled"] = False
    engine = make_engine(cfg)
    # A disabled room neither reacts to motion nor warms up its neighbours.
    assert engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT) == []
    engine.motion("gang", "binary_sensor.gang_pir", False, NIGHT)
    cfg["rooms"]["gang"]["enabled"] = True
    engine.update_config(build_config(cfg, DISCOVERY))
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, at(NIGHT, 600))
    assert {a.room_id for a in actions} == {"gang", "wohn"}


def test_manual_light_during_warmup_keeps_room_on():
    engine = make_engine()
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    engine.light("gang", "light.gang_a", True, own=True, now=NIGHT)
    engine.light("gang", "light.gang_b", True, own=False, now=at(NIGHT, 2))
    assert engine.snapshot(NIGHT)["rooms"]["gang"]["state"] == HOLD
    assert engine.tick(at(NIGHT, 25)) == []


def test_edge_full_brightness_ignores_dimming():
    cfg = user_config()
    cfg["edges"][0]["full_brightness"] = True
    engine = make_engine(cfg)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert actions[1].room_id == "gang"
    assert actions[1].brightness_pct == 100
    assert engine.snapshot(NIGHT)["rooms"]["gang"]["state"] == WARMUP


def test_edge_full_brightness_is_per_direction():
    cfg = user_config()
    cfg["edges"][1]["full_brightness"] = True  # gang -> wohn only
    engine = make_engine(cfg)
    assert engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT)[1].brightness_pct == 100
    engine = make_engine(cfg)
    assert engine.motion("wohn", "binary_sensor.wohn_pir", True, NIGHT)[1].brightness_pct == 15


def test_full_brightness_wins_over_zero_warmup_dim():
    cfg = user_config()
    cfg["edges"][0]["full_brightness"] = True
    cfg["edges"][0]["warmup_dim"] = 0
    engine = make_engine(cfg)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert [a.room_id for a in actions] == ["schlaf", "gang"]


def test_scene_activated_hands_room_over_to_manual_control():
    engine = make_engine()
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    engine.scene_activated("gang")
    assert engine.snapshot(NIGHT)["rooms"]["gang"]["state"] == IDLE
    assert engine.tick(at(NIGHT, 60)) == []


# ------------------------------------------------------------------ manual changes


def test_manual_off_returns_room_to_idle_without_actions():
    engine = solo_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.light("gang", "light.gang_a", True, own=True, now=EVENING)
    engine.light("gang", "light.gang_a", False, own=False, now=at(EVENING, 4))
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == IDLE
    assert engine.tick(at(EVENING, 60)) == []


def test_own_off_event_does_not_count_as_manual():
    engine = make_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.light("gang", "light.gang_a", True, own=True, now=EVENING)
    engine.light("gang", "light.gang_a", False, own=True, now=at(EVENING, 1))
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == ACTIVE


def test_takeover_of_manually_lit_room_turns_off_after_absence():
    engine = solo_engine()
    engine.light("gang", "light.gang_a", True, own=False, now=EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 1))
    assert kinds(engine.tick(at(EVENING, 400))) == [(ACTION_OFF, "gang")]


# ------------------------------------------------------------------ lux


def test_lux_crossing_below_cutoff_switches_on_with_presence():
    engine = solo_engine()
    engine.lux("gang", 400, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    actions = engine.lux("gang", 20, at(EVENING, 30))
    assert kinds(actions) == [(ACTION_SCENE, "gang")]


def test_lux_below_cutoff_without_crossing_does_not_switch_on():
    engine = solo_engine()
    engine.lux("gang", 20, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.light("gang", "light.gang_a", False, own=False, now=at(EVENING, 5))
    assert engine.lux("gang", 10, at(EVENING, 10)) == []


def sun_off_engine():
    cfg = user_config()
    cfg["edges"] = []
    cfg["rooms"]["gang"].update({"sun_off": True, "lux_off": 200, "sun_off_delay": 300})
    return make_engine(cfg)


def test_sun_off_after_delay_even_with_presence():
    engine = sun_off_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.light("gang", "light.gang_a", True, own=True, now=EVENING)
    engine.lux("gang", 350, at(EVENING, 10))
    assert engine.tick(at(EVENING, 200)) == []
    assert kinds(engine.tick(at(EVENING, 311))) == [(ACTION_OFF, "gang")]


def test_sun_off_timer_resets_when_lux_drops():
    engine = sun_off_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.lux("gang", 350, at(EVENING, 10))
    engine.lux("gang", 150, at(EVENING, 100))
    assert engine.tick(at(EVENING, 500)) == []


def test_sun_off_disabled_by_default():
    engine = solo_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.lux("gang", 5000, EVENING)
    assert engine.tick(at(EVENING, 5000)) == []


# ------------------------------------------------------------------ global


def test_blocker_pauses_everything_and_rearms_on_release():
    engine = solo_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", False, EVENING)
    engine.set_blocked(True, EVENING)
    assert engine.tick(at(EVENING, 1000)) == []
    assert engine.motion("schlaf", "binary_sensor.schlaf_pir", True, at(EVENING, 1000)) == []
    engine.motion("schlaf", "binary_sensor.schlaf_pir", False, at(EVENING, 1001))
    engine.set_blocked(False, at(EVENING, 1002))
    assert engine.tick(at(EVENING, 1100)) == []
    assert kinds(engine.tick(at(EVENING, 1303))) == [(ACTION_OFF, "gang")]


def test_disabled_engine_ignores_motion_and_ticks():
    engine = make_engine()
    engine.set_enabled(False)
    assert engine.motion("gang", "binary_sensor.gang_pir", True, EVENING) == []
    assert engine.tick(EVENING) == []


def test_daytime_change_reapplies_scene_in_occupied_room():
    engine = solo_engine()
    engine.tick(at(EVENING, 0))
    engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, 1))
    engine.light("gang", "light.gang_a", True, own=True, now=at(EVENING, 2))
    later = datetime(2026, 10, 30, 22, 0, 1)
    actions = engine.tick(later)
    assert kinds(actions) == [(ACTION_SCENE, "gang")]
    assert actions[0].settings[0].brightness == 20
    assert actions[0].brightness_pct == 100


def test_daytime_change_only_affects_rooms_whose_daytime_changed():
    cfg = two_daytime_cfg()
    cfg["edges"] = []
    engine = make_engine(cfg)
    engine.tick(at(EVENING, 0))
    for room, sensor, light in (("gang", "gang_pir", "gang_a"), ("wohn", "wohn_pir", "wohn")):
        engine.motion(room, f"binary_sensor.{sensor}", True, at(EVENING, 1))
        engine.light(room, f"light.{light}", True, own=True, now=at(EVENING, 2))
    # 20:00 starts the Wohnzimmer's "nacht"; the Gang stays in "evening" until 22:00.
    actions = engine.tick(datetime(2026, 10, 30, 20, 0, 1))
    assert kinds(actions) == [(ACTION_SCENE, "wohn")]


def test_update_config_keeps_state_of_surviving_rooms():
    engine = make_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.update_config(build_config(user_config(), DISCOVERY))
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == ACTIVE


# ------------------------------------------------------------------ lockout


def lit_engine(cfg=None):
    """Engine in which the Gang is active with its light on."""
    engine = make_engine(cfg or no_edges(user_config()))
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.light("gang", "light.gang_a", True, own=True, now=EVENING)
    return engine


def test_manual_off_blocks_switch_on_for_the_lockout_time():
    engine = lit_engine()
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 1))
    engine.light("gang", "light.gang_a", False, own=False, now=at(EVENING, 2))
    assert engine.snapshot(at(EVENING, 3))["rooms"]["gang"]["locked"] is True
    assert engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, 60)) == []
    assert engine.snapshot(at(EVENING, 60))["rooms"]["gang"]["state"] == IDLE
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 61))
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, 130))
    assert kinds(actions) == [(ACTION_SCENE, "gang")]


def test_lockout_can_be_disabled():
    cfg = no_edges(user_config())
    cfg["rooms"]["gang"]["lockout"] = 0
    engine = lit_engine(cfg)
    engine.light("gang", "light.gang_a", False, own=False, now=at(EVENING, 2))
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 3))
    assert kinds(engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, 4))) == [
        (ACTION_SCENE, "gang")
    ]


def test_lockout_also_blocks_warmup():
    engine = make_engine()
    engine.light("gang", "light.gang_a", True, own=False, now=EVENING)
    engine.light("gang", "light.gang_a", False, own=False, now=at(EVENING, 1))
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, at(EVENING, 10))
    assert [a.room_id for a in actions] == ["schlaf"]


def test_own_off_does_not_start_a_lockout():
    engine = lit_engine()
    engine.light("gang", "light.gang_a", False, own=True, now=at(EVENING, 2))
    assert engine.snapshot(at(EVENING, 3))["rooms"]["gang"]["locked"] is False


def test_scene_activation_clears_lockout():
    engine = lit_engine()
    engine.light("gang", "light.gang_a", False, own=False, now=at(EVENING, 2))
    engine.scene_activated("gang", at(EVENING, 3))
    assert engine.snapshot(at(EVENING, 4))["rooms"]["gang"]["locked"] is False


# ------------------------------------------------------------------ pause


def test_paused_room_ignores_motion_and_warmup():
    cfg = user_config()
    cfg["rooms"]["gang"]["paused"] = True
    engine = make_engine(cfg)
    assert engine.motion("gang", "binary_sensor.gang_pir", True, EVENING) == []
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)
    assert [a.room_id for a in actions] == ["schlaf"]
    assert engine.snapshot(EVENING)["rooms"]["gang"]["paused"] is True


def test_pausing_resets_a_running_room():
    engine = make_engine(no_edges(user_config()))
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    cfg = no_edges(user_config())
    cfg["rooms"]["gang"]["paused"] = True
    engine.update_config(build_config(cfg, DISCOVERY))
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == IDLE
    assert engine.tick(at(EVENING, 1000)) == []


# ------------------------------------------------------------------ sun based daytimes


def sun_cfg():
    cfg = no_edges(user_config())
    cfg["rooms"]["gang"]["daytimes"] = [
        {"id": "day", "name": "Tag", "mode": "sunrise", "offset": 30, "wait": 300, "warmup_dim": 30},
        {"id": "evening", "name": "Abend", "mode": "sunset", "offset": -30, "wait": 300, "warmup_dim": 30},
        {"id": "night", "name": "Nacht", "start": "23:00", "wait": 60, "warmup_dim": 15},
    ]
    return cfg


def test_sun_based_daytimes_follow_the_sun():
    engine = make_engine(sun_cfg())
    engine.set_sun(7 * 60, 17 * 60 + 30)  # 07:00 sunrise, 17:30 sunset
    assert engine.snapshot(datetime(2026, 12, 1, 7, 20))["rooms"]["gang"]["daytime"] == "Nacht"
    assert engine.snapshot(datetime(2026, 12, 1, 7, 40))["rooms"]["gang"]["daytime"] == "Tag"
    assert engine.snapshot(datetime(2026, 12, 1, 16, 59))["rooms"]["gang"]["daytime"] == "Tag"
    assert engine.snapshot(datetime(2026, 12, 1, 17, 0))["rooms"]["gang"]["daytime"] == "Abend"
    engine.set_sun(5 * 60, 21 * 60)  # summer
    assert engine.snapshot(datetime(2026, 6, 21, 17, 0))["rooms"]["gang"]["daytime"] == "Tag"
    assert engine.snapshot(datetime(2026, 6, 21, 20, 40))["rooms"]["gang"]["daytime"] == "Abend"


def test_sun_offset_wraps_around_midnight():
    config = build_config(sun_cfg(), DISCOVERY)
    daytimes_of_gang = config.rooms["gang"].daytimes
    # Sunset at 23:50 plus 0 offset would start after midnight; the cycle must stay valid.
    assert daytime_at(daytimes_of_gang, datetime(2026, 6, 21, 12, 0), (5 * 60, 23 * 60 + 50)).id == "day"


# ------------------------------------------------------------------ transition


def test_daytime_transition_overrides_global_transition():
    cfg = no_edges(user_config())
    cfg["rooms"]["gang"]["daytimes"][2]["transition"] = 7  # evening
    engine = make_engine(cfg)
    assert engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)[0].transition == 7
    engine = make_engine(cfg)
    assert engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT)[0].transition == 2


# ------------------------------------------------------------------ edge sensors


def sensor_cfg():
    cfg = user_config()
    cfg["rooms"]["gang"]["extra_motion"] = ["binary_sensor.gang_sued"]
    cfg["edges"] = [
        {"from": "gang", "to": "wohn", "sensors": ["binary_sensor.gang_sued"]},
        {"from": "gang", "to": "schlaf"},
    ]
    return cfg


def test_edge_with_sensor_restriction_only_fires_for_those_sensors():
    engine = make_engine(sensor_cfg())
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT)
    assert sorted(a.room_id for a in actions) == ["gang", "schlaf"]
    engine = make_engine(sensor_cfg())
    actions = engine.motion("gang", "binary_sensor.gang_sued", True, NIGHT)
    assert sorted(a.room_id for a in actions) == ["gang", "schlaf", "wohn"]


# ------------------------------------------------------------------ log


def codes(engine, room_id):
    return [entry["code"] for entry in engine.log(room_id)]


def test_log_explains_why_nothing_switched_on():
    engine = make_engine(no_edges(user_config()))
    engine.lux("gang", 120, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    entry = engine.log("gang")[0]
    assert entry["code"] == "skip_bright"
    assert entry["params"] == {"lux": 120, "cutoff": 50}


def test_log_is_newest_first_and_bounded():
    engine = make_engine(no_edges(user_config()))
    for i in range(100):
        engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, i))
        engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, i))
        engine.light("gang", "light.gang_a", False, own=True, now=at(EVENING, i))
        engine.scene_activated("gang", at(EVENING, i))
    log = engine.log("gang")
    assert len(log) == 40
    assert log[0]["t"] >= log[-1]["t"]


def test_log_records_warmup_and_timeouts():
    engine = make_engine()
    engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    warm = engine.log("gang")[0]
    assert warm["code"] == "warmup"
    assert warm["params"] == {"source": "Schlafzimmer 1", "pct": 15, "daytime": "Night"}
    engine.tick(at(NIGHT, 25))
    assert engine.log("gang")[0]["code"] == "off_warmup"


def test_log_reports_inactive_reason():
    engine = make_engine()
    engine.set_blocked(True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    assert engine.log("gang")[0] == {
        "t": EVENING.isoformat(timespec="seconds"),
        "code": "skip_inactive",
        "params": {"reason": "blocked"},
    }


def test_log_of_unknown_room_is_empty():
    assert make_engine().log("nope") == []


# --------------------------------------------------------------------- follow relations


def follow_engine(*, sensors=None, mutual=False) -> Engine:
    """Engine where gang switches wohn on and keeps it on (follow), without other relations."""
    cfg = user_config()
    edge = {"from": "gang", "to": "wohn", "follow": True}
    if sensors:
        edge["sensors"] = sensors
    cfg["edges"] = [edge]
    if mutual:
        cfg["edges"].append({"from": "wohn", "to": "gang", "follow": True})
    return make_engine(cfg)


def test_follow_edge_switches_target_on_at_full_scene():
    engine = follow_engine()
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    assert kinds(actions) == [(ACTION_SCENE, "gang"), (ACTION_SCENE, "wohn")]
    assert actions[1].brightness_pct == 100
    assert engine.snapshot(EVENING)["rooms"]["wohn"]["state"] == ACTIVE
    assert engine.log("wohn")[0]["code"] == "activated_linked"


def test_follow_edge_keeps_target_on_while_source_has_motion():
    engine = follow_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("wohn", "binary_sensor.wohn_pir", True, at(EVENING, 5))
    engine.motion("wohn", "binary_sensor.wohn_pir", False, at(EVENING, 10))
    # The target's own motion is gone but the source still sees motion: no hold time starts.
    assert engine.snapshot(at(EVENING, 10))["rooms"]["wohn"]["state"] == ACTIVE
    assert engine.tick(at(EVENING, 4000)) == []
    assert engine.snapshot(at(EVENING, 4000))["rooms"]["wohn"]["state"] == ACTIVE


def test_follow_edge_starts_hold_when_source_motion_ends():
    engine = follow_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 30))
    snap = engine.snapshot(at(EVENING, 30))["rooms"]
    assert snap["gang"]["state"] == HOLD and snap["wohn"]["state"] == HOLD
    actions = engine.tick(at(EVENING, 30 + 301))
    assert (ACTION_OFF, "wohn") in kinds(actions)


def test_follow_edge_waits_for_own_motion_of_target():
    engine = follow_engine()
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("wohn", "binary_sensor.wohn_pir", True, at(EVENING, 5))
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 30))
    assert engine.snapshot(at(EVENING, 30))["rooms"]["wohn"]["state"] == ACTIVE
    engine.motion("wohn", "binary_sensor.wohn_pir", False, at(EVENING, 60))
    assert engine.snapshot(at(EVENING, 60))["rooms"]["wohn"]["state"] == HOLD


def test_follow_edge_works_in_its_direction_only():
    engine = follow_engine()
    actions = engine.motion("wohn", "binary_sensor.wohn_pir", True, EVENING)
    assert kinds(actions) == [(ACTION_SCENE, "wohn")]
    assert engine.snapshot(EVENING)["rooms"]["gang"]["state"] == IDLE


def test_follow_edge_respects_sensor_restriction():
    engine = follow_engine(sensors=["binary_sensor.other"])
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    assert kinds(actions) == [(ACTION_SCENE, "gang")]


def test_follow_edge_does_not_switch_on_locked_or_bright_target():
    engine = follow_engine()
    engine.light("wohn", "light.wohn", True, own=False, now=EVENING)
    engine.light("wohn", "light.wohn", False, own=False, now=at(EVENING, 1))
    actions = engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, 2))
    assert kinds(actions) == [(ACTION_SCENE, "gang")]
    assert engine.log("wohn")[0]["code"] == "linked_skip_locked"


def test_follow_edge_cancels_running_hold_of_target():
    engine = follow_engine()
    engine.motion("wohn", "binary_sensor.wohn_pir", True, EVENING)
    engine.motion("wohn", "binary_sensor.wohn_pir", False, at(EVENING, 10))
    assert engine.snapshot(at(EVENING, 10))["rooms"]["wohn"]["state"] == HOLD
    engine.motion("gang", "binary_sensor.gang_pir", True, at(EVENING, 20))
    assert engine.snapshot(at(EVENING, 20))["rooms"]["wohn"]["state"] == ACTIVE


def test_mutual_follow_ends_when_both_rooms_are_quiet():
    engine = follow_engine(mutual=True)
    engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)
    engine.motion("gang", "binary_sensor.gang_pir", False, at(EVENING, 30))
    snap = engine.snapshot(at(EVENING, 30))["rooms"]
    assert snap["gang"]["state"] == HOLD and snap["wohn"]["state"] == HOLD
    engine.tick(at(EVENING, 30 + 301))
    snap = engine.snapshot(at(EVENING, 400))["rooms"]
    assert snap["gang"]["state"] == IDLE and snap["wohn"]["state"] == IDLE


def test_follow_option_is_sanitised_per_edge():
    cfg = normalize_user_config({"edges": [{"from": "a", "to": "b", "follow": True}, {"from": "b", "to": "a"}]})
    assert [e["follow"] for e in cfg["edges"]] == [True, False]


# ------------------------------------------------------- relations limited to daytimes


def test_edge_reacts_only_in_selected_daytimes_of_the_target():
    cfg = user_config()
    cfg["edges"] = [{"from": "schlaf", "to": "gang", "daytimes": ["evening"]}]
    engine = make_engine(cfg)
    assert kinds(engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING)) == [
        (ACTION_SCENE, "schlaf"),
        (ACTION_SCENE, "gang"),
    ]
    engine = make_engine(cfg)
    actions = engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT)
    assert kinds(actions) == [(ACTION_SCENE, "schlaf")]
    assert engine.log("gang")[0]["code"] == "edge_skip_daytime"


def test_edge_daytime_filter_applies_to_follow_relations():
    cfg = user_config()
    cfg["edges"] = [{"from": "gang", "to": "wohn", "follow": True, "daytimes": ["night"]}]
    engine = make_engine(cfg)
    assert kinds(engine.motion("gang", "binary_sensor.gang_pir", True, EVENING)) == [(ACTION_SCENE, "gang")]
    engine = make_engine(cfg)
    assert (ACTION_SCENE, "wohn") in kinds(engine.motion("gang", "binary_sensor.gang_pir", True, NIGHT))


def test_edge_without_daytime_filter_reacts_always_and_ids_are_sanitised():
    engine = make_engine()
    assert (ACTION_SCENE, "gang") in kinds(engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING))
    cfg = normalize_user_config({"edges": [{"from": "a", "to": "b", "daytimes": ["night", 5, ""]}]})
    assert cfg["edges"][0]["daytimes"] == ["night"]


def test_daytime_filter_can_be_switched_off_without_losing_the_selection():
    cfg = user_config()
    cfg["edges"] = [{"from": "schlaf", "to": "gang", "use_daytimes": False, "daytimes": ["evening"]}]
    engine = make_engine(cfg)
    assert (ACTION_SCENE, "gang") in kinds(engine.motion("schlaf", "binary_sensor.schlaf_pir", True, NIGHT))


def test_enabled_daytime_filter_without_daytimes_never_reacts():
    cfg = user_config()
    cfg["edges"] = [{"from": "schlaf", "to": "gang", "use_daytimes": True, "daytimes": []}]
    engine = make_engine(cfg)
    assert (ACTION_SCENE, "gang") not in kinds(engine.motion("schlaf", "binary_sensor.schlaf_pir", True, EVENING))
