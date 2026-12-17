/* Configuration model helpers of the editor (pure functions, no DOM). */

export const MAX_DAYTIMES = 12;

export const DEFAULT_DAYTIMES = [
  { id: "morning", name: "Morgen", start: "06:00", wait: 300, warmup_dim: 30 },
  { id: "day", name: "Tag", start: "09:00", wait: 300, warmup_dim: 30 },
  { id: "evening", name: "Abend", start: "18:00", wait: 300, warmup_dim: 30 },
  { id: "night", name: "Nacht", start: "22:00", wait: 60, warmup_dim: 15 },
];

export function defaultLightSetting() {
  return { change: true, on: true, brightness: 100, color_mode: "none", kelvin: 2700, color: "#ffffff", effect: "", keep_brightness: false };
}

export function defaultDaytime(overrides = {}) {
  return { mode: "time", offset: 0, transition: null, lights: {}, ...overrides };
}

export function defaultDaytimes() {
  return DEFAULT_DAYTIMES.map((d) => defaultDaytime(d));
}

/** Stages of the sun simulation a new installation starts with (mirrors DEFAULT_SUN_STAGES of the integration). */
export const DEFAULT_SUN_STAGES = [
  ["night_end", "Nacht Ende", "sunrise", -120, 5, 2000, 60, 15],
  ["dawn", "Morgenrot", "sunrise", -60, 10, 2000, 300, 30, "#ff3d00"],
  ["morning", "Morgen", "sunrise", 60, 60, 2700, 300, 30],
  ["day", "Tag", "sunrise", 180, 100, 4500, 300, 30],
  ["evening", "Abend", "sunset", -120, 80, 3500, 300, 30],
  ["dusk", "Abendrot", "sunset", 0, 40, 2300, 300, 30],
  ["night", "Nacht", "sunset", 90, 5, 2000, 60, 15],
];

export function defaultStage(overrides = {}) {
  return {
    id: "stage", name: "Stufe", mode: "time", start: "12:00", offset: 0, wait: 300, warmup_dim: 30, transition: null,
    light: { on: true, keep_brightness: false, brightness: 100, color_mode: "temp", kelvin: 2700, color: "#ffffff" },
    ...overrides,
  };
}

export function defaultSunStages() {
  return DEFAULT_SUN_STAGES.map(([id, name, mode, offset, brightness, kelvin, wait, warmup_dim, color]) =>
    defaultStage({
      id, name, mode, offset, wait, warmup_dim,
      light: { ...defaultStage().light, brightness, color_mode: color ? "color" : "temp", kelvin, color: color || "#ffffff" },
    }));
}

/** Global daytime phases a new installation starts with (mirrors DEFAULT_PHASES of the integration). */
export const DEFAULT_PHASES = [
  ["morning", "Morgen", "06:00", 60, 2700, 300, 30],
  ["day", "Tag", "09:00", 100, 4500, 300, 30],
  ["evening", "Abend", "18:00", 70, 2700, 300, 30],
  ["night", "Nacht", "22:00", 15, 2200, 60, 15],
];

export function defaultPhases() {
  return DEFAULT_PHASES.map(([id, name, start, brightness, kelvin, wait, warmup_dim]) =>
    defaultStage({ id, name, start, wait, warmup_dim, light: { ...defaultStage().light, brightness, kelvin } }));
}

/** Fill in the global phases of a configuration that was stored without them. */
export function completePhases(phases) {
  const list = Array.isArray(phases) && phases.length ? phases : defaultPhases();
  return list.map((st) => defaultStage({ ...st, light: { ...defaultStage().light, ...(st.light || {}) } }));
}

/** Fill in the sun simulation of a configuration that was stored without one. */
export function completeSun(sun) {
  const stages = Array.isArray(sun?.stages) && sun.stages.length ? sun.stages : defaultSunStages();
  return { stages: stages.map((st) => defaultStage({ ...st, light: { ...defaultStage().light, ...(st.light || {}) } })) };
}

/** The daytimes a room really uses: its own ones, or the shared sun stages in sun mode. */
export function activeDaytimes(cfg, room) {
  if (room.mode === "sun") return cfg.sun?.stages || [];
  if (room.mode === "global") return cfg.phases || [];
  return room.daytimes;
}

/** Source of daytimes a light follows: its own rule, else the mode of the room. */
export function lightSource(room, entity) {
  const source = room.light_rules?.[entity]?.source;
  return source && source !== "inherit" ? source : room.mode;
}

