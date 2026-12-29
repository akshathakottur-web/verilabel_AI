(function () {
  const user = requireLogin(["customer", "inspector"]);
  if (!user) return;
  renderNavbar("");
  const isInspector = user.role === "inspector";

  const id = new URLSearchParams(window.location.search).get("id");
  const msg = document.getElementById("msg");
  const loading = document.getElementById("loading");
  const $ = function (name) { return document.getElementById(name); };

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
  function el(tag, className, text) {
    const e = document.createElement(tag);
    if (className) e.className = className;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function when(value) {
    const d = new Date(value);
    return isNaN(d.getTime()) ? "" : d.toLocaleString("en-IN");
  }

  // ------------------------------------------------------------ the result itself
  function render(r) {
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
    $("resultBox").classList.remove("hidden");

    $("productName").textContent = r.product_name || "Unknown product";
    $("verdict").textContent = verdict;
    if (r.health && r.health.grade) {
      const line = $("gradeLine");
      line.textContent = "Nutrition grade ";
      line.appendChild(el("span", "grade grade-" + r.health.grade, r.health.grade));
      line.appendChild(document.createTextNode(" (approximate, from the values read on the label)"));
    }

    const mine = r.uploaded_by && r.uploaded_by.user_id === user.user_id;
    if (mine) {
      $("nameEdit").classList.remove("hidden");
      $("nameInput").value = r.product_name || "";
    }

    const photos = (r.images && r.images.length) ? r.images : (r.image_url ? [r.image_url] : []);
    const photoGrid = $("photoGrid");
    photos.forEach(function (url, index) {
      const link = document.createElement("a");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener";
      const img = document.createElement("img");
      img.src = url;
      img.alt = "Photo " + (index + 1) + " of the product";
      link.appendChild(img);
      photoGrid.appendChild(link);
    });
    if (!photos.length) $("photosCard").classList.add("hidden");

    const hasScore = score !== null && score !== undefined;
    $("score").textContent = hasScore ? String(score) : "N/A";
    if (hasScore) $("ring").setAttribute("stroke-dasharray", (score / 100 * 326.7) + " 327");

    if (quality.status === "too_low") {
      const banner = $("qualityBanner");
      banner.textContent = "Warning: " + (quality.reason || "The photo quality is too low.") + " Please take a clearer photo and try again.";
      banner.classList.remove("hidden");
    }

    const body = $("rulesBody");
    rules.forEach(function (rule) {
      const row = document.createElement("tr");
      cell(row, rule.name);
      const td = document.createElement("td");
      td.appendChild(el("span", "badge " + (ruleStatus(rule) === "PASS" ? "pass" : "fail"), ruleStatus(rule)));
      row.appendChild(td);
      cell(row, rule.reason || "");
      body.appendChild(row);
    });

    const FIELD_LABELS = {
      food_name: "Name of the food", ingredients: "Ingredients", nutrition: "Nutrition (per 100 g)",
      allergens: "Allergens", net_quantity: "Net quantity", manufacturing_date: "Manufacturing date",
      expiry_date: "Expiry / best before", fssai_licence_number: "FSSAI licence number",
      manufacturer_address: "Manufacturer address", veg_nonveg_mark: "Veg / non-veg mark"
    };
    const NUTRIENT_LABELS = {
      energy_kcal: "Energy (kcal)", protein_g: "Protein (g)", carbohydrate_g: "Carbohydrate (g)",
      total_sugars_g: "Sugars (g)", total_fat_g: "Fat (g)", saturated_fat_g: "Saturated fat (g)",
      sodium_mg: "Sodium (mg)"
    };
    function fieldText(key, f) {
      if (key === "nutrition" && f.value && typeof f.value === "object") {
        return Object.keys(f.value).map(function (k) { return (NUTRIENT_LABELS[k] || k) + ": " + f.value[k]; }).join(", ");
      }
      if (key === "veg_nonveg_mark") return f.value === "nonveg" ? "Non-vegetarian" : "Vegetarian";
      return String(f.value);
    }
    const fields = r.extracted_fields || {};
    const fieldsBody = $("fieldsBody");
    Object.keys(FIELD_LABELS).forEach(function (key) {
      const f = fields[key] || { found: false };
      const row = document.createElement("tr");
      cell(row, FIELD_LABELS[key]);
      let label = "Not found", cls = "fail";
      if (f.found) {
        const c = Number(f.confidence || 0);
        if (c >= 0.7) { label = "Clear"; cls = "pass"; }
        else if (c >= 0.5) { label = "OK"; cls = "pass"; }
        else { label = "Please check"; cls = "other"; }
      }
      let where = (photos.length > 1 && f.photo) ? "  [photo " + f.photo + "]" : "";
      if (f.source === "groq") where += "  [AI]";
      cell(row, f.found ? fieldText(key, f) + where : "-");
      const td = document.createElement("td");
      td.appendChild(el("span", "badge " + cls, label));
      row.appendChild(td);
      fieldsBody.appendChild(row);
    });

    const list = $("missingList");
    const failed = rules.filter(function (x) { return ruleStatus(x) === "FAIL"; });
    if (rules.length === 0) item(list, "No items could be checked for these photos.");
    else if (failed.length === 0) item(list, "No missing items. Everything mandatory was found.");
    else failed.forEach(function (x) { item(list, x.name + ": " + (x.reason || "")); });

    renderReview(r);
    renderComment(r, mine);
    renderAi(r);

    if (r.status === "not_food") {
      const banner = $("qualityBanner");
      banner.textContent = "This does not look like a packaged food product, so no compliance score was calculated." +
        (r.ai && r.ai.reason ? " (" + r.ai.reason + ")" : "");
      banner.classList.remove("hidden");
      ["rulesCard", "readCard", "missingCard", "reviewCard", "commentCard", "altCard"].forEach(function (name) { $(name).classList.add("hidden"); });
      $("pdfBtn").classList.add("hidden");
      $("score").textContent = "-";
      $("verdict").textContent = "Not a food product";
    }

    const back = $("backLink");
    if (isInspector) {
      const fromCustomer = r.uploaded_by && r.uploaded_by.role === "customer";
      back.textContent = fromCustomer ? "Back to customer submissions" : "Back to my checks";
      back.href = fromCustomer ? CONFIG.PAGES.inspector : CONFIG.PAGES.inspector_mine;
      $("altCard").classList.add("hidden");
    }
  }

  // ------------------------------------------------------------ AI check
  function renderAi(r) {
    const ai = r.ai;
    if (!ai) return;
    $("aiCard").classList.remove("hidden");
    const box = $("aiBox");
    box.textContent = "";
    const sure = ai.food_confidence !== null && ai.food_confidence !== undefined ? " (" + Math.round(ai.food_confidence * 100) + "% sure)" : "";
    box.appendChild(el("div", "", "Food product: " + (ai.is_food === true ? "Yes" : (ai.is_food === false ? "No" : "Not sure")) + sure));
    if (ai.category_label) box.appendChild(el("div", "", "Type of product: " + ai.category_label));
    if (ai.product_name) box.appendChild(el("div", "", "Product: " + ai.product_name + (ai.brand ? " (" + ai.brand + ")" : "")));
    if (ai.reason) box.appendChild(el("div", "up-muted", ai.reason));
    if (ai.applied && ai.applied.length) {
      box.appendChild(el("div", "", "The AI helped read these items (marked \"Please check\", because OCR could not read them well):"));
      const list = el("ul", "ai-list");
      ai.applied.forEach(function (name) { list.appendChild(el("li", "", name)); });
      box.appendChild(list);
    }
    (ai.notes || []).forEach(function (n) { box.appendChild(el("div", "up-muted", n)); });
  }

  // ------------------------------------------------------------ inspector review
  let chosen = "";
  function showChoice() {
    $("chooseGood").className = "choice" + (chosen === "verified" ? " on-good" : "");
    $("chooseBad").className = "choice" + (chosen === "not_verified" ? " on-bad" : "");
  }

  function renderReview(r) {
    const review = r.review || {};
    const box = $("reviewStatus");
    box.textContent = "";
    if (review.status === "reviewed" && review.decision) {
      box.appendChild(makeDecisionMark(review.decision));
      const who = (review.reviewed_by_name || review.reviewed_by || "an inspector");
      box.appendChild(el("div", "up-muted", "By " + who + (review.reviewed_at ? " on " + when(review.reviewed_at) : "")));
      if (review.comment) box.appendChild(el("div", "", "Inspector comment: " + review.comment));
    } else if (review.status === "reviewed") {
      box.textContent = "Reviewed" + (review.reviewed_by ? " by " + review.reviewed_by : "") + ".";
      if (review.review_note) box.appendChild(el("div", "", review.review_note));
    } else {
      box.textContent = isInspector
        ? "This product has not been reviewed yet."
        : "Not reviewed yet. An inspector will look at it and the result will show here.";
    }
    if (!isInspector) return;

    $("reviewForm").classList.remove("hidden");
    if (review.decision) {
      chosen = review.decision;
      $("reviewComment").value = review.comment || "";
      showChoice();
    }
    $("chooseGood").addEventListener("click", function () { chosen = "verified"; showChoice(); });
    $("chooseBad").addEventListener("click", function () { chosen = "not_verified"; showChoice(); });
    $("reviewBtn").addEventListener("click", async function () {
      $("reviewErr").textContent = "";
      $("reviewOk").textContent = "";
      if (!chosen) { $("reviewErr").textContent = "Please choose Verified (green tick) or Not verified (red dot)."; return; }
      const res = await apiSend("POST", "inspectorReview", id, { decision: chosen, comment: $("reviewComment").value });
      if (!res.ok) { $("reviewErr").textContent = res.error; return; }
      $("reviewOk").textContent = "Review saved.";
      renderReviewStatusOnly(res.data);
    });
  }
  function renderReviewStatusOnly(r) {
    const review = r.review || {};
    const box = $("reviewStatus");
    box.textContent = "";
    box.appendChild(makeDecisionMark(review.decision));
    box.appendChild(el("div", "up-muted", "By " + (review.reviewed_by_name || review.reviewed_by || "") +
      (review.reviewed_at ? " on " + when(review.reviewed_at) : "")));
    if (review.comment) box.appendChild(el("div", "", "Inspector comment: " + review.comment));
  }

  // ------------------------------------------------------------ the customer's comment
  function renderComment(r, mine) {
    const customerScan = r.uploaded_by && r.uploaded_by.role === "customer";
    if (!customerScan) { $("commentCard").classList.add("hidden"); return; }
    if (isInspector) {
      $("commentTitle").textContent = "Customer comment";
      const read = $("commentRead");
      read.classList.remove("hidden");
      read.textContent = r.customer_comment
        ? r.customer_comment + "  (" + (r.uploaded_by.name || r.uploaded_by.user_id) + ")"
        : "The customer has not written a comment.";
      return;
    }
    $("commentForm").classList.remove("hidden");
    $("commentInput").value = r.customer_comment || "";
    $("commentBtn").addEventListener("click", async function () {
      $("commentErr").textContent = "";
      $("commentOk").textContent = "";
      const res = await apiSend("POST", "scanComment", id, { comment: $("commentInput").value });
      if (!res.ok) { $("commentErr").textContent = res.error; return; }
      $("commentOk").textContent = res.data.customer_comment ? "Comment saved." : "Comment removed.";
    });
  }

  // ------------------------------------------------------------ rename the product
  $("nameBtn").addEventListener("click", async function () {
    $("nameMsg").textContent = "";
    const res = await apiSend("POST", "scanName", id, { product_name: $("nameInput").value });
    if (!res.ok) { $("nameMsg").style.color = "#b3261e"; $("nameMsg").textContent = res.error; return; }
    $("nameMsg").style.color = "#14583c";
    $("nameMsg").textContent = "Name saved.";
    $("productName").textContent = res.data.product_name;
    if (!isInspector) loadAlternatives();   // better suggestions with the right name
  });

  // ------------------------------------------------------------ alternatives (customer)
  function gradeBadge(letter) {
    return el("span", "grade grade-" + letter, letter);
  }

  function card(entry, linkUrl) {
    const root = linkUrl ? document.createElement("a") : document.createElement("div");
    root.className = "alt-card";
    if (linkUrl) { root.href = linkUrl; root.target = "_blank"; root.rel = "noopener"; }
    if (entry.image_url) {
      const img = document.createElement("img");
      img.src = entry.image_url;
      img.alt = entry.name;
      img.loading = "lazy";
      root.appendChild(img);
    } else {
      root.appendChild(el("div", "alt-ph", (entry.name || "?").charAt(0).toUpperCase()));
    }
    const body = el("div", "alt-body");
    if (entry.source === "ai") body.appendChild(el("div", "alt-tag", "AI suggestion"));
    body.appendChild(el("div", "alt-name", entry.name));
    if (entry.brand) body.appendChild(el("div", "alt-brand", entry.brand));
    const row = el("div");
    if (entry.grade) row.appendChild(gradeBadge(entry.grade));
    if (entry.score !== undefined && entry.score !== null) {
      row.appendChild(el("span", "alt-brand", (entry.grade ? "  " : "") + "Label score " + entry.score + "/100"));
    }
    body.appendChild(row);
    if (entry.verified_by) body.appendChild(el("div", "alt-tag", "\u2713 Verified by " + entry.verified_by));
    if (entry.why) body.appendChild(el("div", "alt-why", entry.why));
    if (entry.links && entry.links.length) {
      const shops = el("div", "shop-links");
      entry.links.forEach(function (l) {
        const a = el("a", "", l.label);
        a.href = l.url;
        a.target = "_blank";
        a.rel = "noopener";
        shops.appendChild(a);
      });
      body.appendChild(shops);
    }
    root.appendChild(body);
    return root;
  }

  async function loadAlternatives() {
    const box = $("altBox");
    box.textContent = "";
    box.appendChild(el("p", "up-muted", "Looking for healthier products..."));
    const res = await apiGet("alternatives", id);
    box.textContent = "";
    if (!res.ok) { box.appendChild(el("p", "up-muted", "No alternatives available for this product.")); return; }
    const data = res.data || {};

    if (data.identified && data.identified.name) {
      const guess = el("div", "guess");
      if (data.identified.image_url) {
        const pic = document.createElement("img");
        pic.src = data.identified.image_url;
        pic.alt = "";
        guess.appendChild(pic);
      }
      const text = el("div");
      text.appendChild(el("div", "", "We think this product is: " + data.identified.name +
        (data.identified.brand ? " (" + data.identified.brand + ")" : "")));
      const how = data.identified.source === "barcode" ? "Recognised from its barcode number."
        : "Taken from the name read on the label." + (data.category ? " Type: " + data.category.label + "." : "");
      text.appendChild(el("div", "alt-why", how));
      if (data.your_grade) {
        const g = el("div", "alt-why", "Its nutrition grade: ");
        g.appendChild(gradeBadge(data.your_grade.grade));
        text.appendChild(g);
      }
      guess.appendChild(text);
      box.appendChild(guess);
    }

    if (data.healthier && data.healthier.length) {
      box.appendChild(el("h3", "alt-title", "Healthier options"));
      const grid = el("div", "alt-grid");
      data.healthier.forEach(function (h) { grid.appendChild(card(h, h.url)); });
      box.appendChild(grid);
    }
    if (data.verified && data.verified.length) {
      box.appendChild(el("h3", "alt-title", "Verified by inspectors"));
      const grid = el("div", "alt-grid");
      data.verified.forEach(function (v) { grid.appendChild(card(v, "")); });
      box.appendChild(grid);
    }
    if (data.ai_suggestions && data.ai_suggestions.length) {
      box.appendChild(el("h3", "alt-title", "AI suggestions" + (data.category ? " (" + data.category.label + ")" : "")));
      const grid = el("div", "alt-grid");
      data.ai_suggestions.forEach(function (item) { grid.appendChild(card(item, "")); });
      box.appendChild(grid);
    }
    if (data.ai_note) box.appendChild(el("p", "alt-why", data.ai_note));
    if (!(data.healthier && data.healthier.length) && !(data.verified && data.verified.length) &&
        !(data.ai_suggestions && data.ai_suggestions.length)) {
      box.appendChild(el("p", "up-muted", "No healthier alternatives found for this product yet."));
    }
    (data.notes || []).forEach(function (n) { box.appendChild(el("p", "alt-why", n)); });
    if (data.online_error) box.appendChild(el("p", "alt-why", "Details: " + data.online_error));
    if (data.ai_error) box.appendChild(el("p", "alt-why", "Details: " + data.ai_error));
  }

  // ------------------------------------------------------------ PDF + start
  $("pdfBtn").addEventListener("click", async function () {
    const out = $("pdfMsg");
    out.textContent = "";
    const res = await apiDownload("report", id, "verilabel-report-" + id + ".pdf");
    if (!res.ok) out.textContent = res.error;
  });

  async function load() {
    if (!id) { loading.classList.add("hidden"); msg.textContent = "No scan found. Please upload a photo first."; return; }
    const res = await apiGet("scan", id);
    if (!res.ok) { loading.classList.add("hidden"); msg.textContent = res.error; return; }
    render(res.data);
    if (!isInspector) loadAlternatives();
  }
  load();
})();
