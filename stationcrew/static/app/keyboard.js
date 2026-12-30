// The keyboard of a phone lies over the page instead of making it smaller, and an iPhone then moves the page out of sight.
// So the page takes exactly the part that is left, see [data-keys] in app.css.
export function fitKeyboard() {
  const view = window.visualViewport, root = document.documentElement;
  if (!view || !matchMedia("(pointer: coarse)").matches) return;
  const fit = () => {
    const open = view.scale < 1.05 && innerHeight - view.height > 120, was = "keys" in root.dataset;
    if (open) {
      root.dataset.keys = "yes";
      root.style.setProperty("--tall", `${view.height}px`);
      root.style.setProperty("--from", `${view.offsetTop}px`);
    } else if (was) {
      delete root.dataset.keys;
      scrollTo(0, 0);
    }
  };
  view.addEventListener("resize", fit);
  view.addEventListener("scroll", fit);
}
