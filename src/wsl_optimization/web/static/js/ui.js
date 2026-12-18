export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "style") node.setAttribute("style", value);
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function percent(p) {
  if (p === null || p === undefined) return "–";
  if (p > 0 && p < 0.0005) return "<0.1%";
  if (p > 0.9995 && p < 1) return ">99.9%";
  return `${(p * 100).toFixed(1)}%`;
}

export function points(x, digits = 2) {
  return Number(x).toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function ordinal(n) {
  const suffix = n % 100 >= 11 && n % 100 <= 13 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th";
  return `${n}${suffix}`;
}

export function tierBadge(tier, guessed = false) {
  if (!tier) return el("span", { class: "badge", title: "Not in the field" }, "–");
  const title = guessed ? `Tier ${tier}, a guess: ranking points tie at the tier boundary` : `Tier ${tier}`;
  return el("span", { class: `badge tier-${tier}`, title }, guessed ? `${tier}?` : tier);
}

/** A labelled horizontal bar for a probability; the fill animates when `setBar` updates it. */
export function bar(p = 0) {
  const fill = el("div", { class: "bar-fill" });
  const value = el("span", { class: "bar-value" }, percent(p));
  const cell = el("div", { class: "bar-cell", title: percent(p) }, el("div", { class: "bar-track" }, fill), value);
  requestAnimationFrame(() => setBar(cell, p));
  return cell;
}

export function setBar(cell, p) {
  cell.querySelector(".bar-fill").style.width = `${Math.max(0, Math.min(1, p)) * 100}%`;
  cell.querySelector(".bar-value").textContent = percent(p);
  cell.title = percent(p);
}

/** Animate a number in `node` from its current value up (or down) to `target`. */
export function countUp(node, target, { digits = 2, duration = 700, format = (x) => points(x, digits) } = {}) {
  const start = Number(node.dataset.value || 0);
  const began = performance.now();
  node.dataset.value = String(target);
  function frame(now) {
    const t = Math.min(1, (now - began) / duration);
    const eased = 1 - (1 - t) ** 3;
    node.textContent = format(start + (target - start) * eased);
    if (t < 1) requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

export function verdict(kind) {
  return el("span", { class: `verdict ${kind.replace(/ /g, "-")}` }, el("span", { class: "dot" }), kind);
}

let toastTimer;
export function toast(message) {
  const node = document.getElementById("toast");
  node.textContent = message;
  node.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 2600);
}

export function errorCard(error) {
  return el("div", { class: "card" }, el("p", { class: "error" }, error.message || String(error)));
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function shortHeat(id) {
  return id.replace(/^[MW]-/, "").replace(/-H/, " H");
}

export const RING_LENGTH = 2 * Math.PI * 26;

/** A circular progress ring; set `fill.style.strokeDashoffset` to move it. */
export function ringSvg(fill) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "ring");
  svg.setAttribute("viewBox", "0 0 64 64");
  const track = document.createElementNS(ns, "circle");
  for (const circle of [track, fill]) {
    circle.setAttribute("cx", "32");
    circle.setAttribute("cy", "32");
    circle.setAttribute("r", "26");
  }
  track.setAttribute("class", "track");
  fill.setAttribute("class", "fill");
  fill.setAttribute("transform", "rotate(-90 32 32)");
  fill.style.strokeDasharray = String(RING_LENGTH);
  fill.style.strokeDashoffset = String(RING_LENGTH);
  svg.append(track, fill);
  return svg;
}
