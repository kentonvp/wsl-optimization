import { getJSON } from "../api.js";
import { bar, countUp, el, percent, points, tierBadge } from "../ui.js";

const GENDERS = { M: "Men", W: "Women" };
const ROWS_SHOWN = 5;
const STAGGER_MS = 90;

export async function render(root, state, isCurrent) {
  root.append(el("p", { class: "muted pulse" }, "Finding the perfect team…"));
  const data = await getJSON("/api/perfect-team", { season: state.season, event: state.event, team: state.team });
  if (!isCurrent()) return;

  const total = el("span", { class: "sheet-total" }, "0.00");
  const parts = [teamSheet(data, total)];
  if (data.mine) parts.push(shortfallCard(data));
  parts.push(
    el("h3", { class: "section-title" }, "Every surfer, ranked within their tier"),
    el(
      "div",
      { class: "perfect-grid" },
      Object.entries(data.genders).map(([gender, tiers]) => genderCard(gender, tiers)),
    ),
  );
  if (data.teams.length) parts.push(leagueCard(data, state.team));
  root.replaceChildren(...parts);

  countUp(total, data.total, { duration: 900 });
  root.querySelectorAll(".sheet-row").forEach((row, i) => {
    row.style.animationDelay = `${i * STAGGER_MS}ms`;
  });
  requestAnimationFrame(() => {
    for (const fill of root.querySelectorAll(".pts-fill")) fill.style.width = fill.dataset.width;
  });
}

function teamSheet(data, total) {
  const status = data.heats_left
    ? `${data.heats_left} heats are still to surf, so this is the perfect team so far.`
    : "The event is complete.";
  const source =
    data.tier_source === "field.csv"
      ? "Tiers come from field.csv."
      : "Tiers are worked out from each surfer's ranking points before this event.";
  const worth = (surfer) => surfer.points * data.multiplier * (surfer.power ? data.power_weight : 1);
  const sides = Object.entries(data.genders).map(([gender, tiers]) => {
    const picks = tiers.flatMap((tier) => tier.surfers.filter((s) => s.perfect).map((s) => ({ ...s, tier: tier.tier })));
    const subtotal = picks.reduce((sum, s) => sum + worth(s), 0);
    return el(
      "div",
      { class: "sheet-side" },
      el("div", { class: "sheet-head" }, el("h3", {}, GENDERS[gender]), el("span", {}, `${points(subtotal)} pts`)),
      el(
        "div",
        { class: "sheet-cols" },
        el("span", {}, "Tier"),
        el("span", {}, "Surfer"),
        el("span", { class: "num" }, "Heat pts"),
        el("span", { class: "num" }, "Event pts"),
      ),
      picks.map((surfer) =>
        el(
          "div",
          { class: `sheet-row${surfer.power ? " power" : ""}` },
          tierBadge(surfer.tier, surfer.guessed),
          el(
            "span",
            { class: "who" },
            surfer.name,
            surfer.power ? el("span", { class: "power-tag" }, `★ Power ×${data.power_weight}`) : null,
            surfer.mine ? el("span", { class: "tag" }, "your pick") : null,
          ),
          el("span", { class: "num" }, points(surfer.points)),
          el("span", { class: "num strong" }, points(worth(surfer))),
        ),
      ),
    );
  });
  return el(
    "div",
    { class: "card" },
    el(
      "div",
      { class: "sheet-title" },
      el(
        "div",
        {},
        el("h2", {}, `Perfect team for ${data.event.name}`),
        el("p", { class: "note" }, `${status} Event points are heat points ×${data.multiplier}, and ×${data.power_weight} for the power surfer.`),
      ),
      el("div", { class: "sheet-total-wrap" }, total, el("div", { class: "muted" }, "event points")),
    ),
    el("div", { class: "sheet" }, sides),
    el("p", { class: "note" }, source),
    data.guessed.length
      ? el(
          "p",
          { class: "caution" },
          `${data.guessed.length} tiers are guesses, marked ?, because ranking points tie and the draw can't ` +
            `separate them: ${data.guessed.join(", ")}. ` +
            (data.guessed_picks.length
              ? `The perfect team relies on the guess for ${data.guessed_picks.join(", ")}. `
              : "None of them changes the perfect team. ") +
            "Add this event's field.csv for exact tiers.",
        )
      : null,
  );
}

