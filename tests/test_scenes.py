"""Tests for scene settings, their sanitising and the resulting service calls."""

from __future__ import annotations

import pytest

from custom_components.roomflow_light.config import (
    ConfigError,
    LightSetting,
    build_config,
    light_settings_from_user,
    normalize_user_config,
)
from custom_components.roomflow_light.scenes import scale_brightness, scene_service_calls


def test_scale_brightness_bounds():
    assert scale_brightness(100, 30) == 30
    assert scale_brightness(2, 10) == 1
    assert scale_brightness(100, 100) == 100
    assert scale_brightness(100, 250) == 100


def test_unchanged_lights_are_skipped():
    calls = scene_service_calls((LightSetting("light.a", change=False),), 100, 0)
    assert calls == []


def test_light_with_colour_temperature_and_dim():
    setting = LightSetting("light.a", brightness=80, color_mode="temp", kelvin=2400)
    [(domain, service, data)] = scene_service_calls((setting,), 50, 2)
    assert (domain, service) == ("light", "turn_on")
    assert data == {
        "entity_id": "light.a",
        "brightness_pct": 40,
        "color_temp_kelvin": 2400,
        "transition": 2,
    }


def test_light_with_rgb_colour():
    setting = LightSetting("light.a", color_mode="color", color="#ff8000")
    [(_, _, data)] = scene_service_calls((setting,), 100, 0)
    assert data["rgb_color"] == [255, 128, 0]
    assert "transition" not in data


def test_effect_replaces_colour():
    setting = LightSetting("light.a", color_mode="color", color="#ff0000", effect="rainbow")
    [(_, _, data)] = scene_service_calls((setting,), 100, 0)
    assert data["effect"] == "rainbow"
    assert "rgb_color" not in data and "color_temp_kelvin" not in data


def test_colour_none_keeps_colour():
    [(_, _, data)] = scene_service_calls((LightSetting("light.a"),), 100, 0)
    assert set(data) == {"entity_id", "brightness_pct"}


def test_lights_to_switch_off_are_grouped_per_domain():
    settings = (
        LightSetting("light.a", on=False),
        LightSetting("light.b", on=False),
        LightSetting("switch.c", on=False),
        LightSetting("switch.d"),
    )
    calls = scene_service_calls(settings, 100, 3)
    assert ("switch", "turn_on", {"entity_id": "switch.d"}) in calls
    assert ("light", "turn_off", {"entity_id": ["light.a", "light.b"], "transition": 3}) in calls
    assert ("switch", "turn_off", {"entity_id": ["switch.c"]}) in calls


def test_normalize_light_settings_clamp_and_default():
    cfg = normalize_user_config(
        {
            "rooms": {
                "a": {
                    "daytimes": [
                        {
                            "id": "night",
                            "lights": {
                                "light.x": {
                                    "brightness": 900,
                                    "kelvin": 5,
                                    "color": "red",
                                    "color_mode": "weird",
                                    "on": "yes",
                                }
                            },
                        }
                    ]
                }
            }
        }
    )
    light = cfg["rooms"]["a"]["daytimes"][0]["lights"]["light.x"]
    assert light == {
        "change": True,
        "on": True,
        "brightness": 100,
        "color_mode": "none",
        "kelvin": 1000,
        "color": "#ffffff",
        "effect": "",
        "keep_brightness": False,
        "onoff_on": None,
    }


def test_build_config_gives_every_room_light_a_setting():
    discovery = {
        "areas": {
            "a": {"name": "A", "floor_id": None, "lights": ["light.1", "light.2"], "motion": [], "lux": []}
        }
    }
    user = {
        "rooms": {
            "a": {
                "enabled": True,
                "daytimes": [
                    {
                        "id": "night",
                        "lights": {"light.1": {"on": False}, "light.gone": {"on": False}},
                    }
                ],
            }
        }
    }
    room = build_config(user, discovery).rooms["a"]
    night = {s.entity_id: s for s in room.daytimes[0].settings}
    assert set(night) == {"light.1", "light.2"}
    assert night["light.1"].on is False
    assert night["light.2"].on is True and night["light.2"].brightness == 100


def test_new_daytime_fields_are_sanitised():
    room = normalize_user_config(
        {
            "rooms": {
                "a": {
                    "lockout": 99999,
                    "paused": "yes",
                    "daytimes": [
                        {"id": "x", "mode": "moon", "offset": 9999, "transition": -3},
                        {"id": "y", "mode": "sunset", "offset": -45},
                    ],
                }
            }
        }
    )["rooms"]["a"]
    assert room["lockout"] == 3600
    assert room["paused"] is False
    first, second = room["daytimes"]
    assert (first["mode"], first["offset"], first["transition"]) == ("time", 360, 0)
    assert (second["mode"], second["offset"], second["transition"]) == ("sunset", -45, None)


def test_edge_sensors_are_sanitised():
    edge = normalize_user_config(
        {"edges": [{"from": "a", "to": "b", "sensors": ["binary_sensor.x", "binary_sensor.x", 5, ""]}]}
    )["edges"][0]
    assert edge["sensors"] == ["binary_sensor.x"]


def test_light_settings_from_user_for_preview():
    settings = light_settings_from_user(
        {"light.a": {"brightness": 40, "color_mode": "temp", "kelvin": 3000}, "nonsense": {}}
    )
    assert [s.entity_id for s in settings] == ["light.a"]
    assert settings[0].brightness == 40 and settings[0].kelvin == 3000
    with pytest.raises(ConfigError):
        light_settings_from_user([])
