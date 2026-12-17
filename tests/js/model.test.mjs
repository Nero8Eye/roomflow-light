// Tests for the pure editor modules; run with `node --test tests/js`.
import test from "node:test";
import assert from "node:assert/strict";
import { autoLayout, boundingBox, clipToRect, fitView, NODE_H, NODE_W } from "../../custom_components/roomflow_light/frontend/layout.js";
import {
  captureSetting,
  activeDaytimes,
  completeSun,
  lightSource,
  sourceDaytimes,
  completePhases,
  defaultPhases,
  defaultSunStages,
  kelvinToRgb,
  sunSettingAt,
  defaultLightSetting,
  validateConfig,
  completeRoom,
  copyDaytime,
  floorList,
  initialFloor,
  parseImport,
  roomWarnings,
  startMinutes,
  suggestRooms,
  timelineSegments,
} from "../../custom_components/roomflow_light/frontend/model.js";

test("autoLayout puts a chain in columns following the arrows", () => {
  const pos = autoLayout(
    ["wohn", "gang", "schlaf"],
    [
      { from: "schlaf", to: "gang" },
      { from: "gang", to: "wohn" },
      { from: "wohn", to: "gang" },
    ],
  );
  assert.ok(pos.schlaf.x < pos.gang.x && pos.gang.x < pos.wohn.x);
  assert.equal(pos.schlaf.y, pos.gang.y);
});

test("autoLayout stacks groups and grids isolated rooms below", () => {
  const pos = autoLayout(["a", "b", "c", "d", "e", "f", "g"], [{ from: "a", to: "b" }, { from: "c", to: "d" }]);
  assert.ok(pos.c.y > pos.a.y);
  const isolatedY = [pos.e.y, pos.f.y, pos.g.y];
  assert.ok(isolatedY.every((y) => y > pos.c.y));
  assert.equal(new Set(Object.values(pos).map((p) => `${p.x},${p.y}`)).size, 7);
});

test("autoLayout never overlaps rooms of a branching graph", () => {
  const ids = ["hub", "a", "b", "c", "d"];
  const pos = autoLayout(ids, ["a", "b", "c", "d"].map((to) => ({ from: "hub", to })));
  const rects = ids.map((id) => pos[id]);
  for (let i = 0; i < rects.length; i++) {
    for (let j = i + 1; j < rects.length; j++) {
      const overlap =
        Math.abs(rects[i].x - rects[j].x) < NODE_W && Math.abs(rects[i].y - rects[j].y) < NODE_H;
      assert.equal(overlap, false, `${ids[i]} overlaps ${ids[j]}`);
    }
  }
});

test("autoLayout ignores edges to rooms that are not part of the layout", () => {
  const pos = autoLayout(["a", "b"], [{ from: "a", to: "elsewhere" }]);
  assert.deepEqual(Object.keys(pos).sort(), ["a", "b"]);
});

test("clipToRect leaves the rectangle on its border", () => {
  const p = clipToRect({ x: 0, y: 0 }, { x: 1000, y: 0 });
  assert.equal(p.x, NODE_W / 2);
  assert.equal(p.y, 0);
});

test("fitView centres the box and respects the maximum scale", () => {
  const view = fitView({ x: 0, y: 0, w: 100, h: 50 }, 1000, 800, 32, 1.25);
  assert.equal(view.scale, 1.25);
  const centreX = view.x + 1000 / view.scale / 2;
  assert.equal(centreX, 50);
  assert.equal(fitView(null, 100, 100).scale, 1);
  assert.deepEqual(boundingBox([]), null);
});

test("startMinutes resolves sun based daytimes", () => {
  const sun = [7 * 60, 17 * 60];
  assert.equal(startMinutes({ mode: "sunrise", offset: 30 }, sun), 450);
  assert.equal(startMinutes({ mode: "sunset", offset: -30 }, sun), 990);
  assert.equal(startMinutes({ mode: "sunset", offset: 600 }, sun), 180);
  assert.equal(startMinutes({ mode: "time", start: "22:15" }, sun), 1335);
});

test("timelineSegments cover the whole day and wrap the last daytime", () => {
  const segments = timelineSegments(
    [
      { id: "a", name: "Day", mode: "time", start: "06:00" },
      { id: "b", name: "Night", mode: "time", start: "22:00" },
    ],
    [360, 1080],
  );
  assert.deepEqual(
    segments.map((s) => [s.id, s.from, s.to]),
    [["b", 0, 360], ["a", 360, 1320], ["b", 1320, 1440]],
  );
  assert.deepEqual(timelineSegments([{ id: "x", name: "All", mode: "time", start: "00:00" }], [0, 0]).map((s) => [s.from, s.to]), [[0, 1440]]);
});