function genderCard(gender, tiers) {
  const best = Math.max(...tiers.flatMap((t) => t.surfers.map((s) => s.points)), 1);
  return el(
    "div",
    { class: "card" },
    el("h2", {}, GENDERS[gender]),
    el("p", { class: "note", style: "margin:0 0 10px" }, "Highlighted: the perfect picks."),
    tiers.map((tier) => tierBlock(tier, best)),
  );
}

function tierBlock(tier, best) {
  const rows = tier.surfers.map((surfer, i) => surferRow(surfer, i + 1, best));
  const hidden = tier.surfers.map((s, i) => i >= ROWS_SHOWN && !s.perfect && !s.mine);
  rows.forEach((row, i) => row.classList.toggle("hidden", hidden[i]));
  const hiddenCount = hidden.filter(Boolean).length;
  const more = hiddenCount
    ? el("button", { class: "more", type: "button" }, `Show all ${tier.surfers.length}`)
    : null;
  more?.addEventListener("click", () => {
    rows.forEach((row) => row.classList.remove("hidden"));
    more.remove();
  });
  return el(
    "div",
    { class: "tier-block" },
    el("div", { class: "tier-head" }, tierBadge(tier.tier), `Tier ${tier.tier}`),
    rows,
    more,
  );
}

function surferRow(surfer, rank, best) {
  const tags = [];
  if (surfer.power) tags.push(el("span", { class: "star", title: "Perfect power surfer" }, "★"));
  if (surfer.mine) tags.push(el("span", { class: "tag" }, surfer.my_power ? "yours ★" : "yours"));
  return el(
    "div",
    { class: `pick-row${surfer.perfect ? " perfect" : ""}` },
    el("span", { class: "rank" }, rank),
    el("span", { class: "name" }, surfer.name, surfer.guessed ? " ?" : "", tags),
    el(
      "div",
      { class: "pts-track" },
      el("div", { class: "pts-fill", "data-width": `${(surfer.points / best) * 100}%` }),
    ),
    el("span", { class: "pts" }, points(surfer.points)),
  );
}

function shortfallCard(data) {
  const { team, points: scored, shortfalls } = data.mine;
  const rows = shortfalls.filter((row) => Math.abs(row.points_lost) >= 0.005);
  const worst = Math.max(...rows.map((row) => row.points_lost), 1);
  return el(
    "div",
    { class: "card" },
    el(
      "h2",
      {},
      `${team} scored ${points(scored)}, ${percent(scored / data.total)} of perfect: ${points(data.total - scored)} short`,
    ),
    el("p", { class: "note" }, "Points lost in each tier, and by the choice of power surfer."),
    el(
      "table",
      { class: "data" },
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          el("th", {}, "Where"),
          el("th", {}, "Picked"),
          el("th", {}, "Best"),
          el("th", { class: "num" }, "Points lost"),
          el("th", { style: "width:140px" }),
        ),
      ),
      el(
        "tbody",
        {},
        rows.map((row) =>
          el(
            "tr",
            {},
            el("td", {}, `${GENDERS[row.gender]} ${row.tier === "power" ? "power surfer" : `tier ${row.tier}`}`),
            el("td", {}, row.picked.join(", ") || "nobody"),
            el("td", {}, row.best.join(", ")),
            el("td", { class: "num" }, points(row.points_lost)),
            el(
              "td",
              {},
              el(
                "div",
                { class: "pts-track" },
                el("div", { class: "pts-fill lost", "data-width": `${(Math.max(0, row.points_lost) / worst) * 100}%` }),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

function leagueCard(data, myTeam) {
  return el(
    "div",
    { class: "card" },
    el("h2", {}, "Every team against the perfect team"),
    el(
      "table",
      { class: "data" },
      el(
        "thead",
        {},
        el("tr", {}, el("th", {}, "Team"), el("th", { class: "num" }, "Event points"), el("th", {}, "Share of perfect")),
      ),
      el(
        "tbody",
        {},
        data.teams.map((row) =>
          el(
            "tr",
            { class: row.team === myTeam ? "mine" : "" },
            el("td", {}, row.team),
            el("td", { class: "num" }, points(row.points)),
            el("td", {}, bar(row.share)),
          ),
        ),
      ),
    ),
  );
}