/** Daytimes of one source ("own", "sun" or "global") for a room. */
export function sourceDaytimes(cfg, room, source) {
  if (source === "sun") return cfg.sun?.stages || [];
  if (source === "global") return cfg.phases || [];
  return room.daytimes;
}

export function defaultRoom() {
  return {
    mode: "global",
    light_rules: {},
    enabled: false,
    paused: false,
    x: null,
    y: null,
    extra_lights: [],
    extra_motion: [],
    excluded: [],
    lux_sensor: "",
    use_lux: true,
    lux_cutoff: 50,
    sun_off: false,
    lux_off: 200,
    sun_off_delay: 300,
    force_scene_change: true,
    manual_takeover: true,
    lockout: 120,
    hold_entities: [],
    max_on: 0,
    stuck_after: 0,
    respect_manual: true,
    prewarn: 0,
    prewarn_pct: 20,
    daylight: false,
    comp_lux_low: 50,
    comp_lux_high: 500,
    comp_min_pct: 30,
    blend: 0,
    buttons: [],
    daytimes: defaultDaytimes(),
  };
}

/** Fill in everything a room entry may be missing, keeping what is there. */
export function completeRoom(room) {
  const merged = { ...defaultRoom(), ...(room || {}) };
  if (!Array.isArray(merged.daytimes) || !merged.daytimes.length) merged.daytimes = defaultDaytimes();
  merged.daytimes = merged.daytimes.map((d) => defaultDaytime({ ...d, lights: d.lights || {} }));
  return merged;
}

export function toMinutes(time) {
  const [hours, minutes] = String(time).split(":").map(Number);
  return (hours || 0) * 60 + (minutes || 0);
}

const wrapDay = (minutes) => ((minutes % 1440) + 1440) % 1440;

/** Minute of the day at which a daytime starts; `sun` is [sunrise, sunset] in minutes. */
export function startMinutes(daytime, sun) {
  if (daytime.mode === "sunrise") return wrapDay(sun[0] + (daytime.offset || 0));
  if (daytime.mode === "sunset") return wrapDay(sun[1] + (daytime.offset || 0));
  return toMinutes(daytime.start);
}

/** Approximate colour of a black body radiator as [r, g, b]. */
export function kelvinToRgb(kelvin) {
  const t = Math.max(1000, Math.min(10000, kelvin)) / 100;
  const red = t <= 66 ? 255 : 329.698727446 * (t - 60) ** -0.1332047592;
  const green = t <= 66 ? 99.4708025861 * Math.log(t) - 161.1195681661 : 288.1221695283 * (t - 60) ** -0.0755148492;
  let blue = 255;
  if (t < 66) blue = t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307;
  return [red, green, blue].map((c) => Math.max(0, Math.min(255, Math.round(c))));
}

function stageRgb(light) {
  if (light.color_mode === "color") return [1, 3, 5].map((i) => parseInt(light.color.slice(i, i + 2), 16));
  return kelvinToRgb(light.kelvin);
}

/** Brightness and colour of the sun simulation at a minute of the day (same maths as the integration). */
export function sunSettingAt(stages, sun, minute, glide = true) {
  if (!stages.length) return null;
  const ordered = stages.map((st) => ({ st, start: startMinutes(st, sun) })).sort((a, b) => a.start - b.start);
  let index = ordered.length - 1;
  ordered.forEach((o, i) => { if (o.start <= minute) index = i; });
  const prev = ordered[index];
  if (ordered.length < 2) return { brightness: prev.st.light.brightness, rgb: stageRgb(prev.st.light), stage: prev.st, on: prev.st.light.on !== false };
  const next = ordered[(index + 1) % ordered.length];
  const length = (next.start - prev.start + 1440) % 1440 || 1440;
  const done = (minute - prev.start + 1440) % 1440;
  const t = glide ? Math.min(1, done / length) : 0;
  const a = prev.st.light;
  const b = next.st.light;
  const ca = stageRgb(a);
  const cb = stageRgb(b);
  return {
    brightness: a.brightness + (b.brightness - a.brightness) * t,
    rgb: ca.map((v, i) => Math.round(v + (cb[i] - v) * t)),
    stage: prev.st,
    on: a.on !== false,
  };
}

