import { $, feedback, setArtwork } from "/panel.js";

const endpoint = "/api/towers";
const types = {boss: "Boss", puzzle: "Puzzle", battle: "Battle", run: "Run", battlepuzzle: "Battle & puzzle"};
let data, selected;
let busy = false;

function group(row) { return Math.floor((row.floor - 1) / 10); }
function art(row) { return "/towers/" + (Object.hasOwn(types, row.kind) ? row.kind : "stage") + ".png"; }

function button(text, pressed, action) {
  const node = document.createElement("button");
  node.type = "button";
  node.textContent = text;
  node.setAttribute("aria-pressed", String(pressed));
  node.disabled = busy;
  node.onclick = action;
  return node;
}

function choose(row) {
  selected = row;
  feedback("");
  render();
}

function checkLevel() {
  const field = $("level");
  $("apply").disabled = busy || !field.validity.valid || field.valueAsNumber === selected.level;
  $("restore").disabled = busy || !selected.custom;
}

function render() {
  const index = group(selected);
  const groups = new Map();
  for (const row of data.floors) {
    const key = group(row);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  $("ranges").replaceChildren(...Array.from(groups, ([key, rows]) =>
    button(rows[0].floor + "–" + rows.at(-1).floor, key === index, () => {
      choose(rows[0]);
      $("ranges").querySelector('[aria-pressed="true"]').focus();
    })));
  $("floors").replaceChildren(...groups.get(index).map(row => {
    const card = button("", selected.id === row.id, () => {
      choose(row);
      $("floors").querySelector('[aria-pressed="true"]').focus();
    });
    card.className = "floor" + (row.custom ? " custom" : "");
    const icon = document.createElement("img");
    icon.className = "floor-icon";
    icon.alt = "";
    setArtwork(icon, art(row));
    const label = document.createElement("strong");
    label.textContent = "Floor " + row.floor;
    const level = document.createElement("small");
    level.textContent = (row.custom ? "◆ " : "") + "Lv. " + row.level;
    card.setAttribute("aria-label", label.textContent + ", " + (types[row.kind] || "Stage") +
      ", level " + row.level + (row.custom ? ", customized" : ""));
    card.append(icon, label, level);
    return card;
  }));
  const count = data.floors.filter(row => row.custom).length;
  $("summary").textContent = data.floors.length + " floors · " + count + " customized";
  $("kind").textContent = types[selected.kind] || "Stage";
  $("selected-floor").textContent = "Floor " + selected.floor;
  setArtwork($("marker"), art(selected));
  $("original").textContent = selected.original;
  $("current").textContent = selected.level;
  $("bounds").textContent = "1–" + data.maxLevel;
  $("level").max = data.maxLevel;
  $("level").value = selected.level;
  $("controls").disabled = busy;
  checkLevel();
}

async function refresh(message = "", warning = false) {
  $("retry").hidden = true;
  try {
    const response = await fetch(endpoint, {cache: "no-store"});
    const latest = await response.json();
    if (!response.ok) throw new Error(latest.error || "Could not load floors.");
    data = latest;
    selected = data.floors.find(row => row.id === selected?.id) ||
      data.floors.find(row => row.custom) || data.floors[0];
    busy = false;
    render();
    feedback(message, warning);
  } catch (error) {
    busy = true;
    if (selected) render();
    else $("summary").textContent = "Floors unavailable";
    feedback([message, error.message].filter(Boolean).join(" "), true);
    $("retry").hidden = false;
  }
}

async function save(change) {
  if (busy) return;
  busy = true;
  const body = {stage: selected.id, revision: data.revision, ...change};
  render();
  try {
    const response = await fetch(endpoint, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
    });
    if (!response.ok) {
      const result = await response.json();
      await refresh(result.error || "Could not save this floor.", true);
      return;
    }
    await refresh("Floor " + selected.floor + (change.restore ? " restored." : " saved.") +
      " Reopen Guardian Tales to load the level.");
  } catch (error) {
    await refresh(error.message, true);
  }
}

$("editor").onsubmit = event => {
  event.preventDefault();
  if (!$("apply").disabled) save({level: $("level").valueAsNumber});
};
$("restore").onclick = () => save({restore: true});
$("retry").onclick = () => refresh();
$("level").oninput = checkLevel;
setArtwork($("hall"), "/towers/hall.png");
refresh();