test("captureSetting reproduces brightness, colour temperature, colour and effect", () => {
  const temp = captureSetting({ state: "on", attributes: { brightness: 128, color_mode: "color_temp", color_temp_kelvin: 2700 } });
  assert.deepEqual([temp.on, temp.brightness, temp.color_mode, temp.kelvin], [true, 50, "temp", 2700]);
  const colour = captureSetting({ state: "on", attributes: { brightness: 255, color_mode: "xy", rgb_color: [255, 128, 0], effect: "candle" } });
  assert.deepEqual([colour.color_mode, colour.color, colour.effect], ["color", "#ff8000", "candle"]);
  const off = captureSetting({ state: "off", attributes: { brightness: null } });
  assert.deepEqual([off.on, off.change], [false, true]);
  assert.equal(captureSetting(undefined), null);
  assert.equal(captureSetting({ state: "on", attributes: { effect: "None" } }).effect, "");
});

test("copyDaytime maps lights by id and uses a template for the others", () => {
  const source = {
    id: "x", name: "Abend", mode: "sunset", start: "18:00", offset: -30, wait: 120, warmup_dim: 20, transition: 3,
    lights: {
      "light.a": { change: true, on: false, brightness: 100, color_mode: "none", kelvin: 2700, color: "#ffffff", effect: "" },
      "light.b": { change: true, on: true, brightness: 40, color_mode: "temp", kelvin: 2400, color: "#ffffff", effect: "" },
    },
  };
  const copy = copyDaytime(source, ["light.b", "light.z"], "new1");
  assert.equal(copy.id, "new1");
  assert.equal(copy.lights["light.b"].brightness, 40);
  assert.equal(copy.lights["light.z"].brightness, 40, "template is the first light that is on");
  assert.equal(copy.mode, "sunset");
  copy.lights["light.b"].brightness = 1;
  assert.equal(source.lights["light.b"].brightness, 40, "copy is independent of the source");
});

const disc = {
  floors: [{ id: "og", name: "OG", level: 1 }, { id: "eg", name: "EG", level: 0 }],
  areas: {
    gang: { name: "Gang", floor_id: "og", lights: ["light.g"], motion: ["binary_sensor.g"], lux: [] },
    keller: { name: "Keller", floor_id: null, lights: ["light.k"], motion: [], lux: [] },
    bad: { name: "Bad", floor_id: "eg", lights: ["light.b"], motion: ["binary_sensor.b"], lux: [] },
  },
};

test("floorList sorts by level and adds an entry for rooms without floor", () => {
  assert.deepEqual(floorList(disc, "Ohne").map((f) => f.id), ["eg", "og", ""]);
  assert.deepEqual(floorList({ floors: disc.floors, areas: { gang: disc.areas.gang } }, "Ohne").map((f) => f.id), ["eg", "og"]);
});

test("initialFloor prefers the stored floor, then a floor with an enabled room", () => {
  const floors = floorList(disc, "Ohne");
  const cfg = { rooms: { gang: { enabled: true } } };
  assert.equal(initialFloor(disc, cfg, floors, "eg"), "eg");
  assert.equal(initialFloor(disc, cfg, floors, "zzz"), "og");
  assert.equal(initialFloor(disc, { rooms: {} }, floors, null), "eg");
});

test("suggestRooms needs a light and a motion sensor", () => {
  assert.deepEqual(suggestRooms(disc, { rooms: {} }).sort(), ["bad", "gang"]);
  assert.deepEqual(suggestRooms(disc, { rooms: { gang: { enabled: true } } }), ["bad"]);
});

test("roomWarnings flags rooms that cannot work", () => {
  const cfg = { rooms: { keller: completeRoom({ enabled: true, sun_off: true }) }, edges: [] };
  const codes = roomWarnings("keller", cfg, disc, { "light.k": {} }).map((w) => w.code);
  assert.deepEqual(codes.sort(), ["noMotion", "sunOffNoLux"]);
  const fed = { ...cfg, edges: [{ from: "gang", to: "keller", enabled: true }] };
  assert.equal(roomWarnings("keller", fed, disc, { "light.k": {} }).some((w) => w.code === "noMotion"), false);
  assert.equal(roomWarnings("keller", fed, disc, {}).some((w) => w.code === "unknownEntity"), true);
  assert.deepEqual(roomWarnings("gang", { rooms: {}, edges: [] }, disc, {}), []);
});

