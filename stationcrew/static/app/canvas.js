// Where panes are on the canvas, and following the pointer while something is dragged there.
// A pane that was put somewhere has a box: {x, y, w, h, z}, in pixels from the canvas's top left corner. z says which one is in front.
// Either every pane has a box, or none has: then they fill the work side by themselves.
export const GAP = 8, LEAST = { w: 280, h: 160 };
const SNAP = 8, EDGE = 28;

export const isFree = (panes) => panes.some((pane) => pane.box);
export const front = (panes) => Math.max(0, ...panes.map((pane) => pane.box?.z || 0));
const between = (value, least, most) => Math.max(least, Math.min(value, most));
const shared = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

// The part of the canvas that is on screen. Something can be opened while it is hidden, and is then placed as if it had its last size.
let last = { w: 800, h: 600 };
export function visible(node) {
  if (node.clientWidth && node.clientHeight) last = { w: node.clientWidth, h: node.clientHeight };
  return { x: Math.round(node.scrollLeft), y: Math.round(node.scrollTop), ...last };
}
// Scrolls just enough to show a pane, and its top left corner if it is too large.
export function reveal(node, { x, y, w, h }) {
  const to = (now, size, start, long) => start < now ? start - GAP : start + long > now + size ? Math.min(start - GAP, start + long + GAP - size) : now;
  node.scrollTo(to(node.scrollLeft, node.clientWidth, x, w), to(node.scrollTop, node.clientHeight, y, h));
}
export function pointOn(node, e) {
  const at = node.getBoundingClientRect();
  return { x: Math.round(e.clientX - at.left + node.scrollLeft), y: Math.round(e.clientY - at.top + node.scrollTop) };
}
export const usual = (view) => ({ w: Math.round(between(view.w * .6, Math.min(360, view.w - 2 * GAP), 900)), h: Math.round(between(view.h * .6, Math.min(240, view.h - 2 * GAP), 700)) });

// A tab that becomes a pane at this point. It gets smaller near the edge, so that all of it is on screen.
export function landAt(point, view) {
  const most = usual(view), least = { w: Math.min(360, most.w), h: Math.min(240, most.h) }, right = view.x + view.w - GAP, low = view.y + view.h - GAP;
  const x = between(point.x - 40, view.x + GAP, right - least.w), y = between(point.y - 19, view.y + GAP, low - least.h);
  return { x, y, w: Math.min(most.w, right - x), h: Math.min(most.h, low - y) };
}
// The place on screen where a new pane covers the least of the others. covers: how much of it that is, from 0 to 1.
export function freeSpot(boxes, view) {
  const size = usual(view), step = 24;
  let best = null;
  for (let y = view.y + GAP; y <= view.y + view.h - GAP - size.h; y += step) {
    for (let x = view.x + GAP; x <= view.x + view.w - GAP - size.w; x += step) {
      const box = { x, y, ...size }, covers = boxes.reduce((sum, other) => sum + shared(box, other), 0) / (size.w * size.h);
      if (!best || covers < best.covers - .001) best = { box, covers };
    }
  }
  return best || { box: { x: view.x + GAP, y: view.y + GAP, ...size }, covers: 1 };
}
// What is left of a pane that filled its place, once a card is put on top of it: the largest side that is still useful.
export function makeRoom(box, card) {
  if (!shared(box, card)) return box;
  const right = box.x + box.w, low = box.y + box.h, over = card.x + card.w + GAP, under = card.y + card.h + GAP;
  const sides = [{ ...box, w: card.x - GAP - box.x }, { ...box, x: over, w: right - over }, { ...box, h: card.y - GAP - box.y }, { ...box, y: under, h: low - under }];
  return sides.filter((side) => side.w >= LEAST.w && side.h >= LEAST.h).sort((a, b) => b.w * b.h - a.w * a.h)[0] || box;
}

