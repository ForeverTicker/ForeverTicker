import json, shutil, sqlite3
from pathlib import Path

base = Path("/root/foreverticker")
db_path = base / "foreverticker.db"
api_path = base / "api.py"
html_path = base / "static" / "index.html"

api_text = api_path.read_text(encoding="utf-8")
if "/api/enchants/" not in api_text:
    shutil.copy2(api_path, base / "api.py.bak_enchants")
    api_path.write_text(api_text + '''

@app.get("/api/enchants/{house_id}")
def list_enchants(house_id: int, raw: bool = False):
    conn = get_db()
    if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='enchants'").fetchone():
        conn.close()
        return []

    col = "min_copper" if raw else "p5_copper"
    rows = conn.execute(
        f"""
        SELECT t.item_id, t.{col} AS price_c
        FROM hourly_ticks t
        INNER JOIN (
            SELECT item_id, MAX(ts) AS max_ts
            FROM hourly_ticks WHERE house_id = ?
            GROUP BY item_id
        ) m ON t.item_id = m.item_id AND t.ts = m.max_ts
        WHERE t.house_id = ?
        """,
        (house_id, house_id),
    ).fetchall()
    prices = {r["item_id"]: r["price_c"] for r in rows if r["price_c"]}
    vendors = {r["name"].strip().lower(): r["price_copper"] for r in conn.execute("SELECT name, price_copper FROM vendor_prices").fetchall()}

    tsm_by_id, tsm_by_name = {}, {}
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tsm_region'").fetchone():
        for tr in conn.execute("SELECT item_id, name, avg_sale_price FROM tsm_region").fetchall():
            if tr["avg_sale_price"]:
                if tr["item_id"]:
                    tsm_by_id[tr["item_id"]] = tr["avg_sale_price"]
                if tr["name"]:
                    tsm_by_name[tr["name"].strip().lower()] = tr["avg_sale_price"]

    items_rows = conn.execute("SELECT item_id, name, icon_url FROM items").fetchall()
    name_to_id = {r["name"].strip().lower(): r["item_id"] for r in items_rows}
    icon_map = {r["item_id"]: (None if r["icon_url"] == "NONE" else r["icon_url"]) for r in items_rows}
    ench_rows = conn.execute("SELECT name, slot, skill, reagents_json, note FROM enchants ORDER BY name").fetchall()
    conn.close()

    out = []
    for er in ench_rows:
        regs = json.loads(er["reagents_json"])
        total_c, missing, breakdown = 0, False, []
        for reg in regs:
            rname = reg["name"]
            qty = int(reg.get("qty", 1))
            rkey = rname.strip().lower()
            rid = reg.get("item_id") or name_to_id.get(rkey)
            unit_c = vendors.get(rkey)
            src = "Vendor"
            if unit_c is None:
                src = "Blizzard AH"
                unit_c = prices.get(rid) if rid else None
            if unit_c is None:
                tsm_c = tsm_by_id.get(rid) if rid else tsm_by_name.get(rkey)
                if tsm_c:
                    src = "TSM Avg"
                    unit_c = tsm_c
            if unit_c is None:
                missing = True
                unit_c = 0
            sub_c = unit_c * qty
            total_c += sub_c
            breakdown.append({
                "name": rname, "qty": qty, "item_id": rid, "icon_url": icon_map.get(rid),
                "unit_copper": unit_c, "subtotal_copper": sub_c, "source": src,
            })
        out.append({
            "name": er["name"], "slot": er["slot"], "skill": er["skill"],
            "note": er["note"], "total_cost_c": total_c, "missing_price": missing, "breakdown": breakdown,
        })
    return out
''', encoding="utf-8")

