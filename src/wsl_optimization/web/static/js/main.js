import { getJSON } from "./api.js";
import { el, errorCard } from "./ui.js";
import * as backtest from "./views/backtest.js";
import * as bestCase from "./views/bestcase.js";
import * as builder from "./views/builder.js";
import * as chances from "./views/chances.js";
import * as perfect from "./views/perfect.js";
import * as ratings from "./views/ratings.js";
import * as season from "./views/season.js";
import * as standings from "./views/standings.js";

const VIEWS = {
  standings,
  builder,
  chances,
  "best-case": bestCase,
  ratings,
  perfect,
  backtest,
  season,
};
const WAVES = {
  right: "rights",
  "mostly-right": "mostly rights",
  both: "lefts and rights",
  "mostly-left": "mostly lefts",
  left: "lefts",
};

const state = { meta: null, season: null, event: null, team: null, renderToken: 0 };
const seasonSelect = document.getElementById("season");
const eventSelect = document.getElementById("event");
const teamSelect = document.getElementById("team");
const view = document.getElementById("view");

state.eventInfo = () => state.meta.events.find((event) => event.id === state.event);

async function loadMeta(seasonId) {
  state.meta = await getJSON("/api/meta", { season: seasonId });
  state.season = state.meta.season;
  seasonSelect.replaceChildren(...state.meta.seasons.map((s) => el("option", { value: s }, s)));
  seasonSelect.value = state.season;

  const drawn = state.meta.events.filter((event) => event.drawn);
  eventSelect.replaceChildren(...drawn.map((event) => el("option", { value: event.id }, event.name)));
  const saved = localStorage.getItem("event");
  state.event = drawn.some((e) => e.id === saved) ? saved : state.meta.default_event;
  eventSelect.value = state.event;

  teamSelect.replaceChildren(...state.meta.teams.map((team) => el("option", { value: team }, team)));
  const savedTeam = localStorage.getItem("team");
  state.team = state.meta.teams.includes(savedTeam) ? savedTeam : state.meta.my_team || state.meta.teams[0];
  teamSelect.value = state.team;
  showEventMeta();
}

function showEventMeta() {
  const event = state.eventInfo();
  const parts = [];
  if (event?.wave) parts.push(WAVES[event.wave]);
  if (event && event.multiplier !== 1) parts.push(`points ×${event.multiplier}`);
  if (event) parts.push(event.complete ? "complete" : event.has_picks ? "in progress" : "upcoming");
  document.getElementById("event-meta").textContent = parts.join(" · ");
}

async function route() {
  const name = location.hash.slice(1) || "standings";
  const module = VIEWS[name] || standings;
  for (const link of document.querySelectorAll("#tabs a")) {
    link.classList.toggle("active", link.getAttribute("href") === `#${name}`);
  }
  const token = ++state.renderToken;
  const root = el("div");
  view.replaceChildren(root);
  try {
    await module.render(root, state, () => token === state.renderToken);
  } catch (error) {
    if (token === state.renderToken) root.replaceChildren(errorCard(error));
  }
}

seasonSelect.addEventListener("change", async () => {
  await loadMeta(seasonSelect.value);
  route();
});
eventSelect.addEventListener("change", () => {
  state.event = eventSelect.value;
  localStorage.setItem("event", state.event);
  showEventMeta();
  route();
});
teamSelect.addEventListener("change", () => {
  state.team = teamSelect.value;
  localStorage.setItem("team", state.team);
  route();
});
window.addEventListener("hashchange", route);

loadMeta()
  .then(route)
  .catch((error) => view.replaceChildren(errorCard(error)));
