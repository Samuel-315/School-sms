/* Light / Dark / Auto theme. Runs in <head> so the page never flashes the wrong colours. */
(function () {
  var KEY = 'theme', root = document.documentElement, modes = ['auto', 'light', 'dark'];
  function get() { try { var v = localStorage.getItem(KEY); return v === 'light' || v === 'dark' ? v : 'auto'; } catch (e) { return 'auto'; } }
  function apply(m) {
    if (m === 'auto') root.removeAttribute('data-theme'); else root.setAttribute('data-theme', m);
    var names = { auto: 'Auto', light: 'Light', dark: 'Dark' };
    var next = modes[(modes.indexOf(m) + 1) % 3];
    document.querySelectorAll('[data-theme-toggle]').forEach(function (b) {
      b.setAttribute('aria-label', 'Colour scheme: ' + names[m] + '. Switch to ' + names[next]);
      b.title = 'Colour scheme: ' + names[m] + ' (click for ' + names[next] + ')';
      var l = b.querySelector('.thl'); if (l) l.textContent = names[m];
    });
  }
  apply(get());
  document.addEventListener('DOMContentLoaded', function () {
    apply(get());
    document.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('[data-theme-toggle]'); if (!b) return;
      var m = modes[(modes.indexOf(get()) + 1) % 3];
      try { if (m === 'auto') localStorage.removeItem(KEY); else localStorage.setItem(KEY, m); } catch (x) {}
      apply(m);
    });
  });
})();
