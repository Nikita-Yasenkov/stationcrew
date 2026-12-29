// Paths of files, and which folder of the project they are in.
// A tab names a file from the project's main folder, or by its full path when it is in another one.
import { leaf } from "./util.js";

const windows = (path) => /^(?:[A-Za-z]:|\\\\)/.test(path);
export const isFull = (path) => /^(?:[A-Za-z]:)?[\\/]/.test(path);
export function join(root, path) {
  if (!path || isFull(path)) return path || root;
  return windows(root) ? `${root.replace(/[\\/]+$/, "")}\\${path.replaceAll("/", "\\")}` : `${root.replace(/\/+$/, "")}/${path}`;
}
// The same for every way to write a file's path. Only Windows ignores case: on Linux, Web and web are two folders.
export function fileKey(root, path = "") {
  const full = join(root, path);
  return windows(full) ? full.replaceAll("\\", "/").toLowerCase() : full;
}
export const same = (a, b) => fileKey(a) === fileKey(b);

// folders: [{path, name, exists}], the main one first. Returns the folder a file is in and its path there. Outside of all of them, folder is null.
export function placeIn(folders, path) {
  const full = join(folders[0]?.path || "", path), key = fileKey(full);
  for (const folder of folders) {
    const base = folder.path.replace(/[\\/]+$/, ""), start = fileKey(base);
    if (key === start) return { folder, inner: "", full };
    if (key.startsWith(start + "/")) { const inner = full.slice(base.length + 1); return { folder, inner: windows(full) ? inner.replaceAll("\\", "/") : inner, full }; }
  }
  return { folder: null, inner: full, full };
}
export const tabPath = (folders, path) => { const { folder, inner, full } = placeIn(folders, path); return folder && folder === folders[0] ? inner : full; };

// What tells files with the same name apart: the folder of the project, the folder they are in, or all of it. Returns a Map with a text for each path that needs one.
export function apart(folders, paths) {
  const names = new Map(), out = new Map();
  for (const path of new Set(paths)) { const name = leaf(path).toLowerCase(); names.set(name, [...(names.get(name) || []), path]); }
  for (const twins of names.values()) {
    if (twins.length < 2) continue;
    const ways = twins.map((path) => {
      const { folder, inner } = placeIn(folders, path), dir = inner.slice(0, inner.length - leaf(inner).length).replace(/[\\/]+$/, ""), near = leaf(dir) || folder?.name || "/";
      return [folder?.name || near, near, [folder?.name, dir].filter(Boolean).join("/") || "/"];
    });
    const way = [0, 1].find((n) => new Set(ways.map((all) => all[n])).size === twins.length) ?? 2;
    twins.forEach((path, i) => out.set(path, ways[i][way]));
  }
  return out;
}
