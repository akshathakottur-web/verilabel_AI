(function () {
  const user = requireLogin(["customer", "inspector"]);
  if (!user) return;
  renderNavbar(user.role === "inspector" ? "inspector_mine" : "upload");
  const tryAgain = document.getElementById("tryAgain");
  if (tryAgain && user.role === "inspector") tryAgain.href = CONFIG.PAGES.inspector_mine;

  const id = new URLSearchParams(window.location.search).get("id");
  const statusText = document.getElementById("statusText");
  const msg = document.getElementById("msg");
  const failActions = document.getElementById("failActions");
  const ORDER = ["queued", "processing", "done"];
  const MAX_TRIES = 300; // 300 checks x 2 seconds = 10 minutes (several photos take a while)
  let tries = 0;

  function fail(text) {
    statusText.textContent = "";
    msg.textContent = text;
    failActions.classList.remove("hidden");
  }

  function markStep(status) {
    const current = ORDER.indexOf(status);
    ORDER.forEach(function (name, index) {
      const li = document.getElementById("step-" + name);
      li.className = index < current ? "done" : (index === current ? "active" : "");
    });
  }

  async function check() {
    tries++;
    const res = await apiGet("scan", id);
    if (!res.ok) return fail(res.error);

    const status = res.data.status;
    markStep(status);

    if (status === "done" || status === "low_quality") {
      window.location.replace(CONFIG.PAGES.result + "?id=" + encodeURIComponent(id));
      return;
    }
    if (status === "not_food") {
      const why = res.data.ai && res.data.ai.reason ? " (" + res.data.ai.reason + ")" : "";
      return fail("This does not look like a packaged food product." + why + " Please upload photos of a food product.");
    }
    if (status === "failed") return fail("We could not read this photo. Please try another one.");
    if (tries >= MAX_TRIES) return fail("This is taking too long. Please try again in a few minutes.");
    setTimeout(check, 2000);
  }

  if (!id) return fail("No scan selected. Please upload a photo first.");
  check();
})();