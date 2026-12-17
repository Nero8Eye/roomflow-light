/* Geometry and automatic layout of the room graph (pure functions, no DOM). */

export const NODE_W = 172;
export const NODE_H = 66;
const COL_GAP = 90;
const ROW_GAP = 44;
const MAX_ISOLATED_PER_ROW = 4;

export const MIN_SCALE = 0.25;
export const MAX_SCALE = 2.5;

export function clampScale(scale) {
  return Math.max(MIN_SCALE, Math.min(MAX_SCALE, scale));
}

/** Point where the line from `center` towards `toward` leaves the node rectangle. */
export function clipToRect(center, toward, w = NODE_W, h = NODE_H) {
  const dx = toward.x - center.x;
  const dy = toward.y - center.y;
  if (dx === 0 && dy === 0) return { ...center };
  const scale = Math.min(
    dx === 0 ? Infinity : w / 2 / Math.abs(dx),
    dy === 0 ? Infinity : h / 2 / Math.abs(dy),
  );
  return { x: center.x + dx * scale, y: center.y + dy * scale };
}

/** Bounding box of rectangles {x, y, w, h}; null for an empty list. */
export function boundingBox(rects) {
  if (!rects.length) return null;
  const x1 = Math.min(...rects.map((r) => r.x));
  const y1 = Math.min(...rects.map((r) => r.y));
  const x2 = Math.max(...rects.map((r) => r.x + r.w));
  const y2 = Math.max(...rects.map((r) => r.y + r.h));
  return { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
}

/** View (top-left corner in world coordinates and scale) that shows `box` centred in the viewport. */
export function fitView(box, width, height, padding = 32, maxScale = 1.25) {
  if (!box || width <= 0 || height <= 0) return { x: 0, y: 0, scale: 1 };
  const scale = clampScale(
    Math.min(maxScale, (width - 2 * padding) / box.w, (height - 2 * padding) / box.h),
  );
  return {
    x: box.x + box.w / 2 - width / scale / 2,
    y: box.y + box.h / 2 - height / scale / 2,
    scale,
  };
}

/**
 * Arrange rooms in columns following the direction of their relations.
 *
 * Connected rooms are placed in layers from the room that only sends warm-ups towards the rooms
 * that receive them; rooms inside a layer are ordered to keep the arrows short. Separate groups
 * are stacked vertically and rooms without any relation form a grid below.
 * Returns {id: {x, y}} snapped to a 10 px grid.
 */
export function autoLayout(ids, edges) {
  const idSet = new Set(ids);
  const links = edges.filter((e) => idSet.has(e.from) && idSet.has(e.to) && e.from !== e.to);
  const neighbours = new Map(ids.map((id) => [id, new Set()]));
  const outgoing = new Map(ids.map((id) => [id, 0]));
  const incoming = new Map(ids.map((id) => [id, 0]));
  for (const { from, to } of links) {
    neighbours.get(from).add(to);
    neighbours.get(to).add(from);
    outgoing.set(from, outgoing.get(from) + 1);
    incoming.set(to, incoming.get(to) + 1);
  }

  const seen = new Set();
  const groups = [];
  const isolated = [];
  for (const start of ids) {
    if (seen.has(start)) continue;
    const members = [];
    const queue = [start];
    seen.add(start);
    while (queue.length) {
      const id = queue.shift();
      members.push(id);
      for (const next of neighbours.get(id)) {
        if (!seen.has(next)) {
          seen.add(next);
          queue.push(next);
        }
      }
    }
    if (members.length === 1) isolated.push(start);
    else groups.push(members);
  }

  const positions = {};
  const rowH = NODE_H + ROW_GAP;
  const colW = NODE_W + COL_GAP;
  let top = 0;

  for (const members of groups) {
    const root = [...members].sort(
      (a, b) =>
        (incoming.get(a) > 0) - (incoming.get(b) > 0) ||
        outgoing.get(b) - outgoing.get(a) ||
        neighbours.get(b).size - neighbours.get(a).size ||
        ids.indexOf(a) - ids.indexOf(b),
    )[0];

    const layerOf = new Map([[root, 0]]);
    const queue = [root];
    while (queue.length) {
      const id = queue.shift();
      for (const next of [...neighbours.get(id)].sort((a, b) => ids.indexOf(a) - ids.indexOf(b))) {
        if (!layerOf.has(next)) {
          layerOf.set(next, layerOf.get(id) + 1);
          queue.push(next);
        }
      }
    }

    const layers = [];
    for (const id of members) {
      const layer = layerOf.get(id);
      (layers[layer] = layers[layer] || []).push(id);
    }

    // Order each layer by the average position of its neighbours in the previous layer, then the next.
    const order = (layer, reference) => {
      const index = new Map(reference.map((id, i) => [id, i]));
      const score = (id) => {
        const hits = [...neighbours.get(id)].filter((n) => index.has(n)).map((n) => index.get(n));
        return hits.length ? hits.reduce((a, b) => a + b, 0) / hits.length : Infinity;
      };
      layer.sort((a, b) => score(a) - score(b) || ids.indexOf(a) - ids.indexOf(b));
    };
    for (let sweep = 0; sweep < 2; sweep++) {
      for (let i = 1; i < layers.length; i++) order(layers[i], layers[i - 1]);
      for (let i = layers.length - 2; i >= 0; i--) order(layers[i], layers[i + 1]);
    }

    const tallest = Math.max(...layers.map((l) => l.length));
    layers.forEach((layer, column) => {
      const offset = ((tallest - layer.length) * rowH) / 2;
      layer.forEach((id, row) => {
        positions[id] = { x: column * colW, y: top + offset + row * rowH };
      });
    });
    top += tallest * rowH + ROW_GAP;
  }

  if (isolated.length) {
    const perRow = Math.min(MAX_ISOLATED_PER_ROW, isolated.length);
    isolated.forEach((id, i) => {
      positions[id] = { x: (i % perRow) * colW, y: top + Math.floor(i / perRow) * rowH };
    });
  }

  for (const id of Object.keys(positions)) {
    positions[id] = {
      x: Math.round(positions[id].x / 10) * 10,
      y: Math.round(positions[id].y / 10) * 10,
    };
  }
  return positions;
}
