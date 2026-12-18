import { getJSON, postJSON, stream } from "../api.js";
import { renderBracket } from "../bracket.js";
import { RING_LENGTH, bar, countUp, el, ordinal, percent, points, ringSvg, setBar, tierBadge, toast } from "../ui.js";

const GENDERS = { M: "Men", W: "Women" };

export async function render(root, state, isCurrent) {
  const perTier = state.meta.picks_per_tier;
  const event = state.eventInfo();
  const storageKey = `lineup:${state.season}:${state.event}`;
  const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
  const team = { picked: saved?.picked || { M: [], W: [] }, power: saved?.power || { M: null, W: null } };
  let gender = "M";
  let prelock = event.has_picks;
  let data = null;
  let bracketControls = null;
  let lastEvaluation = null;
  let evaluateTimer = null;

  const prelockBox = el("input", { type: "checkbox", checked: prelock });
  const genderTabs = el("div", { class: "gender-tabs" });
  const bracketBox = el("div", {}, el("p", { class: "muted" }, "Simulating the event…"));
  const fieldBox = el("div");
  const panel = el("div", { class: "card sticky" });

  root.append(
    el(
      "div",
      { class: "controls" },
      el(
        "label",
        { class: "check", title: "Remove results so the bracket looks as it did when teams locked" },
        prelockBox,
        "Show the draw as it was before teams locked",
      ),
    ),
    el(
      "div",
      { class: "split" },
      el(
        "div",
        {},
        el(
          "div",
          { class: "card" },
          el("h2", {}, "Bracket"),
          genderTabs,
          el(
            "div",
            { class: "legend" },
            "Click a surfer to pick them. Hover to see their path and their chance of reaching each heat.",
            el("span", {}, "Numbers: expected fantasy points · chance to win the event."),
          ),
          bracketBox,
        ),
        el("div", { class: "card" }, el("h2", {}, "Field"), fieldBox),
      ),
      panel,
    ),
  );

  prelockBox.addEventListener("change", () => {
    prelock = prelockBox.checked;
    load();
  });

  async function load() {
    bracketBox.replaceChildren(el("p", { class: "muted pulse" }, "Simulating the event…"));
    data = await getJSON("/api/bracket", { season: state.season, event: state.event, prelock });
    if (!isCurrent()) return;
    for (const g of Object.keys(team.picked)) {
      team.picked[g] = team.picked[g].filter((s) => data.surfers[s]?.tier);
      if (!team.picked[g].includes(team.power[g])) team.power[g] = team.picked[g][0] || null;
    }
    drawAll();
    scheduleEvaluate();
  }

  function drawAll() {
    genderTabs.replaceChildren(
      ...Object.keys(data.genders).map((g) =>
        el(
          "button",
          {
            class: g === gender ? "active" : "",
            onclick: () => {
              gender = g;
              drawAll();
            },
          },
          GENDERS[g] || g,
        ),
      ),
    );
    bracketControls = renderBracket(bracketBox, data.genders[gender], data.surfers, {
      picked: new Set([...team.picked.M, ...team.picked.W]),
      onToggle: toggle,
      multiplier: data.event.multiplier,
    });
    drawField();
    drawPanel();
  }

  function tiersFor(g) {
    return [...new Set(Object.values(data.surfers).filter((s) => s.gender === g && s.tier).map((s) => s.tier))].sort();
  }

  function toggle(surfer) {
    const info = data.surfers[surfer];
    const picks = team.picked[info.gender];
    if (picks.includes(surfer)) {
      team.picked[info.gender] = picks.filter((s) => s !== surfer);
      if (team.power[info.gender] === surfer) team.power[info.gender] = team.picked[info.gender][0] || null;
    } else {
      const inTier = picks.filter((s) => data.surfers[s].tier === info.tier).length;
      if (inTier >= perTier) {
        toast(`Tier ${info.tier} ${GENDERS[info.gender].toLowerCase()} is full: remove someone first`);
        return;
      }
      picks.push(surfer);
      if (!team.power[info.gender]) team.power[info.gender] = surfer;
    }
    changed();
  }

  function changed() {
    localStorage.setItem(storageKey, JSON.stringify(team));
    drawAll();
    scheduleEvaluate();
  }

  function setLineup(lineup) {
    for (const [g, surfers] of Object.entries(lineup.surfers)) {
      team.picked[g] = surfers.map((s) => s.id);
      team.power[g] = surfers.find((s) => s.power)?.id || null;
    }
    changed();
  }

  function drawField() {
    const rows = Object.entries(data.surfers)
      .filter(([, s]) => s.gender === gender && s.tier)
      .sort(([, a], [, b]) => a.tier.localeCompare(b.tier) || b.expected - a.expected);
    fieldBox.replaceChildren(
      el(
        "table",
        { class: "data" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            el("th", {}, "Tier"),
            el("th", {}, "Surfer"),
            el("th", {}, "Enters"),
            el("th", { class: "num" }, "Expected pts"),
            el("th", {}, "Win the event"),
            el("th", { class: "num" }, "Rating"),
            el("th", {}, ""),
          ),
        ),
        el(
          "tbody",
          {},
          rows.map(([id, s]) =>
            el(
              "tr",
              {},
              el("td", {}, tierBadge(s.tier, s.tier_guessed)),
              el("td", {}, s.name),
              el("td", {}, s.entry_round ? `${s.entry_round}${s.byes.length ? ` (${s.byes.length} bye${s.byes.length > 1 ? "s" : ""})` : ""}` : "–"),
              el("td", { class: "num" }, points(s.expected * data.event.multiplier, 1)),
              el("td", {}, bar(s.win_event)),
              el("td", { class: "num" }, `${s.rating >= 0 ? "+" : ""}${s.rating.toFixed(2)}`),
              el(
                "td",
                {},
                el(
                  "button",
                  { class: team.picked[s.gender].includes(id) ? "primary" : "ghost", onclick: () => toggle(id) },
                  team.picked[s.gender].includes(id) ? "Picked" : "Pick",
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  const hero = el("div", { class: "hero" }, "0.00");
  const chanceBars = [1, 2, 3].map((p) => ({ place: p, cell: bar(0) }));
  const issues = el("ul", { class: "issues" });
  const assumption = el("p", { class: "note" });
  const searchStatus = el("div");

  function drawPanel() {
    const sections = Object.keys(data.genders).map((g) =>
      el(
        "div",
        {},
        el("h2", { style: "margin-top:14px" }, GENDERS[g]),
        tiersFor(g).map((tier) => {
          const picks = team.picked[g].filter((s) => data.surfers[s].tier === tier);
          return Array.from({ length: perTier }, (_, i) => {
            const surfer = picks[i];
            if (!surfer) {
              return el(
                "div",
                { class: "team-tier" },
                tierBadge(tier),
                el("div", { class: "pick muted" }, `Pick a Tier ${tier} ${GENDERS[g].toLowerCase().replace(/s$/, "")}`),
              );
            }
            const info = data.surfers[surfer];
            const isPower = team.power[g] === surfer;
            return el(
              "div",
              { class: "team-tier" },
              tierBadge(tier),
              el(
                "div",
                { class: "pick filled" },
                el(
                  "button",
                  {
                    class: `power-toggle ${isPower ? "on" : ""}`,
                    title: isPower ? "Power surfer (double points)" : "Make power surfer",
                    onclick: () => {
                      team.power[g] = surfer;
                      changed();
                    },
                  },
                  "★",
                ),
                el("span", { class: "grow" }, info.name),
                el("span", { class: "stat" }, points(info.expected * data.event.multiplier * (isPower ? 2 : 1), 1)),
                el("button", { class: "remove", title: "Remove", onclick: () => toggle(surfer) }, "×"),
              ),
            );
          });
        }),
      ),
    );
    panel.replaceChildren(
      el("h2", {}, `${state.team}'s team`),
      el("div", { class: "muted" }, "Expected event points"),
      hero,
      el(
        "table",
        { class: "data", style: "margin-top:8px" },
        el(
          "tbody",
          {},
          chanceBars.map(({ place, cell }) =>
            el("tr", {}, el("td", {}, `${ordinal(place)}${place > 1 ? " or better" : ""}`), el("td", {}, cell)),
          ),
        ),
      ),
      issues,
      assumption,
      ...sections,
      el(
        "div",
        { class: "controls", style: "margin-top:14px" },
        el(
          "button",
          { onclick: () => lastEvaluation && setLineup(lastEvaluation.recommended) },
          "Most expected points",
        ),
        el("button", { class: "primary", onclick: searchBestChance }, "Find best chance to win"),
        el(
          "button",
          {
            class: "ghost",
            onclick: () => {
              team.picked = { M: [], W: [] };
              team.power = { M: null, W: null };
              changed();
            },
          },
          "Clear",
        ),
      ),
      searchStatus,
    );
  }

  function scheduleEvaluate() {
    clearTimeout(evaluateTimer);
    evaluateTimer = setTimeout(evaluate, 200);
  }

  async function evaluate() {
    issues.replaceChildren(el("li", { class: "muted pulse", style: "list-style:none" }, "Updating…"));
    const result = await postJSON("/api/lineup/evaluate", {
      season: state.season,
      event: state.event,
      prelock,
      team: state.team,
      lineup: team.picked,
      power: team.power,
    });
    if (!isCurrent()) return;
    lastEvaluation = result;
    countUp(hero, result.expected_points);
    for (const { place, cell } of chanceBars) setBar(cell, result.chances ? result.chances[place] : 0);
    issues.replaceChildren(...result.issues.map((issue) => el("li", {}, issue)));
    assumption.textContent = result.chances_note
      ? result.chances_note
      : result.unknown_rivals.length
        ? "Chances assume rivals without known picks take the most-expected-points lineup."
        : "Chances assume rivals repeat their latest picks.";
  }

  async function searchBestChance() {
    const fill = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    const ring = ringSvg(fill);
    const label = el("span", { class: "pulse" }, "Searching for the lineup that wins most often…");
    searchStatus.replaceChildren(el("div", { class: "ring-wrap", style: "margin-top:10px" }, ring, label));
    try {
      await stream(
        "/api/stream/pick",
        { season: state.season, event: state.event, prelock, team: state.team, place: 1 },
        (message) => {
          if (message.type === "solve") {
            fill.style.strokeDashoffset = String(RING_LENGTH * (1 - Math.min(1, message.elapsed / message.limit)));
            label.textContent = `Searching… ${Math.round(message.elapsed)}s of ${message.limit}s`;
          }
          if (message.type === "done") {
            setLineup(message.lineup);
            searchStatus.replaceChildren(
              el(
                "p",
                { class: "note" },
                `Best lineup found wins ${percent(message.chance)} of simulations${message.optimal ? "" : " (search stopped at the time limit)"}.`,
              ),
            );
          }
        },
      );
    } catch (error) {
      searchStatus.replaceChildren(el("p", { class: "error" }, error.message));
    }
  }

  await load();
}
