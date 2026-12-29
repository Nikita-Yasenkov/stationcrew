// Runs before the page is drawn, so the saved theme and chat list don't flash.
{
  const saved = (key) => { try { return JSON.parse(localStorage.getItem("stationcrew." + key)); } catch { return null; } };
  const theme = saved("theme");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.float = String(innerWidth < 1000);
  document.documentElement.dataset.list = saved("list") === false ? "closed" : "open";
}
