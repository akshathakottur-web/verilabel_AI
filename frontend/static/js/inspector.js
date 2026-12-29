(function () {
  const user = requireLogin(["inspector", "admin"]);
  if (!user) return;
  renderNavbar("inspector");

  const $ = function (n) { return document.getElementById(n); };
  let all = [];
  let tab = "pending";

  function today() {
    const d = new Date();
    const pad = function (n) { return String(n).padStart(2, "0"); };
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
  }

  // ---------------------------------------------------------------- daily report
  async function loadSummary() {
    $("reportMsg").textContent = "";
    const res = await apiGetQuery("inspectorSummary", "?date=" + encodeURIComponent($("reportDate").value));
    if (!res.ok) { $("reportMsg").textContent = res.error; return; }
    $("sumReviewed").textContent = res.data.reviewed;
    $("sumVerified").textContent = res.data.verified;
    $("sumNot").textContent = res.data.not_verified;
    $("sumWaiting").textContent = res.data.waiting_for_review;
  }
  $("reportDate").value = today();
  $("reportDate").addEventListener("change", loadSummary);
  $("reportBtn").addEventListener("click", async function () {
    $("reportMsg").textContent = "";
    const day = $("reportDate").value || today();
    const res = await apiDownloadQuery("inspectorReport", "?date=" + encodeURIComponent(day), "verilabel-daily-report-" + day + ".pdf");
    if (!res.ok) $("reportMsg").textContent = res.error;
  });

  // ---------------------------------------------------------------- customer submissions
  function td(tr, text) {
    const c = document.createElement("td");
    c.textContent = text;
    tr.appendChild(c);
    return c;
  }

  async function removeOne(s) {
    if (!window.confirm("Remove this product from YOUR list?\n\nOther inspectors and the customer still see it, and your daily report keeps it.")) return;
    $("msg").textContent = "";
    const res = await apiSend("DELETE", "scan", s.scan_id || s.id);
    if (!res.ok) { $("msg").textContent = res.error; return; }
    const id = s.scan_id || s.id;
    all = all.filter(function (x) { return (x.scan_id || x.id) !== id; });
    draw();
  }

  function draw() {
    const rows = all.filter(function (s) {
      if (tab === "pending") return !isReviewed(s);
      if (tab === "reviewed") return isReviewed(s);
      return true;
    });
    $("tabPending").className = "st-btn st-btn-small" + (tab === "pending" ? "" : " st-btn-light");
    $("tabReviewed").className = "st-btn st-btn-small" + (tab === "reviewed" ? "" : " st-btn-light");
    $("tabAll").className = "st-btn st-btn-small" + (tab === "all" ? "" : " st-btn-light");

    const body = $("listBody");
    body.textContent = "";
    $("emptyBox").classList.toggle("hidden", rows.length > 0);
    $("tableWrap").classList.toggle("hidden", rows.length === 0);
    rows.forEach(function (s) {
      const tr = document.createElement("tr");
      const pic = document.createElement("td");
      const photos = (s.images && s.images.length) ? s.images : (s.image_url ? [s.image_url] : []);
      if (photos.length) {
        const img = document.createElement("img");
        img.className = "thumb";
        img.src = photos[0];
        img.alt = "";
        pic.appendChild(img);
      }
      tr.appendChild(pic);
      td(tr, scanName(s));
      td(tr, (s.uploaded_by && (s.uploaded_by.name || s.uploaded_by.user_id)) || "");
      td(tr, fmtDate(s.created_at));
      const score = scanScore(s);
      td(tr, score === null ? "N/A" : score + "/100");
      const cc = document.createElement("td");
      cc.appendChild(mk("div", "st-comment", s.customer_comment || "-"));
      tr.appendChild(cc);

      const rv = document.createElement("td");
      const review = s.review || {};
      if (review.status === "reviewed" && review.decision) {
        rv.appendChild(makeDecisionMark(review.decision));
        rv.appendChild(mk("div", "st-small", reviewLine(s)));
        if (review.comment) rv.appendChild(mk("div", "st-comment", "\u201c" + review.comment + "\u201d"));
      } else {
        rv.appendChild(mk("span", "st-small", "Waiting"));
      }
      tr.appendChild(rv);

      const open = document.createElement("td");
      open.style.whiteSpace = "nowrap";
      const a = mk("a", "st-btn st-btn-small", isReviewed(s) ? "Open" : "Review");
      a.style.textDecoration = "none";
      a.style.display = "inline-block";
      a.href = CONFIG.PAGES.result + "?id=" + encodeURIComponent(s.scan_id || s.id);
      open.appendChild(a);
      const del = mk("button", "st-btn st-btn-light st-btn-small", "Delete");
      del.type = "button";
      del.style.marginLeft = "8px";
      del.addEventListener("click", function () { removeOne(s); });
      open.appendChild(del);
      tr.appendChild(open);
      body.appendChild(tr);
    });
  }

  ["Pending", "Reviewed", "All"].forEach(function (name) {
    $("tab" + name).addEventListener("click", function () { tab = name.toLowerCase(); draw(); });
  });

  async function load() {
    $("msg").textContent = "";
    const res = await apiGet("inspectorCustomerScans");
    $("loading").classList.add("hidden");
    if (!res.ok) { $("msg").textContent = res.error; return; }
    all = asList(res.data, "scans");
    draw();
  }
  $("clearBtn").addEventListener("click", async function () {
    if (!window.confirm("Remove every REVIEWED customer product from your list?\n\nProducts still waiting for review stay. Your daily reports keep them.")) return;
    $("msg").textContent = "";
    const res = await apiSend("POST", "clearHistory", null, { scope: "submissions" });
    if (!res.ok) { $("msg").textContent = res.error; return; }
    load();
  });
  loadSummary();
  load();
})();
