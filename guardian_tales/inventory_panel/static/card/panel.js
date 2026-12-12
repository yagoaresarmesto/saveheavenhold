import { $, el, image } from "/inventory-dom.js";

const api = "/api/game/card";
const filters = {
  all: () => true,
  owned: card => card.owned,
  equipped: card => !!card.hero,
  missing: card => !card.owned,
};
let cards = [], missing = [], selected, version, filter = "all";
let saving = false, writable = false, checking = false;

function note(text, error = false) {
  $("message").textContent = text;
  $("message").classList.toggle("error", error);
  $("message").hidden = !text;
}

function controls() {
  $("access").hidden = writable;
  $("actions").hidden = !selected || selected.owned;
  $("add").disabled = saving || !writable || $("actions").hidden;
  $("all-missing").disabled = saving || !writable || !missing.length;
  $("all-missing").textContent = missing.length ? "Add all missing (" + missing.length + ")" : "Add all missing";
}

function artwork(card, lazy = false) {
  const img = el("img");
  img.alt = "";
  img.loading = lazy ? "lazy" : "eager";
  img.onerror = () => img.replaceWith(el("small", "", "#" + card.spec));
  img.src = "/icon/" + card.spec + ".png";
  return img;
}

function state(card) {
  return card.hero ? "Equipped" : card.owned ? "Owned" : "Missing";
}

function inspect(card) {
  selected = card;
  $("detail").hidden = !card;
  $("placeholder").hidden = !!card;
  $("copy-id").textContent = card ? "#" + card.spec : "";
  controls();
  if (!card) return;
  $("name").textContent = card.name;
  $("state").textContent = state(card);
  $("state").classList.toggle("missing", !card.owned);
  $("portrait").replaceChildren(artwork(card));
  $("bonuses").replaceChildren();
  for (const bonus of card.bonuses) {
    const row = el("p", "", bonus.name);
    row.append(el("strong", "", bonus.value));
    $("bonuses").append(row);
  }
  $("holder").hidden = !card.hero;
  if (card.hero) {
    const hero = image("/hero-face/" + card.hero + ".png");
    hero.onerror = () => hero.remove();
    $("holder").replaceChildren(hero, "Equipped by " + card.heroName);
  }
}

function tile(card) {
  const button = el("button", card.owned ? "card" : "card missing");
  button.type = "button";
  button.dataset.spec = card.spec;
  button.title = [card.name, ...card.bonuses.map(b => b.name + " " + b.value),
    state(card), card.heroName].filter(Boolean).join(" · ");
  button.setAttribute("aria-label", button.title);
  button.setAttribute("aria-pressed", String(selected === card));
  button.append(artwork(card, true));
  if (card.hero || !card.owned) button.append(el("span", "badge", card.hero ? "E" : "+"));
  button.onclick = () => {
    $("cards").querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
    button.setAttribute("aria-pressed", "true");
    inspect(card);
  };
  return button;
}

function render(reset = true) {
  missing = cards.filter(filters.missing);
  $("progress").textContent = (cards.length - missing.length) + " / " + cards.length + " owned";
  const query = $("search").value.trim().toLowerCase();
  const bonus = $("bonus").value;
  const matches = cards.filter(card =>
    (!bonus || card.bonuses.some(b => b.name === bonus)) &&
    [card.name, card.spec, card.heroName].join(" ").toLowerCase().includes(query));
  for (const button of $("filters").children) {
    const key = button.dataset.filter;
    button.setAttribute("aria-pressed", String(key === filter));
    button.querySelector("span").textContent = matches.filter(filters[key]).length;
  }
  const visible = matches.filter(filters[filter]);
  inspect(visible.find(c => c.spec === selected?.spec) || visible[0]);
  $("cards").replaceChildren(...visible.map(tile));
  if (reset) $("cards").scrollTop = 0;
  $("empty").hidden = !!visible.length;
  $("empty").textContent = !cards.length ? "No cards available for this catalog."
    : filter === "missing" && !missing.length ? "Collection complete. You own every available card."
    : "No cards match these filters.";
  $("placeholder").textContent = "Select a card to view its details.";
}

async function load() {
  const response = await fetch(api, {cache: "no-store"});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Could not load cards.");
  cards = data.cards;
  version = data.version;
  writable = data.writable;
  const names = new Set(cards.flatMap(c => c.bonuses.map(b => b.name)));
  const bonus = $("bonus").value;
  $("bonus").replaceChildren(new Option("All bonuses", ""));
  for (const name of [...names].sort()) $("bonus").add(new Option(name, name));
  if (names.has(bonus)) $("bonus").value = bonus;
  render(false);
}

async function add(targets, all) {
  if (saving || !writable || !targets.length) return;
  const question = all
    ? "Add all " + targets.length + " missing cards to the game save, including cards outside your filters?"
    : "Add " + targets[0].name + " to the game save?";
  if (!window.confirm(question)) return;
  saving = true;
  controls();
  note("Adding cards…");
  try {
    const response = await fetch(api + "/add", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({version, specs: targets.map(c => c.spec)}),
    });
    const data = await response.json();
    if (!response.ok) {
      if (response.status === 423) writable = false;
      if (response.status === 409) await load();
      throw new Error(data.error || "Could not add cards.");
    }
    version = data.version;
    for (const card of targets) card.owned = true;
    render(false);
    note("Added " + (targets.length === 1 ? targets[0].name : data.added + " cards") + " to inventory.");
  } catch (error) {
    note(error.message, true);
  } finally {
    saving = false;
    controls();
  }
}

async function checkAccess() {
  if (checking || saving || !version || document.hidden) return;
  checking = true;
  try {
    const response = await fetch("/api/game/status", {cache: "no-store", signal: AbortSignal.timeout(4000)});
    const allowed = response.ok && (await response.json()).writable;
    if (saving) return;
    if (allowed && !writable) await load();
    else writable = !!allowed;
  } catch {
    writable = false;
  } finally {
    checking = false;
    controls();
  }
}

for (const button of $("filters").children) {
  button.onclick = () => { filter = button.dataset.filter; render(); };
}
$("search").oninput = () => render();
$("bonus").onchange = () => render();
$("add").onclick = () => add([selected], false);
$("all-missing").onclick = () => add(missing, true);
load().catch(error => {
  $("placeholder").textContent = "Cards unavailable";
  note(error.message, true);
});
window.setInterval(checkAccess, 2500);
window.addEventListener("focus", checkAccess);
document.addEventListener("visibilitychange", checkAccess);
