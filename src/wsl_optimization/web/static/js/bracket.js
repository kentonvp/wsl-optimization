import { el, percent, shortHeat, sleep, tierBadge } from "./ui.js";

const CARD_WIDTH = 200;
const COLUMN_GAP = 46;
const LABEL_SPACE = 26;
const SLOT_HEIGHT = 28;
const HEAD_HEIGHT = 22;
const ROW_GAP = 16;

/**
 * Draw one gender's bracket into `container` and return controls for highlighting paths and replaying results.
 * `data` is the gender block from /api/bracket; `surfers` the surfer map from the same response.
 */
export function renderBracket(container, data, surfers, options = {}) {
  const { onlyPending = false, picked = new Set(), onToggle = null, multiplier = 1 } = options;
  const heats = data.heats.filter((heat) => !onlyPending || !heat.complete);
  const byId = new Map(heats.map((heat) => [heat.id, heat]));
  const feedsOf = (heat) => heat.slots.map((slot) => slot.feed).filter((feed) => feed && byId.has(feed));

  const fedSomewhere = new Set(heats.flatMap(feedsOf));
  const rows = new Map();
  let nextLeaf = 0;
  function place(heat) {
    if (rows.has(heat.id)) return rows.get(heat.id);
    const feeders = feedsOf(heat);
    const row = feeders.length
      ? (() => {
          const feederRows = feeders.map((id) => place(byId.get(id)));
          return (Math.min(...feederRows) + Math.max(...feederRows)) / 2;
        })()
      : nextLeaf++;
    rows.set(heat.id, row);
    return row;
  }
  heats.filter((heat) => !fedSomewhere.has(heat.id)).forEach(place);
  heats.forEach(place);

  const rounds = data.rounds.filter((round) => heats.some((heat) => heat.round === round));
  const maxSlots = Math.max(2, ...heats.map((heat) => heat.slots.length));
  const cardHeight = HEAD_HEIGHT + maxSlots * SLOT_HEIGHT + 8;
  const rowHeight = cardHeight + ROW_GAP;
  const width = rounds.length * (CARD_WIDTH + COLUMN_GAP);
  const height = LABEL_SPACE + Math.max(1, nextLeaf) * rowHeight;

  const root = el("div", { class: "bracket", style: `width:${width}px;height:${height}px` });
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "links");
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  root.append(svg);
  rounds.forEach((round, i) =>
    root.append(el("div", { class: "round-label", style: `left:${i * (CARD_WIDTH + COLUMN_GAP)}px` }, round)),
  );

  const position = (heat) => ({
    x: rounds.indexOf(heat.round) * (CARD_WIDTH + COLUMN_GAP),
    y: LABEL_SPACE + rows.get(heat.id) * rowHeight,
  });
  const links = [];
  for (const heat of heats) {
    for (const feeder of feedsOf(heat)) {
      const from = position(byId.get(feeder));
      const to = position(heat);
      const x1 = from.x + CARD_WIDTH;
      const y1 = from.y + cardHeight / 2;
      const x2 = to.x;
      const y2 = to.y + cardHeight / 2;
      const mid = x1 + COLUMN_GAP / 2;
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", `M${x1},${y1} H${mid} V${y2} H${x2}`);
      svg.append(path);
      links.push({ from: feeder, to: heat.id, path });
    }
  }

  const cards = new Map();
  for (const heat of heats) {
    const { x, y } = position(heat);
    const card = el("div", { class: "heat", style: `left:${x}px;top:${y}px;min-height:${cardHeight}px` });
    card.dataset.heat = heat.id;
    fillCard(card, heat, surfers, { picked, onToggle, multiplier, hover });
    root.append(card);
    cards.set(heat.id, card);
  }

  container.replaceChildren(el("div", { class: "bracket-scroll" }, root));

  function hover(surfer) {
    if (!surfer) return clear();
    const info = surfers[surfer];
    const path = new Set(Object.keys(info?.heats || {}));
    for (const heat of heats) {
      if (heat.slots.some((slot) => slot.surfer === surfer)) path.add(heat.id);
    }
    for (const [id, card] of cards) {
      card.classList.toggle("lit", path.has(id));
      card.classList.toggle("dim", !path.has(id));
      card.querySelector(".reach")?.remove();
      const reach = info?.heats?.[id];
      if (reach) {
        card
          .querySelector(".heat-head")
          .append(el("span", { class: "reach", title: "Chance to surf this heat" }, percent(reach[0])));
      }
    }
    for (const link of links) link.path.classList.toggle("lit", path.has(link.from) && path.has(link.to));
  }

  function clear() {
    for (const card of cards.values()) {
      card.classList.remove("lit", "dim");
      card.querySelector(".reach")?.remove();
    }
    for (const link of links) link.path.classList.remove("lit");
  }

  /** Reveal one simulated run heat by heat, winners first, with scores counting up. */
  async function playSample(sampleHeats, delay = 420) {
    for (const result of sampleHeats) {
      const card = cards.get(result.id);
      if (!card) continue;
      card.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
      card.classList.add("playing");
      const head = card.querySelector(".heat-head");
      card.replaceChildren(head);
      result.finish.forEach((surfer, i) => {
        const score = el("span", { class: "score" }, "0.00");
        const slot = el(
          "div",
          { class: `slot reveal ${i === 0 ? "winner" : "loser"}` },
          tierBadge(surfers[surfer]?.tier, surfers[surfer]?.tier_guessed),
          el("span", { class: "name" }, surfers[surfer]?.name || surfer),
          score,
        );
        card.append(slot);
        animateScore(score, result.scores[i], delay);
      });
      await sleep(delay);
      card.classList.remove("playing");
    }
  }

  return { hover, clear, playSample };
}

