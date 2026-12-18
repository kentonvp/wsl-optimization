import { getJSON, stream } from "../api.js";
import { renderBracket } from "../bracket.js";
import { bar, countUp, el, ordinal, percent, points, setBar, shortHeat } from "../ui.js";

const GENDERS = { M: "Men", W: "Women" };

export async function render(root, state, isCurrent) {
  const placeSelect = el(
    "select",
    {},
    [1, 2, 3].map((p) => el("option", { value: p }, `${ordinal(p)}${p > 1 ? " or better" : ""}`)),
  );
  const simsSelect = el(
    "select",
    {},
    [20000, 40000, 100000].map((n) => el("option", { value: n, selected: n === 40000 }, n.toLocaleString())),
  );
  const coinFlip = el("input", { type: "checkbox" });
  const runButton = el("button", { class: "primary" }, "Run simulation");
  const progressFill = el("div");
  const progressText = el("p", { class: "note" }, "");
  const samples = el("div");
  const table = el("div");
  const impacts = el("div");

  root.append(
    el(
      "div",
      { class: "controls" },
      el("label", {}, `Target for ${state.team}`, placeSelect),
      el("label", {}, "Simulations", simsSelect),
      el("label", { class: "check" }, coinFlip, "Ignore ratings (every heat a coin flip)"),
      runButton,
    ),
    el(
      "div",
      { class: "card" },
      el("h2", {}, "One simulated finish"),
      el("p", { class: "note" }, "A single random run of the heats still to surf, replayed heat by heat."),
      samples,
    ),
    el(
      "div",
      { class: "card" },
      el("h2", {}, "Chance of each finish"),
      el("div", { class: "progress" }, progressFill),
      progressText,
      table,
    ),
    impacts,
  );

  const bracketData = await getJSON("/api/bracket", { season: state.season, event: state.event, sims: 2000 });
  if (!isCurrent()) return;

  async function run() {
    runButton.disabled = true;
    impacts.replaceChildren();
    progressFill.style.width = "0";
    const brackets = Object.entries(bracketData.genders)
      .filter(([, g]) => g.heats.some((heat) => !heat.complete))
      .map(([gender, g]) => {
        const box = el("div");
        samples.append(el("h2", { style: "margin-top:8px" }, GENDERS[gender] || gender), box);
        return renderBracket(box, g, bracketData.surfers, {
          onlyPending: true,
          multiplier: bracketData.event.multiplier,
        });
      });
    if (!brackets.length) samples.append(el("p", { class: "muted" }, "Every heat has been surfed."));

    const rows = new Map();
    const place = Number(placeSelect.value);
    try {
      await stream(
        "/api/stream/simulate",
        {
          season: state.season,
          event: state.event,
          team: state.team,
          place,
          sims: simsSelect.value,
          coin_flip: coinFlip.checked,
        },
        (message) => {
          if (message.type === "start") table.replaceChildren(placeTable(message, rows, state.team));
          if (message.type === "sample") {
            (async () => {
              for (const controls of brackets) await controls.playSample(message.heats);
            })();
          }
          if (message.type === "progress") {
            progressFill.style.width = `${(message.done / message.total) * 100}%`;
            progressText.textContent = `${message.done.toLocaleString()} of ${message.total.toLocaleString()} simulations`;
            for (const [team, row] of rows) {
              message.places[team].forEach((p, i) => setBar(row.bars[i], p));
              setBar(row.top, message.places[team].reduce((a, b) => a + b, 0));
              countUp(row.expected, message.expected[team], { duration: 300 });
            }
          }
          if (message.type === "done" && message.impacts) {
            impacts.replaceChildren(impactCard(message, state.team, place));
          }
        },
      );
    } finally {
      runButton.disabled = false;
    }
  }

  runButton.addEventListener("click", () => {
    samples.replaceChildren();
    run().catch((error) => progressText.replaceChildren(el("span", { class: "error" }, error.message)));
  });
  runButton.click();
}

function placeTable(start, rows, myTeam) {
  const teams = [...start.teams].sort((a, b) => start.current[b] - start.current[a]);
  return el(
    "table",
    { class: "data" },
    el(
      "thead",
      {},
      el(
        "tr",
        {},
        el("th", {}, "Team"),
        el("th", { class: "num" }, "Now"),
        el("th", { class: "num" }, "Expected"),
        el("th", {}, "1st"),
        el("th", {}, "2nd"),
        el("th", {}, "3rd"),
        el("th", {}, "Top 3"),
      ),
    ),
    el(
      "tbody",
      {},
      teams.map((team) => {
        const expected = el("td", { class: "num" }, points(start.current[team]));
        expected.dataset.value = String(start.current[team]);
        const row = { bars: [bar(0), bar(0), bar(0)], top: bar(0), expected };
        rows.set(team, row);
        return el(
          "tr",
          { class: team === myTeam ? "mine" : "" },
          el("td", {}, team),
          el("td", { class: "num" }, points(start.current[team])),
          expected,
          row.bars.map((b) => el("td", {}, b)),
          el("td", {}, row.top),
        );
      }),
    ),
  );
}

function impactCard(done, team, place) {
  const target = place === 1 ? "1st" : `${ordinal(place)} or better`;
  const decisive = done.impacts.filter((impact) => impact.swing >= 0.0005);
  return el(
    "div",
    { class: "card" },
    el("h2", {}, `${team} finishes ${target} in ${percent(done.team_chance)} of simulations`),
    el(
      "p",
      { class: "note" },
      decisive.length
        ? "The heats whose winner changes that chance most, and the chance given each winner."
        : "No remaining heat changes that chance.",
    ),
    decisive.map((impact) =>
      el(
        "div",
        { style: "margin-top:12px" },
        el("strong", {}, shortHeat(impact.heat)),
        el("span", { class: "muted" }, `  swing ${percent(impact.swing)}`),
        el(
          "table",
          { class: "data" },
          el(
            "tbody",
            {},
            impact.outcomes.map((o) =>
              el(
                "tr",
                {},
                el("td", { style: "width:40%" }, `${o.name} wins (${percent(o.win_share)})`),
                el("td", {}, bar(o.chance)),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}
