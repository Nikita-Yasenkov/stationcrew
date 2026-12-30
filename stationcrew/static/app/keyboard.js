// The keyboard of a phone lies over the page instead of making it smaller, and an iPhone then moves the page out of sight.
// So the page takes exactly the part that is left, see [data-keys] and [data-moved] in app.css.
export function fitKeyboard() {
  const view = window.visualViewport, root = document.documentElement;
  if (!view || !matchMedia("(pointer: coarse)").matches) return;
  let timer = 0;
  function mark(name, on) { if (on) root.dataset[name] = "yes"; else delete root.dataset[name]; }
  function fit() {
    const still = view.scale < 1.05, open = still && innerHeight - view.height > 120;
    // From iOS 26 on, the page can stay moved after the keyboard has closed, and no event tells when. Then it follows, so that nothing is under the clock.
    const moved = still && !open && view.offsetTop >= 1;
    if (still && !open && (moved || scrollY)) scrollTo(0, 0);
    if (open || moved) root.style.setProperty("--from", `${view.offsetTop}px`);
    if (open) root.style.setProperty("--tall", `${view.height}px`);
    mark("keys", open);
    mark("moved", moved && view.offsetTop >= 1);   // unless that has helped already
  }
  // Closing the keyboard takes a moment.
  function look(left = 8) { clearTimeout(timer); fit(); if (left) timer = setTimeout(look, 150, left - 1); }
  view.addEventListener("resize", () => look());
  view.addEventListener("scroll", fit);
  addEventListener("scroll", fit);
  addEventListener("focusout", () => look());
  addEventListener("pageshow", () => look());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) look(); });
}
