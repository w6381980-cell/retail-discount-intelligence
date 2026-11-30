/* Theme (system / light / dark), chart colours and password show/hide. */
window.Theme = (function () {
  var KEY = 'theme', root = document.documentElement, builders = {}, charts = {};
  function pref() { try { return localStorage.getItem(KEY) || 'system'; } catch (e) { return 'system'; } }
  function apply(p) {
    if (p === 'light' || p === 'dark') root.setAttribute('data-theme', p); else root.removeAttribute('data-theme');
    root.setAttribute('data-pref', p);
    var names = {system: 'System', light: 'Light', dark: 'Dark'};
    document.querySelectorAll('[data-theme-toggle]').forEach(function (b) {
      b.title = 'Theme: ' + names[p] + ' (click to change)'; b.setAttribute('aria-label', b.title);
    });
  }
  function css(n) { return getComputedStyle(root).getPropertyValue(n).trim(); }
  function tokens() {
    return {c: [1, 2, 3, 4, 5, 6].map(function (i) { return css('--c' + i); }), ink: css('--ink'),
            muted: css('--muted'), line: css('--line'), surface: css('--surface'), accent: css('--accent')};
  }
  function render(id) {
    if (typeof Chart === 'undefined' || !builders[id]) return;
    var t = tokens();
    Chart.defaults.color = t.muted; Chart.defaults.borderColor = t.line;
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    if (charts[id]) charts[id].destroy();
    charts[id] = new Chart(document.getElementById(id), builders[id](t));
  }
  function renderAll() { Object.keys(builders).forEach(render); }
  function chart(id, build) { builders[id] = build; render(id); }
  function set(p) { try { localStorage.setItem(KEY, p); } catch (e) {} apply(p); renderAll(); }
  function cycle() { var o = ['system', 'light', 'dark']; set(o[(o.indexOf(pref()) + 1) % 3]); }
  try { matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () { if (pref() === 'system') renderAll(); }); } catch (e) {}
  document.addEventListener('click', function (e) {
    if (e.target.closest('[data-theme-toggle]')) cycle();
    var pw = e.target.closest('[data-pw-toggle]');
    if (pw) { var i = pw.parentNode.querySelector('input'); var show = i.type === 'password'; i.type = show ? 'text' : 'password'; pw.textContent = show ? 'Hide' : 'Show'; }
  });
  apply(pref());
  return {chart: chart, set: set, cycle: cycle, pref: pref};
})();
