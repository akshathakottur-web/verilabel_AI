(function () {
  const user = requireLogin(["customer"]);
  if (!user) return;
  renderNavbar("history");

  const $ = function (n) { return document.getElementById(n); };
  const CONFIRM_ONE = "Remove this product from your history?\n\n" +
    "If an inspector has not reviewed it yet, it is deleted for good, photos included.\n" +
    "If an inspector already reviewed it, it is only removed from your list (the inspector keeps their record).";
  const CONFIRM_ALL = "Clear your whole history?\n\n" +
    "Products no inspector has reviewed are deleted for good, photos included. Reviewed products are only removed from your list.";

  function cell(tr, text) {
    const td = document.createElement("td");
    td.textContent = text;
    tr.appendChild(td);
    return td;
  }

  function showEmpty() {
    $("tableWrap").classList.add("hidden");
    $("clearBtn").classList.add("hidden");
    $("emptyBox").classList.remove("hidden");
  }

  async function removeOne(s, tr) {
    if (!window.confirm(CONFIRM_ONE)) return;
    $("msg").textContent = "";
    const res = await apiSend("DELETE", "scan", s.scan_id || s.id);
    if (!res.ok) { $("msg").textContent = res.error; return; }
    tr.remove();
    if (!$("historyBody").children.length) showEmpty();
  }

  function draw(list) {
    const body = $("historyBody");
    body.textContent = "";
    if (list.length === 0) { showEmpty(); return; }
    $("emptyBox").classList.add("hidden");
    $("tableWrap").classList.remove("hidden");
    $("clearBtn").classList.remove("hidden");

    list.forEach(function (s) {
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

      cell(tr, fmtDate(s.created_at));
      cell(tr, scanName(s));
      const score = scanScore(s);
      cell(tr, score === null ? "N/A" : score + "/100");

      const st = document.createElement("td");
      st.appendChild(mk("span", "st-badge " + statusClass(s.status), STATUS_LABELS[s.status] || s.status));
      tr.appendChild(st);

      const rv = document.createElement("td");
      const review = s.review || {};
      if (review.status === "reviewed" && review.decision) {
        rv.appendChild(makeDecisionMark(review.decision));
        rv.appendChild(mk("div", "st-small", reviewLine(s)));
        if (review.comment) rv.appendChild(mk("div", "st-comment", "\u201c" + review.comment + "\u201d"));
      } else if (isReviewed(s)) {
        rv.appendChild(mk("span", "st-badge good", "Reviewed"));
        rv.appendChild(mk("div", "st-small", reviewLine(s)));
        const note = reviewNote(s);
        if (note) rv.appendChild(mk("div", "st-comment", note));
      } else {
        rv.appendChild(mk("span", "st-small", "Not reviewed yet"));
      }
      tr.appendChild(rv);

      const mine = document.createElement("td");
      mine.appendChild(mk("div", "st-comment", s.customer_comment || "-"));
      tr.appendChild(mine);

      const actions = document.createElement("td");
      actions.style.whiteSpace = "nowrap";
      const a = mk("a", "", "View");
      a.href = CONFIG.PAGES.result + "?id=" + encodeURIComponent(s.scan_id || s.id);
      actions.appendChild(a);
      const del = mk("button", "st-btn st-btn-light st-btn-small", "Delete");
      del.type = "button";
      del.style.marginLeft = "10px";
      del.addEventListener("click", function () { removeOne(s, tr); });
      actions.appendChild(del);
      tr.appendChild(actions);
      body.appendChild(tr);
    });
  }

  async function load() {
    const res = await apiGet("scans");
    $("loading").classList.add("hidden");
    if (!res.ok) { $("msg").textContent = res.error; return; }
    const list = asList(res.data, "scans").slice().sort(function (a, b) {
      return new Date(b.created_at) - new Date(a.created_at);
    });
    draw(list);
  }

  $("clearBtn").addEventListener("click", async function () {
    if (!window.confirm(CONFIRM_ALL)) return;
    $("msg").textContent = "";
    const res = await apiSend("POST", "clearHistory", null, { scope: "history" });
    if (!res.ok) { $("msg").textContent = res.error; return; }
    load();
  });
  load();
})();