test("roomWarnings also covers prepared rooms that are not enabled", () => {
  const cfg = { rooms: { keller: completeRoom({ enabled: false }) }, edges: [] };
  const codes = roomWarnings("keller", cfg, disc, { "light.k": {} }).map((w) => w.code);
  assert.ok(codes.includes("noMotion"));
});

test("roomWarnings reports daytimes with the same start", () => {
  const room = completeRoom({ enabled: true, mode: "own" });
  room.daytimes[1].start = room.daytimes[0].start;
  const cfg = { rooms: { gang: room }, edges: [] };
  const codes = roomWarnings("gang", cfg, disc, { "light.g": {}, "binary_sensor.g": {} }).map((w) => w.code);
  assert.deepEqual(codes, ["sameStart"]);
});

test("completeRoom fills defaults and keeps existing daytimes", () => {
  const room = completeRoom({ enabled: true, daytimes: [{ id: "x", name: "Only", start: "00:00", wait: 60, warmup_dim: 10 }] });
  assert.equal(room.daytimes.length, 1);
  assert.deepEqual(room.daytimes[0].lights, {});
  assert.equal(room.daytimes[0].mode, "time");
  assert.equal(completeRoom({ daytimes: [] }).daytimes.length, 4);
  assert.equal(completeRoom(undefined).lockout, 120);
});

test("parseImport accepts configurations and rejects other JSON", () => {
  assert.deepEqual(parseImport('{"rooms":{}}'), { settings: {}, edges: [], rooms: {} });
  assert.throws(() => parseImport("[]"));
  assert.throws(() => parseImport('{"foo":1}'));
  assert.throws(() => parseImport("not json"));
});

const vDisc = { floors: [], areas: { a: { name: "A", lights: ["light.a"], motion: ["binary_sensor.a"], lux: [] } } };
const vStates = { "light.a": {}, "binary_sensor.a": {} };

function vConfig(overrides = {}) {
  const room = completeRoom({ enabled: true, mode: "own", ...overrides });
  room.daytimes[0].lights = { "light.a": defaultLightSetting() };
  return { settings: {}, edges: [], rooms: { a: room } };
}

test("validateConfig accepts a plain room", () => {
  assert.deepEqual(validateConfig(vConfig(), vDisc, vStates), []);
});

test("validateConfig blocks daylight adjustment without sensor or with a wrong range", () => {
  const noSensor = validateConfig(vConfig({ daylight: true }), vDisc, vStates);
  assert.ok(noSensor.some((i) => i.level === "error" && i.key === "val_daylightNoLux" && i.section === "comfort"));
  const disc = { ...vDisc, areas: { a: { ...vDisc.areas.a, lux: ["sensor.lux"] } } };
  const range = validateConfig(vConfig({ daylight: true, comp_lux_low: 300, comp_lux_high: 100 }), disc, vStates);
  assert.ok(range.some((i) => i.key === "val_daylightRange"));
});

test("validateConfig flags event buttons without event type and unknown hold entities", () => {
  const states = { ...vStates, "event.knopf": { attributes: {} } };
  const items = validateConfig(vConfig({
    buttons: [{ entity_id: "event.knopf", short_event: "", long_event: "", long_action: "all_off" }],
    hold_entities: [{ entity_id: "media_player.weg", when: "on" }],
  }), vDisc, states);
  assert.ok(items.some((i) => i.level === "error" && i.key === "val_buttonNoEvent"));
  assert.ok(items.some((i) => i.level === "warning" && i.key === "warn_unknownEntity" && i.section === "hold"));
});

test("validateConfig ignores rooms that are not controlled", () => {
  const cfg = vConfig({ enabled: false, daylight: true });
  assert.deepEqual(validateConfig(cfg, vDisc, vStates), []);
});

test("validateConfig warns about a missing scene and a too short maximum on-time", () => {
  const cfg = vConfig({ max_on: 30 });
  cfg.rooms.a.daytimes.forEach((d) => (d.lights = {}));
  const keys = validateConfig(cfg, vDisc, vStates).map((i) => i.key);
  assert.ok(keys.includes("val_noScene") && keys.includes("val_maxOnShort"));
});

