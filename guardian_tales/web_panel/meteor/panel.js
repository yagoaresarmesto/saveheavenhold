import { $, feedback, setArtwork } from "/panel.js";

const endpoint = "/api/meteor";
const shortDate = new Intl.DateTimeFormat("en", {month: "short", day: "numeric", timeZone: "UTC"});
const longDate = new Intl.DateTimeFormat("en", {dateStyle: "long", timeZone: "UTC"});
const localTime = new Intl.DateTimeFormat("en", {dateStyle: "medium", timeStyle: "short"});
let state, selectedId;

function showSeason(row) {
  selectedId = row?.id;
  $("season-title").textContent = row ? "Season " + row.id : "Season details";
  $("meteor-date").textContent = row ? "Original start · " + longDate.format(new Date(row.date)) : "";
  const missions = row?.missions || [];
  $("mission-section").hidden = !missions.length;
  $("meteor-missions").replaceChildren(...missions.map(mission => {
    const item = document.createElement("li");
    const names = {
      GuildAttendance: mission.target === 1 ? "Check in at the guild" : "Check in at the guild " + mission.target + " times",
      ReceiveGift: mission.target === 1 ? "Receive a gift" : "Receive " + mission.target + " gifts",
      UseStamina: "Spend " + mission.target + " stamina"
    };
    const reward = document.createElement("span");
    reward.className = "mission-picks";
    const icon = document.createElement("img");
    icon.alt = "";
    setArtwork(icon, "/meteor/pickaxe.png");
    reward.append(icon, "×" + mission.picks);
    const unit = mission.picks === 1 ? "pickaxe" : "pickaxes";
    reward.title = mission.picks + " " + unit;
    const label = document.createElement("span");
    label.className = "sr";
    label.textContent = " " + unit;
    reward.append(label);
    item.append(names[mission.type] || mission.type + " ×" + mission.target, reward);
    return item;
  }));
  $("meteor-activate").disabled = !row;
  const action = row?.id === state.active ? "Renew season " : "Activate season ";
  $("meteor-activate").textContent = row ? action + row.id + " for 7 days" : "Activate for 7 days";
}

function showYear(year, preferred) {
  const rows = state.seasons.filter(row => row.date.startsWith(year + "-"));
  const selected = rows.find(row => row.id === preferred) || rows[0];
  const list = $("meteor-season");
  list.querySelectorAll(".season-row").forEach(row => row.remove());
  list.append(...rows.map(row => {
    const label = document.createElement("label");
    label.className = "season-row";
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "season";
    radio.value = String(row.id);
    radio.checked = row === selected;
    radio.onchange = () => { feedback(""); showSeason(row); };
    const body = document.createElement("span");
    const name = document.createElement("strong");
    name.textContent = "Season " + row.id;
    const date = document.createElement("time");
    date.dateTime = row.date;
    date.textContent = shortDate.format(new Date(row.date));
    body.append(name, date);
    label.append(radio, body);
    return label;
  }));
  showSeason(selected);
  const target = list.querySelector(":checked")?.parentElement;
  list.scrollTop = target ? target.offsetTop : 0;
}

async function load(preferred = selectedId) {
  $("meteor-controls").disabled = true;
  $("meteor-retry").hidden = true;
  try {
    const response = await fetch(endpoint, {cache: "no-store"});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Could not load Meteor seasons.");
    state = result;
    const years = [...new Set(state.seasons.map(row => row.date.slice(0, 4)))];
    const row = state.seasons.find(row => row.id === (preferred ?? state.active)) || state.seasons[0];
    const year = $("meteor-year");
    year.replaceChildren(...years.map(value => new Option(value, value)));
    if (row) year.value = row.date.slice(0, 4);
    showYear(year.value, row?.id);
    const range = years.length > 1 ? years.at(-1) + "–" + years[0] : years[0];
    $("meteor-summary").textContent = range ? state.seasons.length + " seasons · " + range : "No seasons available";
    $("meteor-status").textContent = state.active === null ? "Following the original schedule." :
      "Season " + state.active + (state.activeUntil ? " until " + localTime.format(new Date(state.activeUntil)) : " is active") + ".";
    $("meteor-restore").disabled = state.active === null;
    $("meteor-controls").disabled = !row;
  } catch (error) {
    $("meteor-summary").textContent = "Calendar unavailable";
    $("meteor-status").textContent = "Calendar status unavailable.";
    $("meteor-retry").hidden = false;
    throw error;
  }
}

async function save(season) {
  if ($("meteor-controls").disabled) return;
  $("meteor-controls").disabled = true;
  feedback("");
  let saved = false;
  try {
    const response = await fetch(endpoint, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({season, revision: state.revision})
    });
    if (!response.ok) {
      const result = await response.json();
      throw new Error(result.error || "Could not save the Meteor calendar.");
    }
    saved = true;
    await load();
    feedback((season === null ? "Original calendar restored." : "Season " + season + " activated for 7 days.") +
      " Fully close and reopen Guardian Tales.");
  } catch (error) {
    if (!saved) {
      try { await load(); } catch { /* The reload button remains available. */ }
    }
    feedback((saved ? "Calendar saved. " : "") + error.message, true);
  }
}

function reload() {
  feedback("");
  load().catch(error => feedback(error.message, true));
}
$("meteor-editor").onsubmit = event => {
  event.preventDefault();
  if (selectedId != null) save(selectedId);
};
$("meteor-year").onchange = () => { feedback(""); showYear($("meteor-year").value); };
$("meteor-restore").onclick = () => save(null);
$("meteor-retry").onclick = reload;
reload();
