import shutil
from pathlib import Path

html_path = Path("/root/foreverticker/static/index.html")
html = html_path.read_text(encoding="utf-8")

if "openEnchant(" in html:
    print("index.html already includes enchant search integration.")
    raise SystemExit(0)

shutil.copy2(html_path, html_path.parent / "index.html.bak_search_enchants")

target = """function renderSearchList() {
  resEl.innerHTML = searchResults.map((i, idx) => `
    <div class="res-item ${idx === searchIdx ? "kb-active" : ""}" data-id="${i.item_id}">
      <div class="res-left">
        ${i.icon_url ? `<img class="res-icon" src="${i.icon_url}"/>` : ""}
        <span>${i.name}</span>
      </div>
      <span style="color:var(--accent);font-weight:700">${fmtGold(i.p5_copper)}</span>
    </div>`).join("");
  resEl.style.display = searchResults.length ? "block" : "none";
}

async function fetchSearch(q) {"""

replacement = """function openEnchant(name) {
  if (!name) return;
  expandedEnchantName = name;
  showView("enchants");
  const filterEl = document.getElementById("enchantFilter");
  if (filterEl) filterEl.value = name;
  if (!allEnchants.length) {
    loadEnchants().then(() => renderEnchantsTable());
  } else {
    renderEnchantsTable();
  }
}

function renderSearchList() {
  resEl.innerHTML = searchResults.map((i, idx) => {
    if (i.kind === "enchant") {
      return `
        <div class="res-item ${idx === searchIdx ? "kb-active" : ""}" data-enchant="${encodeURIComponent(i.name)}">
          <div class="res-left">
            <span class="id-tag" style="color:var(--accent);border-color:var(--accent)">Enchant</span>
            <span>${i.name}</span>
          </div>
          <span style="color:var(--up);font-weight:700">${i.total_cost_c ? fmtGold(i.total_cost_c) : "--"}</span>
        </div>`;
    }
    return `
      <div class="res-item ${idx === searchIdx ? "kb-active" : ""}" data-id="${i.item_id}">
        <div class="res-left">
          ${i.icon_url ? `<img class="res-icon" src="${i.icon_url}"/>` : ""}
          <span>${i.name}</span>
        </div>
        <span style="color:var(--accent);font-weight:700">${fmtGold(i.p5_copper)}</span>
      </div>`;
  }).join("");

  resEl.querySelectorAll(".res-item[data-id]").forEach(el => {
    el.addEventListener("click", () => {
      resEl.style.display = "none";
      openItem(Number(el.dataset.id));
    });
  });

  resEl.querySelectorAll(".res-item[data-enchant]").forEach(el => {
    el.addEventListener("click", () => {
      resEl.style.display = "none";
      openEnchant(decodeURIComponent(el.dataset.enchant));
    });
  });

  resEl.style.display = searchResults.length ? "block" : "none";
}

async function fetchSearch(q) {"""

assert target in html, "Could not locate renderSearchList/fetchSearch anchor in static/index.html"
html = html.replace(target, replacement, 1)

fetch_target = """  const r = await fetch(`/api/search?q=${encodeURIComponent(q)}&house_id=${currentHouseId}`);
  searchResults = await r.json();"""

fetch_replace = """  const [itemRes, enchRes] = await Promise.all([
    fetch(`/api/search?q=${encodeURIComponent(q)}&house_id=${currentHouseId}`),
    fetch(`/api/enchants/${currentHouseId}?raw=${!useP5}`),
  ]);
  const items = await itemRes.json();
  let enchants = [];
  try {
    const rawEnch = await enchRes.json();
    const ql = q.toLowerCase();
    enchants = (Array.isArray(rawEnch) ? rawEnch : [])
      .filter(e =>
        e.name.toLowerCase().includes(ql) ||
        (e.slot || "").toLowerCase().includes(ql) ||
        (e.breakdown || []).some(b => b.name.toLowerCase().includes(ql))
      )
      .slice(0, 6)
      .map(e => ({
        kind: "enchant",
        name: e.name,
        total_cost_c: e.total_cost_c,
      }));
  } catch (_) {
    enchants = [];
  }
  searchResults = [...enchants, ...items];"""

assert fetch_target in html, "Could not locate fetchSearch body in static/index.html"
html = html.replace(fetch_target, fetch_replace, 1)

html_path.write_text(html, encoding="utf-8")
print("Added enchant matches to search dropdown in static/index.html.")
