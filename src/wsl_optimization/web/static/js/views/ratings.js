import { getJSON } from "../api.js";
import { bar, el } from "../ui.js";

export async function render(root, state, isCurrent) {
  const genderSelect = el(
    "select",
    {},
    el("option", { value: "" }, "Men and women"),
    el("option", { value: "M" }, "Men"),
    el("option", { value: "W" }, "Women"),
  );
  const allBox = el("input", { type: "checkbox" });
  const results = el("div", { class: "card" });
  root.append(
    el(
      "div",
      { class: "controls" },
      el("label", {}, "Show", genderSelect),
      el("label", { class: "check" }, allBox, "Include surfers no longer in this event"),
    ),
    results,
  );

  let rows = [];
  async function load() {
    const data = await getJSON("/api/ratings", { season: state.season, event: state.event, all_surfers: allBox.checked });
    if (!isCurrent()) return;
    rows = data.surfers;
    draw();
  }

  function signed(x) {
    return `${x >= 0 ? "+" : ""}${x.toFixed(2)}`;
  }

  function draw() {
    const shown = rows.filter((row) => !genderSelect.value || row.gender === genderSelect.value);
    results.replaceChildren(
      el("h2", {}, "Surfer ratings"),
      el(
        "p",
        { class: "note" },
        "Points above the field's average heat score: form from heat results, plus your adjustments.",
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
            el("th", {}, "Surfer"),
            el("th", { class: "num" }, "Form"),
            el("th", { class: "num" }, "Adjust"),
            el("th", { class: "num" }, "Total"),
            el("th", {}, "Beats an average surfer"),
          ),
        ),
        el(
          "tbody",
          {},
          shown.map((row) =>
            el(
              "tr",
              {},
              el("td", {}, row.name),
              el("td", { class: "num" }, signed(row.form)),
              el("td", { class: "num" }, signed(row.adjust)),
              el("td", { class: "num" }, signed(row.total)),
              el("td", {}, row.beats_average === null ? "–" : bar(row.beats_average)),
            ),
          ),
        ),
      ),
    );
  }

  genderSelect.addEventListener("change", draw);
  allBox.addEventListener("change", load);
  await load();
}
