(function () {
  const user = requireLogin(["inspector"]);
  if (!user) return;
  renderNavbar("inspector_mine");

  const MAX_MB = 10;
  const MAX_PHOTOS = 4;
  const ALLOWED = ["image/jpeg", "image/png"];
  const WAIT_SECONDS = 600;
  const chosen = [];
  const $ = function (n) { return document.getElementById(n); };

  function showError(text) { $("msg").textContent = text; }

  function drawPhotos() {
    const grid = $("photoGrid");
    while (grid.firstChild) grid.removeChild(grid.firstChild);
    chosen.forEach(function (it, index) {
      const tile = document.createElement("div");
      tile.className = "photo-tile";
      const img = document.createElement("img");
      img.src = it.url;
      img.alt = "Photo " + (index + 1);
      tile.appendChild(img);
      tile.appendChild(mk("span", "photo-label", "Photo " + (index + 1)));
      const remove = mk("button", "photo-remove", "\u00d7");
      remove.type = "button";
      remove.setAttribute("aria-label", "Remove photo " + (index + 1));
      remove.addEventListener("click", function () {
        URL.revokeObjectURL(it.url);
        chosen.splice(index, 1);
        $("msg").textContent = "";
        drawPhotos();
      });
      tile.appendChild(remove);
      grid.appendChild(tile);
    });
    $("photoCount").textContent = chosen.length ? chosen.length + " of " + MAX_PHOTOS + " photos added" : "No photos added yet.";
    $("uploadBtn").disabled = chosen.length === 0;
  }

  function addFiles(files) {
    $("msg").textContent = "";
    Array.prototype.forEach.call(files || [], function (file) {
      if (!file) return;
      if (chosen.length >= MAX_PHOTOS) { showError("You can add at most " + MAX_PHOTOS + " photos of one product."); return; }
      if (ALLOWED.indexOf(file.type) === -1) { showError("Please choose JPG or PNG images only."); return; }
      if (file.size > MAX_MB * 1024 * 1024) { showError(file.name + " is larger than " + MAX_MB + " MB."); return; }
      chosen.push({ file: file, url: URL.createObjectURL(file) });
    });
    drawPhotos();
  }

  $("cameraBtn").addEventListener("click", function () {
    if (typeof openCamera !== "function") { showError("Camera file is missing."); return; }
    openCamera(function (file) { addFiles([file]); }, showError);
  });
  $("fileBtn").addEventListener("click", function () { $("fileInput").click(); });
  $("fileInput").addEventListener("change", function (e) { addFiles(e.target.files); $("fileInput").value = ""; });

  $("uploadBtn").addEventListener("click", async function () {
    $("msg").textContent = "";
    if (chosen.length === 0) { showError("Please add at least one photo first."); return; }
    $("uploadBtn").disabled = true;
    $("uploadBtn").textContent = "Uploading...";
    const timeout = new Promise(function (resolve) {
      setTimeout(function () { resolve({ ok: false, error: "The check is taking too long. Please try again, or use fewer photos." }); }, WAIT_SECONDS * 1000);
    });
    let res;
    try {
      res = await Promise.race([apiUploadProduct(chosen.map(function (it) { return it.file; })), timeout]);
    } catch (err) {
      res = { ok: false, error: "Upload failed: " + (err && err.message ? err.message : err) };
    }
    if (!res || !res.ok) {
      $("uploadBtn").textContent = "Check this product";
      $("uploadBtn").disabled = chosen.length === 0;
      showError((res && res.error) || "Upload failed. Please try again.");
      return;
    }
    const scanId = res.data && (res.data.scan_id || res.data.id);
    window.location.href = CONFIG.PAGES.progress + "?id=" + encodeURIComponent(scanId);
  });

  // ---------------------------------------------------------------- my checks
  function td(tr, text) {
    const c = document.createElement("td");
    c.textContent = text;
    tr.appendChild(c);
    return c;
  }
  function showEmpty() {
    $("tableWrap").classList.add("hidden");
    $("clearBtn").classList.add("hidden");
    $("emptyBox").classList.remove("hidden");
  }
  async function removeOne(s, tr) {
    if (!window.confirm("Delete this check?\n\nIf you have not reviewed it yet it is deleted for good, photos included. A reviewed check is only removed from your list because your daily report keeps it.")) return;
    $("listMsg").textContent = "";
    const res = await apiSend("DELETE", "scan", s.scan_id || s.id);
    if (!res.ok) { $("listMsg").textContent = res.error; return; }
    tr.remove();
    if (!$("listBody").children.length) showEmpty();
  }
  async function loadMine() {
    $("listBody").textContent = "";
    const res = await apiGet("inspectorMyScans");
    $("loading").classList.add("hidden");
    if (!res.ok) { $("listMsg").textContent = res.error; return; }
    const list = asList(res.data, "scans");
    if (list.length === 0) { showEmpty(); return; }
    $("emptyBox").classList.add("hidden");
    $("tableWrap").classList.remove("hidden");
    $("clearBtn").classList.remove("hidden");
    const body = $("listBody");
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
      td(tr, scanName(s));
      td(tr, fmtDate(s.created_at));
      const score = scanScore(s);
      td(tr, score === null ? "N/A" : score + "/100");
      const st = document.createElement("td");
      st.appendChild(mk("span", "st-badge " + statusClass(s.status), STATUS_LABELS[s.status] || s.status));
      tr.appendChild(st);
      const rv = document.createElement("td");
      const review = s.review || {};
      if (review.status === "reviewed" && review.decision) {
        rv.appendChild(makeDecisionMark(review.decision));
        if (review.comment) rv.appendChild(mk("div", "st-comment", "\u201c" + review.comment + "\u201d"));
      } else {
        rv.appendChild(mk("span", "st-small", s.status === "done" ? "Not reviewed yet" : "-"));
      }
      tr.appendChild(rv);
      const open = document.createElement("td");
      open.style.whiteSpace = "nowrap";
      if (s.status === "done" || s.status === "low_quality") {
        const a = mk("a", "st-btn st-btn-small", s.status === "done" && !isReviewed(s) ? "Review" : "Open");
        a.style.textDecoration = "none";
        a.style.display = "inline-block";
        a.href = CONFIG.PAGES.result + "?id=" + encodeURIComponent(s.scan_id || s.id);
        open.appendChild(a);
      }
      if (s.status !== "queued" && s.status !== "processing") {
        const del = mk("button", "st-btn st-btn-light st-btn-small", "Delete");
        del.type = "button";
        del.style.marginLeft = "8px";
        del.addEventListener("click", function () { removeOne(s, tr); });
        open.appendChild(del);
      }
      tr.appendChild(open);
      body.appendChild(tr);
    });
  }
  $("clearBtn").addEventListener("click", async function () {
    if (!window.confirm("Clear all your own checks?\n\nUnreviewed ones are deleted for good, reviewed ones are only removed from your list.")) return;
    $("listMsg").textContent = "";
    const res = await apiSend("POST", "clearHistory", null, { scope: "mine" });
    if (!res.ok) { $("listMsg").textContent = res.error; return; }
    loadMine();
  });
  drawPhotos();
  loadMine();
})();