test("validateConfig lets a room without lights be saved and skips the scene hint for it", () => {
  const disc = { floors: [], areas: { a: { name: "A", lights: [], motion: ["binary_sensor.a"], lux: [] } } };
  const cfg = { settings: {}, edges: [], rooms: { a: completeRoom({ enabled: true, mode: "own" }) } };
  const items = validateConfig(cfg, disc, { "binary_sensor.a": {} });
  assert.ok(items.every((i) => i.level === "warning"));
  assert.ok(!items.some((i) => i.key === "val_noScene"));
});

test("completeSun fills in the default stages and missing light fields", () => {
  assert.equal(completeSun(undefined).stages.length, 7);
  const stage = completeSun({ stages: [{ id: "x", light: { brightness: 40 } }] }).stages[0];
  assert.equal(stage.light.brightness, 40);
  assert.equal(stage.light.color_mode, "temp");
});

test("sunSettingAt glides between stages and wraps over midnight", () => {
  const stages = [
    { id: "a", mode: "time", start: "06:00", offset: 0, light: { brightness: 10, color_mode: "color", color: "#ff0000", kelvin: 2000 } },
    { id: "b", mode: "time", start: "12:00", offset: 0, light: { brightness: 100, color_mode: "temp", color: "#ffffff", kelvin: 4000 } },
    { id: "c", mode: "time", start: "20:00", offset: 0, light: { brightness: 20, color_mode: "temp", color: "#ffffff", kelvin: 2000 } },
  ];
  const sun = [420, 1020];
  assert.equal(sunSettingAt(stages, sun, 9 * 60).brightness, 55);
  assert.equal(sunSettingAt(stages, sun, 12 * 60).brightness, 100);
  const night = sunSettingAt(stages, sun, 3 * 60);
  assert.ok(night.brightness > 10 && night.brightness < 20);
  assert.equal(sunSettingAt(stages, sun, 3 * 60).stage.id, "c");
});

test("kelvinToRgb is warm for low and cool for high temperatures", () => {
  const warm = kelvinToRgb(2000);
  const cool = kelvinToRgb(6500);
  assert.ok(warm[0] > warm[2] && cool[2] >= cool[0] - 5);
  assert.deepEqual(kelvinToRgb(6600).map((c) => c > 240), [true, true, true]);
});

test("activeDaytimes picks the stages for rooms in sun mode", () => {
  const cfg = { sun: { stages: defaultSunStages() } };
  assert.equal(activeDaytimes(cfg, { mode: "sun", daytimes: [] }).length, 7);
  assert.equal(activeDaytimes(cfg, { mode: "own", daytimes: [1] }).length, 1);
});

test("new rooms use the global daytimes and phases come with defaults", () => {
  assert.equal(completeRoom({}).mode, "global");
  assert.equal(completePhases(undefined).length, 4);
  const cfg = { phases: defaultPhases(), sun: { stages: defaultSunStages() } };
  assert.equal(activeDaytimes(cfg, { mode: "global", daytimes: [] }).length, 4);
});

test("phases change in one step while the sun simulation glides", () => {
  const phases = defaultPhases();
  const sun = [420, 1020];
  assert.equal(sunSettingAt(phases, sun, 8 * 60 + 59, false).brightness, 60);
  assert.equal(sunSettingAt(phases, sun, 9 * 60, false).brightness, 100);
  assert.ok(sunSettingAt(phases, sun, 8 * 60 + 59, true).brightness > 90);
});

test("validateConfig does not ask global rooms for own scenes", () => {
  const cfg = { settings: {}, edges: [], phases: defaultPhases(), sun: { stages: [] }, rooms: { a: completeRoom({ enabled: true }) } };
  const disc = { floors: [], areas: { a: { name: "A", lights: ["light.a"], motion: ["binary_sensor.a"], lux: [] } } };
  assert.deepEqual(validateConfig(cfg, disc, { "light.a": {}, "binary_sensor.a": {} }), []);
});

test("lightSource falls back to the mode of the room and sourceDaytimes picks the matching list", () => {
  const room = completeRoom({ mode: "global", light_rules: { "light.a": { source: "sun", off: [] }, "light.b": { source: "inherit", off: ["x"] } } });
  assert.equal(lightSource(room, "light.a"), "sun");
  assert.equal(lightSource(room, "light.b"), "global");
  assert.equal(lightSource(room, "light.c"), "global");
  const cfg = { phases: defaultPhases(), sun: { stages: defaultSunStages() } };
  assert.equal(sourceDaytimes(cfg, room, "sun").length, 7);
  assert.equal(sourceDaytimes(cfg, room, "global").length, 4);
  assert.equal(sourceDaytimes(cfg, room, "own"), room.daytimes);
});