function fillCard(card, heat, surfers, { picked, onToggle, multiplier, hover }) {
  card.append(
    el(
      "div",
      { class: "heat-head" },
      el("span", {}, shortHeat(heat.id)),
      heat.complete ? el("span", {}, "final") : el("span", {}, ""),
    ),
  );
  heat.slots.forEach((slot) => {
    if (!slot.surfer) {
      card.append(el("div", { class: "slot" }, el("span", { class: "from" }, candidatesText(heat, slot, surfers))));
      return;
    }
    const info = surfers[slot.surfer] || {};
    const classes = ["slot"];
    if (heat.complete) classes.push(heat.winner === slot.surfer ? "winner" : "loser");
    const pickable = onToggle && info.tier && !slot.feed;
    if (pickable) classes.push("pickable");
    if (picked.has(slot.surfer)) classes.push("picked");
    const stat = heat.complete
      ? el("span", { class: "score" }, slot.score?.toFixed(2) ?? "")
      : el(
          "span",
          { class: "stat", title: "Expected fantasy points this event · chance to win the event" },
          `${Math.round(info.expected * multiplier)} · ${percent(info.win_event)}`,
        );
    const row = el(
      "div",
      {
        class: classes.join(" "),
        title: pickable ? "Click to add to or remove from your team" : null,
        onclick: pickable ? () => onToggle(slot.surfer) : null,
        onmouseenter: () => hover(slot.surfer),
        onmouseleave: () => hover(null),
      },
      tierBadge(info.tier, info.tier_guessed),
      el("span", { class: "name" }, info.name || slot.surfer),
      stat,
    );
    card.append(row);
  });
}

function candidatesText(heat, slot, surfers) {
  const candidates = Object.entries(surfers)
    .filter(([, info]) => info.heats?.[heat.id] && info.heats?.[slot.feed])
    .map(([id, info]) => ({ id, name: info.name.split(" ").slice(-1)[0], p: info.heats[heat.id][0] }))
    .sort((a, b) => b.p - a.p)
    .slice(0, 2);
  const from = `${slot.source.split(":")[0]} of ${shortHeat(slot.feed)}`;
  if (!candidates.length) return from;
  return `${from}: ${candidates.map((c) => `${c.name} ${percent(c.p)}`).join(", ")}`;
}

function animateScore(node, target, duration) {
  const began = performance.now();
  function frame(now) {
    const t = Math.min(1, (now - began) / duration);
    node.textContent = (target * (1 - (1 - t) ** 3)).toFixed(2);
    if (t < 1) requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}