html = html_path.read_text(encoding="utf-8")
if "tabEnchants" not in html:
    shutil.copy2(html_path, html_path.parent / "index.html.bak_enchants")
    tab_target = '<button class="nav-tab" id="tabCrafts">Crafting Profits (288)</button>'
    assert tab_target in html
    html = html.replace(tab_target, tab_target + '\n        <button class="nav-tab" id="tabEnchants">Enchant Costs</button>', 1)

    view_target = '  <!-- VIEW 2: ALL 288 CRAFTING PROFITS -->'
    assert view_target in html
    html = html.replace(view_target, '''  <!-- VIEW 3: ENCHANT COSTS -->
  <div id="viewEnchants" class="hidden">
    <div class="card">
      <div class="table-head">
        <div>
          <div class="table-title">Enchanting Reagent Cost Calculator</div>
          <div class="table-sub">Live Blizzard AH + Vendor + TSM fallback • Click a row to expand materials</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <select id="enchantSlot" onchange="renderEnchantsTable()">
            <option value="All">All Slots</option>
            <option value="Weapon">Weapon</option>
            <option value="2H Weapon">2H Weapon</option>
            <option value="Bracer">Bracer</option>
            <option value="Gloves">Gloves</option>
            <option value="Boots">Boots</option>
            <option value="Chest">Chest</option>
            <option value="Cloak">Cloak</option>
            <option value="Shield">Shield</option>
          </select>
          <input id="enchantFilter" type="text" placeholder="Search enchant (e.g. Crusader)..." style="width:220px" />
        </div>
      </div>
      <div style="overflow-x:auto">
        <table>
          <thead>
            <tr>
              <th>Enchant</th>
              <th>Slot</th>
              <th class="num">Skill</th>
              <th class="num">Total Mat Cost</th>
              <th class="num">Materials</th>
            </tr>
          </thead>
          <tbody id="enchantsBody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <!-- VIEW 2: ALL 288 CRAFTING PROFITS -->''', 1)

    show_target = '''function showView(v) {
  const isT = v === "terminal";
  document.getElementById("viewTerminal").classList.toggle("hidden", !isT);
  document.getElementById("viewCrafts").classList.toggle("hidden", isT);
  document.getElementById("tabTerminal").classList.toggle("active", isT);
  document.getElementById("tabCrafts").classList.toggle("active", !isT);
  if (!isT) loadCrafts();
}

document.getElementById("tabTerminal").addEventListener("click", () => showView("terminal"));
document.getElementById("tabCrafts").addEventListener("click", () => showView("crafts"));'''

    assert show_target in html
    html = html.replace(show_target, '''let allEnchants = [];
let expandedEnchantName = null;

function showView(v) {
  document.getElementById("viewTerminal").classList.toggle("hidden", v !== "terminal");
  document.getElementById("viewCrafts").classList.toggle("hidden", v !== "crafts");
  document.getElementById("viewEnchants").classList.toggle("hidden", v !== "enchants");
  document.getElementById("tabTerminal").classList.toggle("active", v === "terminal");
  document.getElementById("tabCrafts").classList.toggle("active", v === "crafts");
  document.getElementById("tabEnchants").classList.toggle("active", v === "enchants");
  if (v === "crafts") loadCrafts();
  if (v === "enchants") loadEnchants();
}

async function loadEnchants() {
  const r = await fetch(`/api/enchants/${currentHouseId}?raw=${!useP5}`);
  allEnchants = await r.json();
  renderEnchantsTable();
}

function toggleEnchantRow(name) {
  expandedEnchantName = (expandedEnchantName === name) ? null : name;
  renderEnchantsTable();
}

function renderEnchantsTable() {
  const q = (document.getElementById("enchantFilter")?.value || "").trim().toLowerCase();
  const slot = document.getElementById("enchantSlot")?.value || "All";
  const list = allEnchants.filter(e =>
    (slot === "All" || e.slot === slot) &&
    (!q || e.name.toLowerCase().includes(q) || e.breakdown.some(b => b.name.toLowerCase().includes(q)))
  );
  const body = document.getElementById("enchantsBody");
  if (!body) return;
  body.innerHTML = list.map(e => {
    const isOpen = expandedEnchantName === e.name;
    const summary = e.breakdown.map(b => `${b.qty}x ${b.name}`).join(", ");
    const rows = e.breakdown.map(b => `
      <div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--border)">
        <span><b>${b.qty}x</b> ${b.name} <small style="color:var(--muted)">(${b.source} • ${fmtGold(b.unit_copper)} ea)</small></span>
        <b>${b.unit_copper ? fmtGold(b.subtotal_copper) : "Missing"}</b>
      </div>`).join("");
    return `
      <tr class="click-row" onclick="toggleEnchantRow(${JSON.stringify(e.name)})">
        <td><b>${e.name}</b><div style="font-size:0.75rem;color:var(--muted)">${e.note || ""}</div></td>
        <td><span class="id-tag">${e.slot}</span></td>
        <td class="num">${e.skill || "--"}</td>
        <td class="num" style="font-weight:800;color:var(--accent)">${e.total_cost_c ? fmtGold(e.total_cost_c) : "--"}</td>
        <td class="num" style="font-size:0.78rem;color:var(--muted)">${summary}</td>
      </tr>
      ${isOpen ? `<tr style="background:var(--surface2)"><td colspan="5" style="padding:10px 14px">${rows}</td></tr>` : ""}`;
  }).join("");
}

document.getElementById("tabTerminal").addEventListener("click", () => showView("terminal"));
document.getElementById("tabCrafts").addEventListener("click", () => showView("crafts"));
document.getElementById("tabEnchants").addEventListener("click", () => showView("enchants"));
document.getElementById("enchantFilter").addEventListener("input", renderEnchantsTable);''', 1)
    html_path.write_text(html, encoding="utf-8")
print("Patched api.py and index.html successfully.")
