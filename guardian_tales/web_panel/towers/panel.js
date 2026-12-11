import { $, feedback, setArtwork } from "/panel.js";

function towerPath() { return $("tower").value === "normal" ? "/towers" : "/towers/" + $("tower").value; }
const types = {elite: "Elite", boss: "Boss", puzzle: "Puzzle", battle: "Battle", run: "Run", battlepuzzle: "Battle & puzzle"};
let data, selected;
let busy = false;

function art(row) {
  const tower = $("tower").value;
  if (tower.startsWith("hero/")) return "/heroes/sprites/" + $("tower").selectedOptions[0].dataset.sprite + ".png";
  if (tower.startsWith("horizon/")) return "/elements/" + tower.split("/")[1] + ".png";
  return towerPath() + "/" + (Object.hasOwn(types, row.kind) ? row.kind : "stage") + ".png";
}

function choose(row) {
  if (!row || busy) return;
  $("scope-floor").checked = true;
  selected = row;
  feedback("");
  render();
}

function step(offset) {
  if (selected) choose(data.floors[data.floors.indexOf(selected) + offset]);
}

function roomImage(kind) {
  if (kind === "elite") return "puzzle";
  if (kind === "boss" || kind === "start" || kind === "end") return kind;
  return ["puzzle", "run", "battlepuzzle"].includes(kind) ? "puzzle" : "battle";
}

function rewardIcon(drop) {
  const icon = document.createElement("img");
  icon.alt = "";
  const directory = drop.itemType === "costume" ? "/heroes/sprites/" : "/towers/rewards/";
  setArtwork(icon, drop.sprite ? directory + encodeURIComponent(drop.sprite) + ".png" : "");
  return icon;
}

function roomNode(index, center) {
  const row = data.floors[index];
  const kind = row?.kind || (index < 0 ? "start" : "end");
  const section = document.createElement("div");
  section.className = "room";
  section.style.setProperty("--offset", index - center);
  section.style.zIndex = 5 - (index - center);
  const scene = document.createElement("img");
  scene.alt = "";
  scene.draggable = false;
  setArtwork(scene, towerPath() + "/room_" + roomImage(kind) + ".png");
  section.append(scene);
  if (!row) return section;
  const target = document.createElement("button");
  target.type = "button";
  target.className = "room-target";
  target.setAttribute("aria-label", "Floor " + row.floor + ", " + (types[row.kind] || "Stage") +
    ", level " + row.level + (row.custom ? ", customized" : ""));
  target.setAttribute("aria-pressed", index === center);
  target.tabIndex = index === center ? 0 : -1;
  target.disabled = busy;
  target.onclick = () => {
    choose(row);
    $("board").focus({preventScroll: true});
  };
  const plaque = document.createElement("b");
  plaque.className = "number-plaque";
  plaque.textContent = row.floor;
  target.append(plaque);
  const drop = row.rewards?.[0];
  if (drop) {
    const reward = document.createElement("span");
    reward.className = "reward";
    const quantity = "×" + drop.amount.toLocaleString("en-US");
    reward.append(rewardIcon(drop), quantity);
    reward.title = drop.name + " " + quantity;
    target.setAttribute("aria-label", target.getAttribute("aria-label") + ", " + reward.title);
    target.append(reward);
  }
  section.append(target);
  return section;
}

function renderMap() {
  const center = data.floors.indexOf(selected);
  const sections = [];
  for (let i = Math.max(-1, center - 2); i <= Math.min(data.floors.length, center + 2); i++) {
    sections.push(roomNode(i, center));
  }
  $("rooms").replaceChildren(...sections);
  $("jump").value = String(selected.id);
  $("jump").disabled = busy;
  $("previous").disabled = busy || center === 0;
  $("next").disabled = busy || center === data.floors.length - 1;
  $("position").textContent = "Floor " + selected.floor + " of " + data.floors.at(-1).floor;
}

function checkLevel() {
  const field = $("level");
  const all = $("scope-all").checked;
  const target = all ? "all " + data.floors.length + " floors" : "floor " + selected.floor;
  const value = field.valueAsNumber;
  const valid = field.validity.valid;
  const same = all ? data.floors.every(row => row.level === value) : selected.level === value;
  $("apply").disabled = busy || !valid || same;
  $("apply").textContent = valid ? "Set " + target + " to Lv. " + value : "Set enemy level";
  $("restore").disabled = busy || !(all ? data.floors.some(row => row.custom) : selected.custom);
  $("restore").textContent = all ? "Restore each floor’s original level" :
    "Restore floor " + selected.floor + " to Lv. " + selected.original;
  const hint = !valid ? "Enter a whole number from 1 to " + data.maxLevel + "." :
    same ? (all ? "All floors are" : "This floor is") + " already at this level." : "";
  $("level-hint").textContent = hint;
  $("level-hint").hidden = !hint;
}

function levelRange(rows, key) {
  const values = rows.map(row => row[key]);
  const low = Math.min(...values), high = Math.max(...values);
  return low === high ? String(low) : low + "–" + high;
}

