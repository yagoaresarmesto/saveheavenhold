import { $, el, image, renderTypeFilters, selectTypeFilter } from "/inventory-dom.js";

export function collection({ noun, groups }) {
  const api = "/api/game/" + noun;
  const plural = noun + "s";
  let kind = groups && Object.keys(groups)[0];
  const filters = {
    all: () => true,
    owned: card => card.owned,
    equipped: card => !!card.hero,
    missing: card => !card.owned,
  };
  let entries = [], cards = [], missing = [], selected, version, filter = "all";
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
    if (groups) {
      const label = kind === "equipcostume" ? "Equipment type" : "Compatible heroes";
      $("targets").replaceChildren(el("small", "", label), card.targets.join(", ") || "Unknown");
    } else {
      $("bonuses").replaceChildren();
      for (const bonus of card.bonuses) {
        const row = el("p", "", bonus.name);
        row.append(el("strong", "", bonus.value));
        $("bonuses").append(row);
      }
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
    button.title = [card.name, ...(card.targets || card.bonuses.map(b => b.name + " " + b.value)),
      state(card), card.heroName].filter(Boolean).join(" · ");
    button.setAttribute("aria-label", button.title);
    button.setAttribute("aria-pressed", String(selected === card));
    button.append(artwork(card, true));
    if (groups) {
      const icon = image("/type-icon/" + kind + ".png");
      icon.className = "kind-icon";
      icon.onerror = () => icon.remove();
      button.append(icon);
    }
    if (card.hero || !card.owned) button.append(el("span", "badge", card.hero ? "E" : "+"));
    button.onclick = () => {
      $("cards").querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-pressed", "true");
      inspect(card);
    };
    return button;
  }

  function choices(card) {
    return card.targets || card.bonuses.map(b => b.name);
  }

  function showGroup(reset = false) {
    cards = groups ? entries.filter(c => c.kind === kind) : entries;
    let all = "All bonuses";
    if (groups) {
      $("collection-heading").textContent = groups[kind];
      const weapon = kind === "equipcostume";
      $("target-type").textContent = weapon ? "Type" : "Hero";
      all = weapon ? "All types" : "All heroes";
    }
    const names = new Set(cards.flatMap(choices));
    const bonus = reset ? "" : $("bonus").value;
    $("bonus").replaceChildren(new Option(all, ""));
    for (const name of [...names].sort()) $("bonus").add(new Option(name, name));
    if (names.has(bonus)) $("bonus").value = bonus;
    render(reset);
  }

  function render(reset = true) {
    if (groups) {
      const counts = Object.entries(groups).map(([key, name]) => {
        const group = entries.filter(c => c.kind === key);
        const count = group.filter(filters.owned).length + "/" + group.length;
        return {key, name, count, iconUrl: "/type-icon/" + key + ".png"};
      });
      renderTypeFilters($("types"), $("mobile-types"), counts);
      selectTypeFilter($("types"), $("mobile-types"), kind);
    }
    missing = cards.filter(filters.missing);
    $("progress").textContent = (cards.length - missing.length) + " / " + cards.length + " owned";
    const query = $("search").value.trim().toLowerCase();
    const bonus = $("bonus").value;
    const matches = cards.filter(card =>
      (!bonus || choices(card).includes(bonus)) &&
      [card.name, card.spec, card.heroName, ...(card.targets || [])].join(" ").toLowerCase().includes(query));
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
    $("empty").textContent = !cards.length ? "No " + plural + " available for this catalog."
      : filter === "missing" && !missing.length ? "Collection complete. You own every available " + noun + "."
      : "No " + plural + " match these filters.";
    $("placeholder").textContent = "Select a " + noun + " to view its details.";
  }

  async function load() {
    const response = await fetch(api, {cache: "no-store"});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load " + plural + ".");
    entries = data[plural];
    version = data.version;
    writable = data.writable;
    showGroup();
  }

  async function add(targets, all) {
    if (saving || !writable || !targets.length) return;
    const description = groups ? groups[kind].toLowerCase() + "s" : plural;
    const question = all
      ? "Add all " + targets.length + " missing " + description + " to the game save, including those outside your filters?"
      : "Add " + targets[0].name + " to the game save?";
    if (!window.confirm(question)) return;
    saving = true;
    document.querySelector(".workspace").inert = true;
    controls();
    note("Adding " + plural + "…");
    try {
      const response = await fetch(api + "/add", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({version, specs: targets.map(c => c.spec)}),
      });
      const data = await response.json();
      if (!response.ok) {
        if (response.status === 423) writable = false;
        if (response.status === 409) await load();
        throw new Error(data.error || "Could not add " + plural + ".");
      }
      version = data.version;
      for (const card of targets) card.owned = true;
      render(false);
      note("Added " + (targets.length === 1 ? targets[0].name : data.added + " " + plural) + " to inventory.");
    } catch (error) {
      note(error.message, true);
    } finally {
      saving = false;
      document.querySelector(".workspace").inert = false;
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

  if (groups) {
    function choose(key) {
      if (!key || kind === key) return;
      kind = key;
      $("search").value = "";
      note("");
      showGroup(true);
    }
    $("types").onclick = event => choose(event.target.closest("button")?.dataset.type);
    $("mobile-types").onchange = () => choose($("mobile-types").value);
  }
  for (const button of $("filters").children) {
    button.onclick = () => { filter = button.dataset.filter; render(); };
  }
  $("search").oninput = () => render();
  $("bonus").onchange = () => render();
  $("add").onclick = () => add([selected], false);
  $("all-missing").onclick = () => add(missing, true);
  load().catch(error => {
    $("placeholder").textContent = "Collection unavailable";
    note(error.message, true);
  });
  window.setInterval(checkAccess, 2500);
  window.addEventListener("focus", checkAccess);
  document.addEventListener("visibilitychange", checkAccess);
}