/** Segments of a 24 h bar: [{id, name, from, to}] with minutes; the last daytime wraps over midnight. */
export function timelineSegments(daytimes, sun) {
  const ordered = daytimes
    .map((d) => ({ id: d.id, name: d.name, start: startMinutes(d, sun) }))
    .sort((a, b) => a.start - b.start);
  if (!ordered.length) return [];
  const segments = [];
  const first = ordered[0];
  const last = ordered[ordered.length - 1];
  if (first.start > 0) segments.push({ id: last.id, name: last.name, from: 0, to: first.start });
  ordered.forEach((d, i) => {
    const to = i + 1 < ordered.length ? ordered[i + 1].start : 1440;
    if (to > d.start) segments.push({ id: d.id, name: d.name, from: d.start, to });
  });
  return segments;
}

function rgbToHex(rgb) {
  return `#${rgb.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0")).join("")}`;
}

/** Scene setting that reproduces the current state of a light or switch entity. */
export function captureSetting(state) {
  if (!state) return null;
  const setting = defaultLightSetting();
  const attrs = state.attributes || {};
  setting.on = state.state === "on";
  if (!setting.on) return setting;
  if (typeof attrs.brightness === "number") {
    setting.brightness = Math.max(1, Math.min(100, Math.round((attrs.brightness / 255) * 100)));
  }
  if (attrs.color_mode === "color_temp" && typeof attrs.color_temp_kelvin === "number") {
    setting.color_mode = "temp";
    setting.kelvin = Math.round(attrs.color_temp_kelvin);
  } else if (["hs", "xy", "rgb", "rgbw", "rgbww"].includes(attrs.color_mode) && Array.isArray(attrs.rgb_color)) {
    setting.color_mode = "color";
    setting.color = rgbToHex(attrs.rgb_color);
  }
  if (attrs.effect && !["None", "none", "off"].includes(attrs.effect)) setting.effect = attrs.effect;
  return setting;
}

/** Lights of a room after exclusions and manual additions. */
export function effectiveEntities(room, area, kind) {
  const extra = kind === "lights" ? room.extra_lights : room.extra_motion;
  const excluded = new Set(room.excluded);
  return [...new Set([...area[kind], ...extra])].filter((e) => !excluded.has(e));
}

/**
 * Copy a daytime into another room. Lights present in the source keep their settings; other
 * lights of the target room get the settings of the first light that is switched on in the source.
 */
export function copyDaytime(source, targetLights, newId) {
  const sourceSettings = Object.values(source.lights);
  const template = sourceSettings.find((l) => l.change && l.on) || sourceSettings[0] || defaultLightSetting();
  const lights = {};
  for (const id of targetLights) {
    lights[id] = JSON.parse(JSON.stringify(source.lights[id] || template));
  }
  return {
    id: newId,
    name: source.name,
    mode: source.mode,
    start: source.start,
    offset: source.offset,
    wait: source.wait,
    warmup_dim: source.warmup_dim,
    transition: source.transition,
    lights,
  };
}

export function uniqueId(used, prefix = "dt") {
  let id = `${prefix}${Date.now().toString(36)}`;
  while (used.has(id)) id += "_";
  return id;
}

/** Floors for the dropdown (ascending by level); rooms without a valid floor form an extra entry. */
export function floorList(disc, noFloorName) {
  const floors = [...disc.floors].sort((a, b) => (a.level ?? 0) - (b.level ?? 0) || a.name.localeCompare(b.name));
  const known = new Set(floors.map((f) => f.id));
  const list = floors.map((f) => ({ id: f.id, name: f.name }));
  if (Object.values(disc.areas).some((a) => !known.has(a.floor_id))) list.push({ id: "", name: noFloorName });
  return list;
}

export function floorOfArea(disc, areaId) {
  const known = new Set(disc.floors.map((f) => f.id));
  const floorId = disc.areas[areaId]?.floor_id;
  return known.has(floorId) ? floorId : "";
}

/** Initial floor: the stored one if valid, else the first floor with an enabled room, else the first. */
export function initialFloor(disc, cfg, floors, stored) {
  if (floors.some((f) => f.id === stored)) return stored;
  const withRoom = floors.find((f) =>
    Object.keys(disc.areas).some((id) => floorOfArea(disc, id) === f.id && cfg.rooms[id]?.enabled),
  );
  return (withRoom || floors[0] || { id: "" }).id;
}

/** Rooms that have at least one light and one motion sensor and are not enabled yet. */
export function suggestRooms(disc, cfg) {
  return Object.keys(disc.areas).filter((id) => {
    const area = disc.areas[id];
    return !cfg.rooms[id]?.enabled && area.lights.length > 0 && area.motion.length > 0;
  });
}