/* ---------- edges that meet ---------- */
// Near the edge of another pane, or of the screen, the edge goes exactly there.
const near = (value, lines) => lines.filter((line) => Math.abs(line - value) <= SNAP).sort((a, b) => Math.abs(a - value) - Math.abs(b - value))[0] ?? value;
export function moveTo(box, others, view) {
  const lines = (at, long, size) => [view[at] + GAP, view[at] + view[long] - GAP - size, ...others.flatMap((other) => [other[at], other[at] + other[long] - size, other[at] + other[long] + GAP, other[at] - GAP - size])];
  return { ...box, x: Math.max(GAP, near(box.x, lines("x", "w", box.w))), y: Math.max(GAP, near(box.y, lines("y", "h", box.h))) };
}
// sides: the edges that move, such as "se" for the right and the lower one. by: how far.
export function resizeBy(box, sides, by, others, view) {
  const got = { ...box };
  for (const [at, long, first, last] of [["x", "w", "w", "e"], ["y", "h", "n", "s"]]) {
    const start = box[at], end = start + box[long], least = LEAST[long];
    if (sides.includes(last)) got[long] = Math.max(least, near(end + by[at], [view[at] + view[long] - GAP, ...others.flatMap((other) => [other[at] + other[long], other[at] - GAP])]) - start);
    else if (sides.includes(first)) { got[at] = between(near(start + by[at], [view[at] + GAP, ...others.flatMap((other) => [other[at], other[at] + other[long] + GAP])]), GAP, end - least); got[long] = end - got[at]; }
  }
  return got;
}

/* ---------- dragging ---------- */
export const outside = (e) => e.clientX < 0 || e.clientY < 0 || e.clientX > innerWidth || e.clientY > innerHeight;
// Follows the pointer from a press until it is let go. Nothing starts before it has moved a little, and Escape gives up.
// least: how far, in pixels. scroller() is what scrolls along when the pointer is near its edge, if anything does.
export function follow(e, node, { start, move, drop, end, scroller, least = 8 }) {
  const from = [e.clientX, e.clientY];
  let on = false, last = e, frame = 0;
  function along() {
    frame = requestAnimationFrame(along);
    const box = scroller();
    if (!box || outside(last)) return;
    const at = box.getBoundingClientRect(), before = [box.scrollLeft, box.scrollTop], step = (value, low, high) => value < low + EDGE ? -12 : value > high - EDGE ? 12 : 0;
    box.scrollBy(step(last.clientX, at.left, at.right), step(last.clientY, at.top, at.bottom));
    if (box.scrollLeft !== before[0] || box.scrollTop !== before[1]) move(last);
  }
  function moved(m) {
    if (m.pointerId !== e.pointerId) return;
    last = m;
    if (!on) {
      if (Math.hypot(m.clientX - from[0], m.clientY - from[1]) < least) return;
      on = true;
      node.setPointerCapture(e.pointerId);
      start?.();
      if (scroller) frame = requestAnimationFrame(along);
    }
    move(m);
  }
  function finish(kept) {
    for (const [name, run] of all) removeEventListener(name, run);
    removeEventListener("keydown", stop, true);
    cancelAnimationFrame(frame);
    if (on) end?.(kept);
  }
  function up(m) {
    if (m.pointerId !== e.pointerId) return;
    if (on) addEventListener("click", (c) => { c.preventDefault(); c.stopPropagation(); }, { capture: true, once: true, signal: AbortSignal.timeout(50) });   // dragging isn't pressing
    finish(on);
    if (on) drop?.(m);
  }
  const all = [["pointermove", moved], ["pointerup", up], ["pointercancel", (m) => { if (m.pointerId === e.pointerId) finish(false); }]];
  const stop = (k) => { if (on && k.key === "Escape") { k.preventDefault(); k.stopPropagation(); finish(false); } };
  for (const [name, run] of all) addEventListener(name, run);
  addEventListener("keydown", stop, true);
}
