// The front door's only script: Copy buttons (the authenticator key, the recovery codes).
document.addEventListener("click", function (e) {
  var btn = e.target.closest("[data-copy]");
  if (!btn || !navigator.clipboard) return;
  navigator.clipboard.writeText(btn.dataset.copy).then(function () {
    var old = btn.textContent;
    btn.textContent = document.body.dataset.copied;
    setTimeout(function () { btn.textContent = old; }, 1500);
  }, function () {});
});