/** Hints about a room configuration that probably does not do what the user expects (prepared rooms included). */
export function roomWarnings(id, cfg, disc, states) {
  const room = cfg.rooms[id];
  const area = disc.areas[id];
  if (!room || !area) return [];
  const warnings = [];
  const lights = effectiveEntities(room, area, "lights");
  const motion = effectiveEntities(room, area, "motion");
  const hasIncoming = cfg.edges.some((e) => e.to === id && e.enabled);

  if (!lights.length) warnings.push({ code: "noLights", params: {} });
  if (!motion.length && !hasIncoming) warnings.push({ code: "noMotion", params: {} });
  if (room.sun_off && room.use_lux && !room.lux_sensor && !area.lux.length) {
    warnings.push({ code: "sunOffNoLux", params: {} });
  }
  for (const entity of [...lights, ...motion]) {
    if (!states[entity]) warnings.push({ code: "unknownEntity", params: { entity } });
  }
  const starts = new Map();
  for (const d of room.mode === "own" ? room.daytimes : []) {
    if (d.mode !== "time") continue;
    starts.set(d.start, [...(starts.get(d.start) || []), d.name]);
  }
  for (const [start, names] of starts) {
    if (names.length > 1) warnings.push({ code: "sameStart", params: { start, names: names.join(", ") } });
  }
  return warnings;
}

/**
 * Check the whole configuration before saving.
 * Returns items {level: "error" | "warning", room, key, params, section}; errors must be fixed,
 * warnings may be ignored. `section` names the sidebar section that contains the field to fix.
 */
export function validateConfig(cfg, disc, states) {
  const items = [];
  const add = (level, room, key, params = {}, section = "") => items.push({ level, room, key, params, section });
  for (const [id, room] of Object.entries(cfg.rooms)) {
    const area = disc.areas[id];
    if (!room.enabled || !area) continue;
    for (const w of roomWarnings(id, cfg, disc, states)) {
      const section = { noLights: "entities", noMotion: "entities", sunOffNoLux: "lux", unknownEntity: "entities", sameStart: "daytimes" }[w.code] || "";
      add("warning", id, `warn_${w.code}`, w.params, section);
    }
    const hasLux = !!room.lux_sensor || area.lux.length > 0;
    if (room.daylight && !hasLux) add("error", id, "val_daylightNoLux", {}, "comfort");
    if (room.daylight && room.comp_lux_high <= room.comp_lux_low) add("error", id, "val_daylightRange", {}, "comfort");
    for (const hold of room.hold_entities) {
      if (!states[hold.entity_id]) add("warning", id, "warn_unknownEntity", { entity: hold.entity_id }, "hold");
    }
    for (const button of room.buttons) {
      if (!states[button.entity_id]) {
        add("warning", id, "warn_unknownEntity", { entity: button.entity_id }, "buttons");
      } else if (button.entity_id.startsWith("event.") && !button.short_event && !button.long_event) {
        add("error", id, "val_buttonNoEvent", { entity: button.entity_id }, "buttons");
      }
    }
    if (room.mode === "own" && effectiveEntities(room, area, "lights").length && room.daytimes.every((d) => !Object.values(d.lights).some((l) => l.change))) {
      add("warning", id, "val_noScene", {}, "daytimes");
    }
    const shortestWait = Math.min(...activeDaytimes(cfg, room).map((d) => d.wait));
    if (room.max_on > 0 && room.max_on < shortestWait) add("warning", id, "val_maxOnShort", {}, "hold");
    if (room.prewarn > 0 && room.prewarn_pct <= 0) add("error", id, "val_prewarnPct", {}, "comfort");
  }
  for (const edge of cfg.edges) {
    if (!edge.enabled) continue;
    const from = cfg.rooms[edge.from];
    const to = cfg.rooms[edge.to];
    if (from && to && (!from.enabled || !to.enabled)) {
      add("warning", edge.from, "val_edgeInactive", { from: edge.from, to: edge.to }, "relations");
    }
  }
  return items;
}

/** Parse an exported configuration; throws when it is not a RoomFlow Light configuration. */
export function parseImport(text) {
  const data = JSON.parse(text);
  if (!data || typeof data !== "object" || Array.isArray(data) || typeof data.rooms !== "object") {
    throw new Error("not a RoomFlow Light configuration");
  }
  return { settings: {}, edges: [], ...data };
}
