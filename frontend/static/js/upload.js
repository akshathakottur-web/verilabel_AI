(function () {
  // Only customers can use this page. These two helpers come from layout.js.
  if (typeof requireLogin === "function") {
    const user = requireLogin(["customer"]);
    if (!user) return;
  }
  if (typeof renderNavbar === "function") renderNavbar("upload");

  const MAX_MB = 10;
  const MAX_PHOTOS = 4;
  const ALLOWED = ["image/jpeg", "image/png"];
  const WAIT_SECONDS = 600;   // 10 minutes: with no background worker the server answers only when the AI is finished
  const chosen = [];   // each item: { file, url }

  const cameraBtn = document.getElementById("cameraBtn");
  const fileBtn = document.getElementById("fileBtn");
  const fileInput = document.getElementById("fileInput");
  const photoGrid = document.getElementById("photoGrid");
  const photoCount = document.getElementById("photoCount");
  const uploadBtn = document.getElementById("uploadBtn");
  const msg = document.getElementById("msg");

  function showError(text) { msg.textContent = text; }

  function resetButton() {
    uploadBtn.textContent = "Check this product";
    uploadBtn.disabled = chosen.length === 0;
  }

  // Draws the small photo tiles again after any change.
  function drawPhotos() {
    while (photoGrid.firstChild) photoGrid.removeChild(photoGrid.firstChild);
    chosen.forEach(function (item, index) {
      const tile = document.createElement("div");
      tile.className = "photo-tile";

      const img = document.createElement("img");
      img.src = item.url;
      img.alt = "Photo " + (index + 1) + " of the product";
      tile.appendChild(img);

      const label = document.createElement("span");
      label.className = "photo-label";
      label.textContent = "Photo " + (index + 1);
      tile.appendChild(label);

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "photo-remove";
      remove.setAttribute("aria-label", "Remove photo " + (index + 1));
      remove.textContent = "\u00d7";
      remove.addEventListener("click", function () {
        URL.revokeObjectURL(item.url);
        chosen.splice(index, 1);
        msg.textContent = "";
        drawPhotos();
      });
      tile.appendChild(remove);
      photoGrid.appendChild(tile);
    });
    photoCount.textContent = chosen.length
      ? chosen.length + " of " + MAX_PHOTOS + " photos added"
      : "No photos added yet.";
    uploadBtn.disabled = chosen.length === 0;
  }

  // Called for the camera photo and for every chosen file.
  function addFiles(files) {
    msg.textContent = "";
    Array.prototype.forEach.call(files || [], function (file) {
      if (!file) return;
      if (chosen.length >= MAX_PHOTOS) {
        showError("You can add at most " + MAX_PHOTOS + " photos of one product.");
        return;
      }
      if (ALLOWED.indexOf(file.type) === -1) {
        showError("Please choose JPG or PNG images only.");
        return;
      }
      if (file.size > MAX_MB * 1024 * 1024) {
        showError(file.name + " is larger than " + MAX_MB + " MB. Please choose a smaller photo.");
        return;
      }
      chosen.push({ file: file, url: URL.createObjectURL(file) });
    });
    drawPhotos();
  }

  cameraBtn.addEventListener("click", function () {
    if (typeof openCamera !== "function") {
      showError("Camera file is missing. Check that /static/js/camera.js loads.");
      return;
    }
    openCamera(function (file) { addFiles([file]); }, showError);
  });

  fileBtn.addEventListener("click", function () { fileInput.click(); });
  fileInput.addEventListener("change", function (e) {
    addFiles(e.target.files);
    fileInput.value = "";   // lets the same photo be chosen again after removing it
  });

  uploadBtn.addEventListener("click", async function () {
    msg.textContent = "";
    if (chosen.length === 0) { showError("Please add at least one photo first."); return; }
    if (typeof apiUploadProduct !== "function") {
      showError("apiUploadProduct is missing in api.js.");
      return;
    }

    uploadBtn.disabled = true;
    uploadBtn.textContent = "Uploading...";

    // Never wait forever: give up after WAIT_SECONDS and say what to do.
    const timeout = new Promise(function (resolve) {
      setTimeout(function () {
        resolve({ ok: false, error: "The check is taking too long. Please try again, or use fewer or smaller photos." });
      }, WAIT_SECONDS * 1000);
    });

    let res;
    try {
      const files = chosen.map(function (item) { return item.file; });
      res = await Promise.race([apiUploadProduct(files), timeout]);
    } catch (err) {
      res = { ok: false, error: "Upload failed: " + (err && err.message ? err.message : err) };
    }

    if (!res || !res.ok) {
      resetButton();
      showError((res && res.error) || "Upload failed. Please try again.");
      return;
    }

    const scanId = res.data && (res.data.scan_id || res.data.id);
    if (!scanId) {
      resetButton();
      showError("The server did not return a scan id.");
      return;
    }

    const page = (typeof CONFIG !== "undefined" && CONFIG.PAGES && CONFIG.PAGES.progress)
      ? CONFIG.PAGES.progress
      : "/app/progress/";
    window.location.href = page + "?id=" + encodeURIComponent(scanId);
  });

  drawPhotos();
})();
