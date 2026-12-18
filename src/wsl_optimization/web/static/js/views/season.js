import { getJSON } from "../api.js";
import { bar, el, points } from "../ui.js";

export async function render(root, state, isCurrent) {
  const optimise = el("input", { type: "checkbox", checked: true });
  const results = el("div", { class: "card" }, el("p", { class: "muted pulse" }, "Simulating the rest of the season…"));
  root.append(
    el(
      "div",
      { class: "controls" },
      el("label", { class: "check" }, optimise, `${state.team} picks the most-expected-points lineup in later events`),
    ),
    results,
  );

  async function load() {
    results.replaceChildren(el("p", { class: "muted pulse" }, "Simulating the rest of the season…"));
    const data = await getJSON("/api/season-forecast", {
      season: state.season,
      event: state.event,
      team: optimise.checked ? state.team : "",
    });
    if (!isCurrent()) return;
    results.replaceChildren(
      el("h2", {}, "End of season"),
      el(
        "p",
        { class: "note" },
        data.draws.length
          ? `Includes ${data.draws.length} later events; rivals repeat their latest picks.`
          : "No later events: this is the final standings forecast.",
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
            el("th", { class: "num" }, "Expected"),
            el("th", {}, "1st"),
            el("th", {}, "2nd"),
            el("th", {}, "3rd"),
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
              el("td", { class: "num" }, points(row.expected)),
              row.places.map((p) => el("td", {}, bar(p))),
            ),
          ),
        ),
      ),
    );
  }

  optimise.addEventListener("change", load);
  await load();
}