function render() {
  renderMap();
  const all = $("scope-all").checked;
  const rows = all ? data.floors : [selected];
  const count = data.floors.filter(row => row.custom).length;
  $("summary").textContent = data.floors.length + " floors · " + count + " customized";
  $("scope-floor-label").textContent = "Floor " + selected.floor;
  $("scope-all-label").textContent = "All " + data.floors.length + " floors";
  $("kind").textContent = all ? $("tower").selectedOptions[0].textContent : types[selected.kind] || "Stage";
  $("selected-floor").textContent = all ? "All " + data.floors.length + " floors" : "Floor " + selected.floor;
  setArtwork($("marker"), all ? null : art(selected));
  $("rewards").hidden = all;
  $("rewards").replaceChildren(...(selected.rewards || []).map(drop => {
    const item = document.createElement("li");
    item.append(rewardIcon(drop), drop.name + " ×" + drop.amount.toLocaleString("en-US"));
    return item;
  }));
  $("original").textContent = levelRange(rows, "original");
  $("current").textContent = levelRange(rows, "level");
  $("bounds").textContent = "1–" + data.maxLevel;
  $("level").max = data.maxLevel;
  $("level").value = rows.every(row => row.level === selected.level) ? selected.level : "";
  $("controls").disabled = busy;
  checkLevel();
}

async function refresh(message = "", warning = false) {
  busy = true;
  $("tower").disabled = true;
  $("retry").hidden = true;
  try {
    const response = await fetch("/api" + towerPath(), {cache: "no-store"});
    const latest = await response.json();
    if (!response.ok) throw new Error(latest.error || "Could not load floors.");
    data = latest;
    const value = $("tower").value;
    const heroes = $("hero-towers");
    heroes.replaceChildren(...(data.heroTowers || []).map(hero => {
      const option = new Option(hero.name, "hero/" + hero.id);
      option.dataset.sprite = hero.sprite;
      option.dataset.theme = hero.theme;
      return option;
    }));
    heroes.hidden = !heroes.children.length;
    $("tower").value = value;
    $("jump").replaceChildren(...data.floors.map(row => new Option(
      "Floor " + row.floor + (row.custom ? " · Lv. " + row.level : ""), row.id)));
    selected = data.floors.find(row => row.id === selected?.id) ||
      data.floors.find(row => row.custom) || data.floors[0];
    busy = false;
    render();
    $("tower-layout").hidden = false;
    feedback(message, warning);
  } catch (error) {
    busy = true;
    if (selected) render();
    else $("summary").textContent = "Floors unavailable";
    feedback([message, error.message].filter(Boolean).join(" "), true);
    $("retry").hidden = false;
  } finally {
    $("tower").disabled = false;
  }
}

async function save(change) {
  if (busy || !selected) return;
  busy = true;
  $("tower").disabled = true;
  const body = {stage: $("scope-all").checked ? "all" : selected.id, revision: data.revision, ...change};
  $("controls").disabled = true;
  renderMap();
  try {
    const response = await fetch("/api" + towerPath(), {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
    });
    if (!response.ok) {
      const result = await response.json();
      await refresh(result.error || "Could not save this floor.", true);
      return;
    }
    const scope = body.stage === "all" ? "All " + data.floors.length + " floors in " + $("tower").selectedOptions[0].textContent : "Floor " + selected.floor;
    const message = change.restore ? scope + " restored." : scope + " set to level " + change.level + ".";
    await refresh(message + " Reopen Guardian Tales to load the changes.");
  } catch (error) {
    await refresh(error.message, true);
  }
}

$("editor").onsubmit = event => {
  event.preventDefault();
  if (!$("apply").disabled) save({level: $("level").valueAsNumber});
};
$("restore").onclick = () => save({restore: true});
$("scope").onchange = () => {
  feedback("");
  render();
};
$("tower").onchange = () => {
  $("scope-floor").checked = true;
  selected = null;
  data = null;
  $("tower-layout").hidden = true;
  const page = $("tower").closest("main");
  page.dataset.tower = $("tower").value;
  page.dataset.heroTheme = $("tower").selectedOptions[0].dataset.theme || "";
  if (page.dataset.heroTheme) page.style.setProperty("--hero-scenery", 'url("' + towerPath() + '/scenery.png")');
  if (page.dataset.tower.startsWith("horizon/")) {
    page.style.setProperty("--horizon-spire", 'url("' + towerPath() + '/bg2.png")');
    page.style.setProperty("--horizon-scenery", 'url("' + towerPath() + '/bg1.png")');
  }
  $("summary").textContent = "Loading floors…";
  feedback("");
  refresh();
};
$("retry").onclick = () => refresh();
$("level").oninput = checkLevel;
$("jump").onchange = () => choose(data.floors.find(row => row.id === Number($("jump").value)));
$("previous").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("board").onkeydown = event => {
  const direction = {ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1}[event.key];
  if (!direction) return;
  event.preventDefault();
  step(direction);
  $("board").focus({preventScroll: true});
};

let drag;
$("board").onpointerdown = event => {
  if (event.isPrimary && event.button === 0) drag = {x: event.clientX, id: event.pointerId};
};
$("board").onpointermove = event => {
  if (drag?.id === event.pointerId && Math.abs(event.clientX - drag.x) > 12) {
    $("board").setPointerCapture(event.pointerId);
  }
};
$("board").onpointercancel = () => { drag = null; };
$("board").onpointerup = event => {
  if (drag?.id !== event.pointerId) return;
  const delta = event.clientX - drag.x;
  drag = null;
  if (Math.abs(delta) > 32) step(delta < 0 ? 1 : -1);
};
refresh();
