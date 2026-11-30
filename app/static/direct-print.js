/* Direct print button. Any element with data-direct-print="<export url>" fetches that export with the current session,
   hands it to /print/stage, and goes to the single confirm page. On any failure it opens the file URL instead, so the
   browser can show or print it (the old path). Nothing prints from this script. */
document.addEventListener('click', function (event) {
  var button = event.target.closest('[data-direct-print]');
  if (!button) { return; }
  event.preventDefault();
  var url = button.getAttribute('data-direct-print');
  var csrf = button.getAttribute('data-csrf') || '';
  if (url.charAt(0) !== '/' || url.charAt(1) === '/') { return; }
  button.disabled = true;
  fetch(url, { credentials: 'same-origin' }).then(function (r) {
    if (!r.ok) { throw new Error('fetch'); }
    var disposition = r.headers.get('Content-Disposition') || '';
    var match = /filename\*?=(?:UTF-8'')?"?([^";]+)/i.exec(disposition);
    var name = match ? decodeURIComponent(match[1]) : (url.split('?')[0].split('/').pop() || 'document');
    return r.blob().then(function (blob) {
      var form = new FormData();
      form.append('csrf_token', csrf);
      form.append('file', blob, name);
      return fetch('/print/stage', { method: 'POST', body: form, credentials: 'same-origin' });
    });
  }).then(function (r) {
    if (!r.ok) { throw new Error('stage'); }
    return r.json();
  }).then(function (data) {
    if (!data.confirm_url || data.confirm_url.indexOf('/print/confirm/') !== 0) { throw new Error('reply'); }
    window.location.href = data.confirm_url;
  }).catch(function () {
    button.disabled = false;
    window.open(url, '_blank');
  });
});
