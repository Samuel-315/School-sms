(function () {
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var dlg = $('#dlg'), body = $('#dlg-body');

  // sidebar on phones
  var side = $('#side'), scrim = $('#scrim');
  function toggle(open) { side.classList.toggle('open', open); scrim.classList.toggle('open', open); }
  var menu = $('#menu'); if (menu) menu.addEventListener('click', function () { toggle(!side.classList.contains('open')); });
  if (scrim) scrim.addEventListener('click', function () { toggle(false); });

  // ---- sidebar: collapsible groups, pinned items, compact mode
  var store = { get: function (k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
                set: function (k, v) { try { window.localStorage.setItem(k, v); } catch (e) {} } };
  var uid = (document.body.getAttribute('data-uid') || 'u');
  function jget(k, d) { try { return JSON.parse(store.get(k) || '') || d; } catch (e) { return d; } }
  var state = jget('nav-groups-' + uid, {}), pins = jget('nav-pins-' + uid, []);
  $$('.sgrp').forEach(function (g) {
    var name = g.getAttribute('data-group'), open = state[name];
    if (open === undefined) open = g.hasAttribute('data-has-active') || name === 'Overview';
    if (g.hasAttribute('data-has-active')) open = true;
    function set(o) { g.classList.toggle('closed', !o); $('.sgt', g).setAttribute('aria-expanded', o ? 'true' : 'false'); }
    set(open);
    $('.sgt', g).addEventListener('click', function () { var o = g.classList.contains('closed'); set(o); state[name] = o; store.set('nav-groups-' + uid, JSON.stringify(state)); });
  });
  function drawPins() {
    var box = $('#pins'); if (!box) return;
    $$('.pinned', box).forEach(function (n) { n.remove(); });
    var any = false;
    $$('.sirow').forEach(function (r) {
      var key = $('.si', r).getAttribute('data-key'), on = pins.indexOf(key) >= 0;
      r.classList.toggle('ispin', on);
      if (on) { any = true; var c = r.cloneNode(true); c.classList.add('pinned'); box.appendChild(c); }
    });
    box.hidden = !any;
  }
  document.addEventListener('click', function (e) {
    var p = e.target.closest('.pin'); if (!p) return;
    var key = $('.si', p.parentNode).getAttribute('data-key'), i = pins.indexOf(key);
    if (i >= 0) pins.splice(i, 1); else pins.push(key);
    store.set('nav-pins-' + uid, JSON.stringify(pins)); drawPins();
  });
  drawPins();
  var sidec = $('#sidec');
  function applyCompact() { document.body.classList.toggle('compact', store.get('nav-compact') === '1'); document.body.classList.toggle('expanded', store.get('nav-compact') === '0'); }
  applyCompact();
  if (sidec) sidec.addEventListener('click', function () {
    var narrow = window.matchMedia('(max-width:1180px)').matches, compact = document.body.classList.contains('compact') || (narrow && !document.body.classList.contains('expanded'));
    store.set('nav-compact', compact ? '0' : '1'); applyCompact();
  });
  // search box: press / to jump to it
  document.addEventListener('keydown', function (e) {
    var q = $('#gq'); if (!q || e.key !== '/' || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
    e.preventDefault(); q.focus();
  });
  // banner: shrink or restore
  var hero = $('.phead.hero');
  if (hero) {
    var hb = document.createElement('button'); hb.type = 'button'; hb.className = 'herox'; hb.setAttribute('aria-label', 'Shrink or expand the banner'); hb.textContent = '\u2195';
    hero.appendChild(hb); if (store.get('hero-min') === '1') hero.classList.add('min');
    hb.addEventListener('click', function () { hero.classList.toggle('min'); store.set('hero-min', hero.classList.contains('min') ? '1' : '0'); });
  }
  // toast after a pop-up save
  function toast(msg) {
    var t = document.createElement('div'); t.className = 'toast'; t.setAttribute('role', 'status'); t.textContent = msg; document.body.appendChild(t);
    setTimeout(function () { t.classList.add('out'); }, 3200); setTimeout(function () { t.remove(); }, 3700);
  }
  try {
    var pending = window.sessionStorage.getItem('toast');
    if (pending) { window.sessionStorage.removeItem('toast'); var fl = $('.flash'); if (fl) fl.remove(); toast(pending); }
  } catch (e) {}

  // pop-up forms: load the form into a dialog, post it without leaving the page
  function openModal(url) {
    fetch(url, { headers: { 'X-Fetch': '1' }, credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw new Error(r.status); return r.text();
    }).then(function (html) {
      body.innerHTML = html; if (!dlg.open) dlg.showModal(); wireForm();
      var mh = $('.mh', body); if (mh && !$('.fullpage', mh)) { var fp = document.createElement('a'); fp.className = 'ibtn fullpage'; fp.href = url; fp.title = 'Open as a full page'; fp.setAttribute('aria-label', 'Open as a full page'); fp.innerHTML = '\u2197'; mh.insertBefore(fp, mh.lastElementChild); }
      var f = $('input:not([type=hidden]):not([type=file]), select, textarea', body); if (f) f.focus();
    }).catch(function () { window.location = url; });
  }
  function wireForm() {
    var form = $('form[data-modal-form]', body); if (!form) return;
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var btn = $('button:not([type=button])', form); if (btn) btn.disabled = true;
      fetch(form.action, { method: 'POST', body: new FormData(form), headers: { 'X-Fetch': '1' }, credentials: 'same-origin' })
        .then(function (r) { return r.json(); }).then(function (j) {
          if (j.ok) { try { window.sessionStorage.setItem('toast', j.msg || 'Saved.'); } catch (e) {} window.location = j.next; }
          else { body.innerHTML = j.html; wireForm(); var m = $('.mb', body); if (m) m.scrollTop = 0; }
        }).catch(function () { form.submit(); });
    });
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest('[data-modal]');
    if (a && dlg && dlg.showModal) { e.preventDefault(); openModal(a.getAttribute('href')); return; }
    if (e.target.closest('[data-close]') && dlg) { dlg.close(); return; }
    if (e.target.closest('[data-print]')) { window.print(); return; }
    var fx = e.target.closest('.fx'); if (fx) fx.parentNode.remove();
  });
  if (dlg) dlg.addEventListener('click', function (e) { if (e.target === dlg) dlg.close(); });

  // confirm before delete
  document.addEventListener('submit', function (e) {
    var m = e.target.getAttribute && e.target.getAttribute('data-confirm');
    if (m && !window.confirm(m)) e.preventDefault();
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('button[data-confirm]');
    if (b && !window.confirm(b.getAttribute('data-confirm'))) e.preventDefault();
  });
  // selects that reload the page
  $$('[data-autosubmit]').forEach(function (el) { el.addEventListener('change', function () { el.form.submit(); }); });

  // profile tabs
  $$('[data-tabs] .tb').forEach(function (b) {
    b.addEventListener('click', function () {
      $$('[data-tabs] .tb').forEach(function (x) { x.classList.toggle('on', x === b); });
      $$('[data-panel]').forEach(function (p) { p.hidden = p.getAttribute('data-panel') !== b.getAttribute('data-tab'); });
    });
  });

  // attendance helpers
  var att = $('#attform');
  if (att) {
    var rows = $$('tbody tr', att);
    function recount() {
      ['P', 'A', 'L', 'H'].forEach(function (c) {
        var n = $$('input[value=' + c + ']:checked', att).length, el = $('[data-count=' + c + ']'); if (el) el.textContent = n;
      });
    }
    function setAll(fn) { rows.forEach(function (r) { var v = fn(r); if (!v) return; var i = $('input[value=' + v + ']', r); if (i && !i.disabled) i.checked = true; }); recount(); }
    $$('[data-markall]').forEach(function (b) { b.addEventListener('click', function () { setAll(function () { return b.getAttribute('data-markall'); }); }); });
    var cp = $('[data-copyprev]'); if (cp) cp.addEventListener('click', function () { setAll(function (r) { return r.getAttribute('data-prev'); }); });
    att.addEventListener('change', recount);
    var find = $('#find'); if (find) find.addEventListener('input', function () {
      var q = find.value.toLowerCase(); rows.forEach(function (r) { r.hidden = q && r.getAttribute('data-name').indexOf(q) < 0; });
    });
  }
  // report remarks: optional auto-fill (nothing is saved until Save is pressed)
  var rf = $('#remfill');
  if (rf) {
    var bank = JSON.parse(rf.getAttribute('data-bank') || '{}'), kinds = { teacher_remark: "Class teacher's remark", head_remark: "Headmaster's remark", conduct: 'Conduct', interest: 'Interest' };
    $('#rf-mode').addEventListener('change', function () { $('#rf-sameBox').hidden = this.value !== 'same'; });
    var ticked = false;
    $('#rf-ticks').addEventListener('click', function () { ticked = !ticked; $$('.rf-pick').forEach(function (c) { c.checked = ticked; }); this.textContent = ticked ? 'Untick all' : 'Tick all'; });
    $('#rf-go').addEventListener('click', function () {
      var field = $('#rf-field').value, mode = $('#rf-mode').value, only = $('input[name=rf-who]:checked').value === 'ticked', skip = $('#rf-empty').checked, n = 0, counters = {};
      var set = bank[kinds[field]] || {}, same = $('#rf-same').value.trim();
      if (mode === 'same' && !same) { $('#rf-msg').textContent = 'Type or pick the remark to use first.'; return; }
      $$('.card.rem').forEach(function (card) {
        if (only && !$('.rf-pick', card).checked) return;
        var inp = $('input[name^=' + field + ']', card); if (!inp || (skip && inp.value.trim())) return;
        var text = same;
        if (mode === 'band') {
          var band = card.getAttribute('data-band'), list = (set[band] || []).concat(set['Any'] || []);
          if (!list.length) return;
          counters[band] = (counters[band] || 0) + 1; text = list[(counters[band] - 1) % list.length];
        }
        inp.value = text; n++;
      });
      $('#rf-msg').textContent = n ? ('Filled ' + n + ' pupil' + (n === 1 ? '' : 's') + '. Change any box you like, then press Save remarks.') : 'Nothing to fill. Untick "Only fill empty boxes" to replace existing remarks.';
    });
  }
  // marks: live totals
  $$('input[data-sum]').forEach(function (i) {
    i.addEventListener('input', function () {
      var id = i.getAttribute('data-sum'), t = 0, any = false;
      $$('input[data-sum="' + id + '"]').forEach(function (x) { if (x.value !== '') { t += parseFloat(x.value) || 0; any = true; } });
      var o = $('[data-total="' + id + '"]'); if (o) o.textContent = any ? (Math.round(t * 10) / 10) : '';
    });
  });
})();

if ('serviceWorker' in navigator) { window.addEventListener('load', function () { navigator.serviceWorker.register('/sw.js').catch(function () {}); }); }
