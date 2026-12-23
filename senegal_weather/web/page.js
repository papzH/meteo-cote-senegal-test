(function () {
  var made = +document.body.getAttribute('data-etabli') * 1000, limit = +document.body.getAttribute('data-limite') * 1000;
  // An old page must never pass for today's: past the limit, every level and message is hidden.
  function check() {
    var now = Date.now();
    if (now > limit || now < made - 36e5) document.documentElement.className = 'perime';
    var parts = document.querySelectorAll('[data-fin]');
    for (var i = 0; i < parts.length; i++)
      if (now > +parts[i].getAttribute('data-fin') * 1000) parts[i].className += ' perime';
  }
  function refresh() {
    check();
    try {
      var last = +sessionStorage.getItem('relu') || 0;
      if (Date.now() - made > 18e5 && Date.now() - last > 6e5 && navigator.onLine) {
        sessionStorage.setItem('relu', Date.now()); location.reload();
      }
    } catch (e) {}
  }
  check(); setInterval(check, 60000);
  window.addEventListener('pageshow', refresh);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });

  // WhatsApp links carry text only. Phones can hand the MP3 itself to WhatsApp through the share sheet.
  var files = {};
  function send(button) {
    var src = button.getAttribute('data-audio'), label = button.querySelector('span'), file = files[src];
    function fallback() { location.href = button.getAttribute('data-lien'); }
    function share() {
      return navigator.share({ files: [file], text: button.getAttribute('data-texte') }).catch(function (e) {
        if (e.name === 'AbortError') return;                       // the person closed the share sheet
        if (e.name === 'NotAllowedError' && !button.again) {       // slow network: the tap is too old
          button.again = true; label.textContent = 'Audio prêt. Touchez encore pour envoyer'; return;
        }
        fallback();
      });
    }
    if (file) return share();
    if (!navigator.canShare || !window.File || !window.fetch) return fallback();
    label.textContent = "Préparation de l'audio…";
    fetch(src).then(function (r) { if (!r.ok) throw r; return r.blob(); }).then(function (blob) {
      file = files[src] = new File([blob], src.split('/').pop(), { type: 'audio/mpeg' });
      label.textContent = "Envoyer l'audio sur WhatsApp";
      return navigator.canShare({ files: [file] }) ? share() : fallback();
    }).catch(fallback);
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest ? e.target.closest('button[data-audio]') : null;
    if (b) send(b);
  });
})();
