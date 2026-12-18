import { getJSON } from "../api.js";
import { el, points } from "../ui.js";

export async function render(root, state) {
  const status = await getJSON("/api/status", { season: state.season, event: state.event });
  const share = status.heats_total ? status.heats_complete / status.heats_total : 0;
  const progressFill = el("div");
  requestAnimationFrame(() => (progressFill.style.width = `${share * 100}%`));

  let check = el("p", { class: "note" }, "No app_event_points.csv for this event, so the data isn't checked against the app.");
  if (status.app_check) {
    const { teams, mismatches } = status.app_check;
    check = mismatches.length
      ? el(
          "p",
          { class: "error" },
          `Event points differ from the app for ${mismatches.map((m) => `${m.team} (${points(m.computed)} vs ${points(m.shown)})`).join(", ")}`,
        )
      : el("p", { class: "note" }, `Event points match the app for all ${teams} teams.`);
  }

  root.append(
    el(
      "div",
      { class: "card" },
      el("h2", {}, `${status.event.name}: ${status.heats_complete} of ${status.heats_total} heats surfed`),
      el("div", { class: "progress" }, progressFill),
      check,
    ),
    el(
      "div",
      { class: "card" },
      el("h2", {}, "Standings"),
      el(
        "table",
        { class: "data" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            el("th", {}, "#"),
            el("th", {}, "Team"),
            el("th", { class: "num" }, "Before event"),
            el("th", { class: "num" }, "This event"),
            el("th", { class: "num" }, "Total"),
          ),
        ),
        el(
          "tbody",
          {},
          status.standings.map((row, i) =>
            el(
              "tr",
              { class: row.team === state.team ? "mine" : "" },
              el("td", {}, i + 1),
              el("td", {}, row.team),
              el("td", { class: "num" }, points(row.before)),
              el("td", { class: "num" }, points(row.event)),
              el("td", { class: "num" }, points(row.total)),
            ),
          ),
        ),
      ),
    ),
  );
}
