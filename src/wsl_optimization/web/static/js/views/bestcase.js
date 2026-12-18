import { getJSON } from "../api.js";
import { el, ordinal, points, shortHeat, verdict } from "../ui.js";

export async function render(root, state, isCurrent) {
  const placeSelect = el(
    "select",
    {},
    [1, 2, 3].map((p) => el("option", { value: p }, ordinal(p))),
  );
  const capInput = el("input", { type: "number", min: "1", max: "20", step: "0.5", value: "20", style: "width:80px" });
  const runButton = el("button", { class: "primary" }, "Recalculate");
  const results = el("div");
  root.append(
    el(
      "div",
      { class: "controls" },
      el("label", {}, "Target place", placeSelect),
      el("label", {}, "Highest heat score", capInput),
      runButton,
    ),
    results,
  );

  async function run() {
    results.replaceChildren(el("p", { class: "muted pulse" }, "Solving for each team…"));
    const data = await getJSON("/api/best-case", {
      season: state.season,
      event: state.event,
      place: placeSelect.value,
      team: state.team,
      max_heat_score: capInput.value,
    });
    if (!isCurrent()) return;
    const target = ordinal(data.place);
    const summary = el(
      "div",
      { class: "card" },
      el("h2", {}, `Can each team still finish ${target}?`),
      el(
        "p",
        { class: "note" },
        `Best case is the lead over the closest team it must beat, with every remaining heat going its way and no heat above ${data.max_heat_score}.`,
      ),
      el(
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
            el("th", { class: "num" }, "Best case"),
            el("th", {}, "Verdict"),
          ),
        ),
        el(
          "tbody",
          {},
          data.rows.map((row) =>
            el(
              "tr",
              { class: row.team === state.team ? "mine" : "" },
              el("td", {}, row.team),
              el("td", { class: "num" }, points(row.current)),
              el("td", { class: "num" }, `${row.margin >= 0 ? "+" : ""}${points(row.margin)}`),
              el("td", {}, verdict(row.verdict)),
            ),
          ),
        ),
      ),
    );
    const parts = [summary];
    if (data.scenario) {
      parts.push(
        el(
          "div",
          { class: "card" },
          el("h2", {}, `${state.team}'s best case (margin ${data.scenario.margin >= 0 ? "+" : ""}${points(data.scenario.margin)})`),
          el(
            "p",
            { class: "note" },
            "Heats that don't change the result get arbitrary scores, such as 0.00 against 0.00.",
          ),
          el(
            "table",
            { class: "data" },
            el(
              "tbody",
              {},
              data.scenario.heats.map((heat) =>
                el(
                  "tr",
                  {},
                  el("td", { style: "width:90px" }, shortHeat(heat.id)),
                  el("td", {}, heat.finish.map((f, i) => `${i === 0 ? "" : " beats "}${f.name} ${points(f.score)}`).join("")),
                ),
              ),
            ),
          ),
          el("h2", { style: "margin-top:14px" }, "Final standings in this scenario"),
          el(
            "table",
            { class: "data" },
            el(
              "tbody",
              {},
              data.scenario.totals.map((row, i) =>
                el(
                  "tr",
                  { class: row.team === state.team ? "mine" : "" },
                  el("td", {}, i + 1),
                  el("td", {}, row.team),
                  el("td", { class: "num" }, points(row.total)),
                ),
              ),
            ),
          ),
        ),
      );
    }
    results.replaceChildren(...parts);
  }

  runButton.addEventListener("click", () => run().catch((error) => results.replaceChildren(el("p", { class: "error" }, error.message))));
  await run();
}
