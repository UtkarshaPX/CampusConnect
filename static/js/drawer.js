(function () {
  var openBtn = document.getElementById("drawer-open");
  var drawer = document.getElementById("account-drawer");
  var overlay = document.getElementById("drawer-overlay");
  var closeBtn = document.getElementById("drawer-close");
  if (!openBtn || !drawer || !overlay) return;

  function open() {
    drawer.classList.add("open");
    overlay.hidden = false;
    drawer.setAttribute("aria-hidden", "false");
    openBtn.setAttribute("aria-expanded", "true");
    document.body.classList.add("no-scroll");
    drawer.focus();
  }
  function close() {
    drawer.classList.remove("open");
    overlay.hidden = true;
    drawer.setAttribute("aria-hidden", "true");
    openBtn.setAttribute("aria-expanded", "false");
    document.body.classList.remove("no-scroll");
    openBtn.focus();
  }
  openBtn.addEventListener("click", function () {
    drawer.classList.contains("open") ? close() : open();
  });
  closeBtn.addEventListener("click", close);
  overlay.addEventListener("click", close);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && drawer.classList.contains("open")) close();
  });
})();
