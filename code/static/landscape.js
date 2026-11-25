// Adapted from the Lab 2 full-width panorama. Each menu advances by 28% of the viewport.
const field = document.querySelector(".landscape-field");
const panorama = field.querySelector("img");
const slot = Number(document.body.dataset.slot);
let previous = slot;
try {
  const key = "hotel-pan-" + document.body.dataset.role;
  previous = Number(sessionStorage.getItem(key) ?? slot);
  sessionStorage.setItem(key, String(slot));
} catch { /* Storage is optional. */ }

function sizeLandscape() {
  const w = field.clientWidth;
  const h = field.clientHeight;
  if (!w || !h) return;
  const step = Math.round(w * .28);
  const travel = (Number(document.body.dataset.pages) - 1) * step;
  const padding = 24;
  const ratio = 2172 / 724;
  const width = Math.max(h * ratio, w + travel + padding * 2);
  const height = width / ratio;
  const style = panorama.style;
  style.transition = "none";
  style.setProperty("--pan-width", width + "px");
  style.setProperty("--pan-height", height + "px");
  style.setProperty("--pan-left", (-padding - (width - w - travel - padding * 2) / 2) + "px");
  style.setProperty("--pan-top", (h - height) + "px");
  style.setProperty("--landscape-offset", (-previous * step) + "px");
  panorama.getBoundingClientRect();
  style.removeProperty("transition");
  style.setProperty("--landscape-offset", (-slot * step) + "px");
  previous = slot;
}
new ResizeObserver(sizeLandscape).observe(field);
