// Panes side by side, without space between them. Each has a tile: {x, y, w, h}, as parts of the work side, which is FULL wide and FULL high.
// Together the tiles always cover all of it. They are whole numbers, so edges that meet are exactly the same.
export const FULL = 12000, LOW = .35;   // LOW: how much of the height terminals get below the rest
const LONG = { x: "w", y: "h" }, across = (at) => at === "x" ? "y" : "x";
const SIDES = { left: ["x", 0], right: ["x", 1], above: ["y", 0], below: ["y", 1] };
const end = (tile, at) => tile[at] + tile[LONG[at]], middle = (tile, at) => tile[at] + tile[LONG[at]] / 2;
const shared = (a, b, at) => Math.max(0, Math.min(end(a, at), end(b, at)) - Math.max(a[at], b[at])), under = (a, b) => shared(a, b, "x") * shared(a, b, "y");
const span = (tile, at, from, to) => { tile[at] = from; tile[LONG[at]] = to - from; };
const tilesOf = (panes) => panes.map((pane) => pane.tile);

export const covers = (tiles) => tiles.every((tile) => tile && tile.x >= 0 && tile.y >= 0 && tile.w > 0 && tile.h > 0 && end(tile, "x") <= FULL && end(tile, "y") <= FULL)
  && tiles.reduce((sum, tile) => sum + tile.w * tile.h, 0) === FULL * FULL && tiles.every((tile, i) => tiles.every((other, j) => j <= i || !under(tile, other)));

// So many tiles in rows. Those in the last row share its width, so no place stays empty.
export function grid(columns, count) {
  const rows = Math.ceil(count / columns), line = (i, n) => Math.round(FULL * i / n);
  return Array.from({ length: count }, (_, i) => {
    const row = Math.floor(i / columns), many = row === rows - 1 ? count - row * columns : columns, tile = {};
    span(tile, "x", line(i % columns, many), line(i % columns + 1, many));
    span(tile, "y", line(row, rows), line(row + 1, rows));
    return tile;
  });
}
// The panes as they are read: row by row, from the left.
export function inOrder(panes, place = (pane) => pane.tile) {
  const left = [...panes].sort((a, b) => place(a).y - place(b).y), done = [];
  while (left.length) {
    const top = place(left[0]), row = left.filter((pane) => place(pane).y < top.y + top.h / 2);
    done.push(...row.sort((a, b) => place(a).x - place(b).x));
    for (const pane of row) left.splice(left.indexOf(pane), 1);
  }
  return done;
}
// Panes that don't cover everything get new tiles, such as those that were floating. Panes that do stay as they are.
export function tiled(panes) {
  if (panes.every((pane) => !pane.box) && covers(tilesOf(panes))) return panes;
  const done = panes.map(({ box, ...pane }) => pane), floated = panes.every((pane) => pane.box);
  const order = floated ? inOrder(panes, (pane) => pane.box).map((pane) => done[panes.indexOf(pane)]) : done;
  let tiles = grid(Math.ceil(Math.sqrt(done.length)), done.length);
  if (done.length === 2) {
    const [a, b] = panes.map((pane) => pane.box);
    if (!floated) { tiles = grid(1, 1); const low = {}; put(tiles, low, tiles[0], "below", LOW); tiles.push(low); }
    else if (Math.abs(middle(a, "y") - middle(b, "y")) > Math.abs(middle(a, "x") - middle(b, "x"))) tiles = grid(1, 2);
  }
  order.forEach((pane, i) => { pane.tile = tiles[i]; });
  return done;
}

/* ---------- one more, or one less ---------- */
// The tiles in one line with this one that are as long across it, and share() to make them equal.
function rowOf(tiles, tile, at) {
  const cross = across(at), all = tiles.filter((other) => other[cross] === tile[cross] && other[LONG[cross]] === tile[LONG[cross]]).sort((a, b) => a[at] - b[at]);
  let from = all.indexOf(tile), to = from;
  while (from && end(all[from - 1], at) === all[from][at]) from -= 1;
  while (to < all.length - 1 && end(all[to], at) === all[to + 1][at]) to += 1;
  return all.slice(from, to + 1);
}
const alike = (row, at) => { const sizes = row.map((tile) => tile[LONG[at]]); return Math.max(...sizes) - Math.min(...sizes) <= FULL / 100; };
function share(row, at, from, to) { row.forEach((tile, i) => span(tile, at, from + Math.round((to - from) * i / row.length), from + Math.round((to - from) * (i + 1) / row.length))); }

