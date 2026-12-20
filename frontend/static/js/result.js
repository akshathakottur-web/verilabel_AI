(function () {
  const user = requireLogin(["customer"]);
  if (!user) return;
  renderNavbar("");

  const id = new URLSearchParams(window.location.search).get("id");
  const msg = document.getElementById("msg");
  const loading = document.getElementById("loading");

  function cell(row, text) {
    const td = document.createElement("td");
    td.textContent = text;
    row.appendChild(td);
    return td;
  }
  function item(listEl, text) {
    const li = document.createElement("li");
    li.textContent = text;
    listEl.appendChild(li);
  }

  function render(r) {
    // The real field names come from mocks/scan_record_sample.json. Fix them here if they differ.
    const cr = r.compliance_result || r.compliance || {};
    const rules = r.rules || cr.rules || [];
    const score = (r.score !== undefined && r.score !== null) ? r.score
      : (cr.score !== undefined ? cr.score : null);
    const VERDICT_TEXT = { COMPLIANT: "Compliant", PARTIAL: "Partially compliant", NON_COMPLIANT: "Non-compliant" };
    const verdictCode = r.verdict || cr.verdict || "";
    const verdict = VERDICT_TEXT[verdictCode] || verdictCode;
    const quality = r.image_quality ||
      (cr.image_quality_warning ? { status: "too_low", reason: cr.image_quality_warning } : {});
    function ruleStatus(x) { return x.status || x.result || ""; }

    loading.classList.add("hidden");
    document.getElementById("resultBox").classList.remove("hidden");

    document.getElementById("productName").textContent = r.product_name || "Unknown product";
    document.getElementById("verdict").textContent = verdict;
    const hasScore = score !== null && score !== undefined;
    document.getElementById("score").textContent = hasScore ? String(score) : "N/A";
    if (hasScore) {
      document.getElementById("ring").setAttribute("stroke-dasharray", (score / 100 * 326.7) + " 327");
    }

    if (quality.status === "too_low") {
      const banner = document.getElementById("qualityBanner");
      banner.textContent = "Warning: " + (quality.reason || "The photo quality is too low.") + " Please take a clearer photo and try again.";
      banner.classList.remove("hidden");
    }

    const body = document.getElementById("rulesBody");
    rules.forEach(function (rule) {
      const row = document.createElement("tr");
      cell(row, rule.name);
      const td = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + (ruleStatus(rule) === "PASS" ? "pass" : "fail");
      badge.textContent = ruleStatus(rule);
      td.appendChild(badge);
      row.appendChild(td);
      cell(row, rule.reason || "");
      body.appendChild(row);
    });

    // "What we read from your label": the AI's reading of each item, with how sure it is.
    const FIELD_LABELS = {
      food_name: "Name of the food",
      ingredients: "Ingredients",
      nutrition: "Nutrition (per 100 g)",
      allergens: "Allergens",
      net_quantity: "Net quantity",
      manufacturing_date: "Manufacturing date",
      expiry_date: "Expiry / best before",
      fssai_licence_number: "FSSAI licence number",
      manufacturer_address: "Manufacturer address",
      veg_nonveg_mark: "Veg / non-veg mark"
    };
    const NUTRIENT_LABELS = {
      energy_kcal: "Energy (kcal)", protein_g: "Protein (g)", carbohydrate_g: "Carbohydrate (g)",
      total_sugars_g: "Sugars (g)", total_fat_g: "Fat (g)", saturated_fat_g: "Saturated fat (g)",
      sodium_mg: "Sodium (mg)"
    };
    function fieldText(key, f) {
      if (key === "nutrition" && f.value && typeof f.value === "object") {
        return Object.keys(f.value).map(function (k) {
          return (NUTRIENT_LABELS[k] || k) + ": " + f.value[k];
        }).join(", ");
      }
      if (key === "veg_nonveg_mark") return f.value === "nonveg" ? "Non-vegetarian" : "Vegetarian";
      return String(f.value);
    }
    const fields = r.extracted_fields || {};
    const fieldsBody = document.getElementById("fieldsBody");
    Object.keys(FIELD_LABELS).forEach(function (key) {
      const f = fields[key] || { found: false };
      const row = document.createElement("tr");
      cell(row, FIELD_LABELS[key]);
      let label = "Not found";
      let cls = "fail";
      if (f.found) {
        const c = Number(f.confidence || 0);
        if (c >= 0.7) { label = "Clear"; cls = "pass"; }
        else if (c >= 0.5) { label = "OK"; cls = "pass"; }
        else { label = "Please check"; cls = "other"; }
      }
      cell(row, f.found ? fieldText(key, f) : "-");
      const td = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + cls;
      badge.textContent = label;
      td.appendChild(badge);
      row.appendChild(td);
      fieldsBody.appendChild(row);
    });

    const list = document.getElementById("missingList");
    const failed = rules.filter(function (x) { return ruleStatus(x) === "FAIL"; });
    if (rules.length === 0) item(list, "No items could be checked for this photo.");
    else if (failed.length === 0) item(list, "No missing items. Everything mandatory was found.");
    else failed.forEach(function (x) { item(list, x.name + ": " + (x.reason || "")); });
  }

  async function loadAlternatives() {
    const box = document.getElementById("altBox");
    const res = await apiGet("alternatives", id);
    box.textContent = "";
    const data = res.ok ? res.data : [];
    const list = Array.isArray(data) ? data : (data.alternatives || []);
    if (!res.ok || list.length === 0) {
      const p = document.createElement("p");
      p.className = "up-muted";
      p.textContent = "No alternatives available for this product.";
      box.appendChild(p);
      return;
    }
    list.forEach(function (a) {
      const div = document.createElement("div");
      div.className = "alt-item";
      const strong = document.createElement("strong");
      strong.textContent = a.name;
      div.appendChild(strong);
      div.appendChild(document.createTextNode(" (" + (a.category || "") + "): " + (a.why || "")));
      box.appendChild(div);
    });
  }

  document.getElementById("pdfBtn").addEventListener("click", async function () {
    const out = document.getElementById("pdfMsg");
    out.textContent = "";
    const res = await apiDownload("report", id, "verilabel-report-" + id + ".pdf");
    if (!res.ok) out.textContent = res.error;
  });

  async function load() {
    if (!id) { loading.classList.add("hidden"); msg.textContent = "No scan found. Please upload a photo first."; return; }
    const res = await apiGet("scan", id);
    if (!res.ok) { loading.classList.add("hidden"); msg.textContent = res.error; return; }
    render(res.data);
    loadAlternatives();
  }
  load();
})();