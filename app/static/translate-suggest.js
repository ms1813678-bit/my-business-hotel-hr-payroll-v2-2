/* Pre-fills the two other languages of a multilingual entry with a suggestion from the local server.
   Suggestions only fill fields that are empty (or still hold an untouched earlier suggestion), are
   marked for review, and are never saved by this script. Saving still needs all three languages. */
(function () {
  function langOf(t) {
    if (/[\u0600-\u06FF]/.test(t)) return 'ar';
    if (/[\u4E00-\u9FFF]/.test(t)) return 'zh';
    if (/[A-Za-z]/.test(t)) return 'en';
    return '';
  }
  function clearNote(inp) {
    inp.classList.remove('tr-auto');
    inp.dataset.trAuto = '';
    var n = inp.nextElementSibling;
    if (n && n.classList.contains('tr-note')) n.remove();
  }
  function setup(form) {
    var fields = Array.prototype.slice.call(form.querySelectorAll('input[data-tr-kind]'));
    if (!fields.length) return;
    var tokenEl = form.querySelector('input[name="csrf_token"]');
    var note = form.getAttribute('data-label') || '';
    var seq = {};
    fields.forEach(function (inp) {
      inp.addEventListener('input', function () { clearNote(inp); });
      inp.addEventListener('change', function () {
        var text = inp.value.trim();
        var src = inp.dataset.trLang;
        if (!text || !tokenEl || langOf(text) !== src) return;
        var group = inp.dataset.trGroup || '';
        var targets = fields.filter(function (f) {
          return f !== inp && (f.dataset.trGroup || '') === group && f.dataset.trKind === inp.dataset.trKind &&
            f.dataset.trLang !== src && (f.value.trim() === '' || f.dataset.trAuto === '1');
        });
        if (!targets.length) return;
        var id = (seq[group] = (seq[group] || 0) + 1);
        var body = new URLSearchParams();
        body.set('csrf_token', tokenEl.value);
        body.set('text', text);
        body.set('source', src);
        body.set('kind', inp.dataset.trKind);
        fetch('/translate-suggest', { method: 'POST', body: body, credentials: 'same-origin' })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (data) {
            if (!data || !data.suggestions || seq[group] !== id || inp.value.trim() !== text) return;
            targets.forEach(function (f) {
              var v = data.suggestions[f.dataset.trLang];
              if (typeof v !== 'string' || !v || langOf(v) !== f.dataset.trLang) return;
              if (!(f.value.trim() === '' || f.dataset.trAuto === '1')) return;
              f.value = v;
              f.dataset.trAuto = '1';
              f.classList.add('tr-auto');
              var n = f.nextElementSibling;
              if (!(n && n.classList.contains('tr-note')) && note) {
                n = document.createElement('small');
                n.className = 'tr-note';
                n.textContent = note;
                f.insertAdjacentElement('afterend', n);
              }
            });
          })
          .catch(function () { /* model asleep or offline: the fields stay as they are */ });
      });
    });
  }
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('form').forEach(setup);
    // A saved Arabic name carried as data-tr-run asks for its suggestion once, when the page opens.
    document.querySelectorAll('input[data-tr-run]').forEach(function (inp) {
      inp.dispatchEvent(new Event('change'));
    });
  });
})();