// Gives a new tile its place on this side of another one, or of everything when target is empty. Equal tiles in a row stay equal: from halves to thirds.
// part: how much of the target it takes.
export function put(tiles, made, target, side, part = 0) {
  const [at, after] = SIDES[side], cross = across(at);
  if (!target) {
    const size = Math.round(FULL / (new Set(tiles.map((tile) => tile[at])).size + 1)), rest = FULL - size, move = (value) => (after ? 0 : size) + Math.round(value * rest / FULL);
    for (const tile of tiles) span(tile, at, move(tile[at]), move(end(tile, at)));
    span(made, at, after ? rest : 0, after ? FULL : size);
    span(made, cross, 0, FULL);
    return;
  }
  span(made, cross, target[cross], end(target, cross));
  const row = rowOf(tiles, target, at), from = row[0][at], to = end(row.at(-1), at);
  if (!part && row.length > 1 && alike(row, at)) { row.splice(row.indexOf(target) + after, 0, made); share(row, at, from, to); return; }
  const start = target[at], stop = end(target, at), size = Math.round(target[LONG[at]] * (part || .5)), line = after ? stop - size : start + size;
  span(made, at, after ? line : start, after ? stop : line);
  span(target, at, after ? start : line, after ? line : stop);
}
// Those beside a tile that is gone take its place.
function close(tiles, gone) {
  const [row] = ["x", "y"].map((at) => ({ at, all: rowOf([...tiles, gone], gone, at) })).filter(({ at, all }) => all.length > 2 && alike(all, at)).sort((a, b) => b.all.length - a.all.length);
  if (row) { share(row.all.filter((tile) => tile !== gone), row.at, row.all[0][row.at], end(row.all.at(-1), row.at)); return; }
  const [side] = [["x", 0], ["x", 1], ["y", 0], ["y", 1]].map(([at, after]) => ({ at, after, next: tiles.filter((tile) => (after ? tile[at] === end(gone, at) : end(tile, at) === gone[at]) && shared(tile, gone, across(at))) }))
    .filter(({ at, next }) => next.length && next.every((tile) => shared(tile, gone, across(at)) === tile[LONG[across(at)]])).sort((a, b) => a.next.length - b.next.length);
  if (side) for (const tile of side.next) span(tile, side.at, side.after ? gone[side.at] : tile[side.at], side.after ? end(tile, side.at) : end(gone, side.at));
}
export function leaveOut(panes, gone) {
  const kept = panes.map((pane) => pane.tile ? { ...pane, tile: { ...pane.tile } } : pane);
  for (const pane of kept.filter(gone)) { kept.splice(kept.indexOf(pane), 1); if (pane.tile && kept.every((other) => other.tile)) close(tilesOf(kept), pane.tile); }
  return kept;
}
// A pane that is there already moves to another side. The others keep their order in the list, so none of them moves in the page.
export function moveBeside(panes, pane, target, side) {
  const rest = tilesOf(panes.filter((other) => other !== pane));
  close(rest, pane.tile);
  put(rest, pane.tile, target?.tile, side);
}
// A pane that comes back after it was away. was: where it was, {tile, all}. When the others are the same as then, everything is where it was.
export const placeNow = (panes, pane) => pane?.tile && { tile: pane.tile, all: panes.map(({ tabs, tile }) => ({ tabs, tile })) };
export function comeBack(panes, made, was) {
  const then = panes.map((pane) => was.all.find((old) => old.tabs.some((tab) => pane.tabs.includes(tab)))), tiles = [...then.map((old) => old?.tile), was.tile];
  made.tile = { ...was.tile };
  if (covers(tiles)) { panes.forEach((pane, i) => { pane.tile = { ...tiles[i] }; }); return; }
  const [near] = tilesOf(panes).sort((a, b) => under(b, was.tile) - under(a, was.tile)), off = (at) => (middle(was.tile, at) - middle(near, at)) / near[LONG[at]];
  put(tilesOf(panes), made.tile, near, Math.abs(off("x")) >= Math.abs(off("y")) ? off("x") < 0 ? "left" : "right" : off("y") < 0 ? "above" : "below");
}
// The one beside it on this side, or -1.
export function nextTo(tiles, i, side) {
  const [at, after] = SIDES[side], mine = tiles[i], beside = (tile) => (after ? tile[at] === end(mine, at) : end(tile, at) === mine[at]) ? shared(tile, mine, across(at)) : 0;
  const best = tiles.reduce((found, tile, j) => beside(tile) > beside(tiles[found]) ? j : found, 0);
  return beside(tiles[best]) ? best : -1;
}
export const fillsSide = (tile, side) => { const [at, after] = SIDES[side], cross = across(at); return tile[LONG[cross]] === FULL && (after ? end(tile, at) === FULL : !tile[at]); };

/* ---------- the lines between them ---------- */
// Every line that can be moved: {at, place, from, to, before, after}. at: "x" for one that stands. before and after: the numbers of the tiles on its two sides.
// All of a straight line moves at once. pieces: it is cut where tiles meet on both sides, so that a part can move by itself.
export function lines(tiles, pieces = false) {
  const found = [];
  for (const at of ["x", "y"]) {
    const cross = across(at);
    for (const place of [...new Set(tiles.map((tile) => tile[at]))].filter(Boolean).sort((a, b) => a - b)) {
      const beside = tiles.map((tile, i) => ({ tile, i })).filter(({ tile }) => tile[at] === place || end(tile, at) === place).sort((a, b) => a.tile[cross] - b.tile[cross]);
      let line = null;
      for (const { tile, i } of beside) {
        if (!line || (pieces ? tile[cross] >= line.to : tile[cross] > line.to)) found.push(line = { at, place, from: tile[cross], to: 0, before: [], after: [] });
        line.to = Math.max(line.to, end(tile, cross));
        line[tile[at] === place ? "after" : "before"].push(i);
      }
    }
  }
  return found;
}
// How far a line can go when no tile gets smaller than least. It can always stay where it is.
export const limits = (tiles, { at, place, before, after }, least) => [Math.min(place, Math.max(...before.map((i) => tiles[i][at] + least))), Math.max(place, Math.min(...after.map((i) => end(tiles[i], at) - least)))];
export function moveLine(tiles, { at, before, after }, place) {
  return tiles.map((tile, i) => { const next = { ...tile }; if (before.includes(i)) span(next, at, tile[at], place); else if (after.includes(i)) span(next, at, place, end(tile, at)); return next; });
}
