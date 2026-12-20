/* host.js - owner page (loopback only). ES5 only, text-only rendering. */
(function (window, document) {
  'use strict';
  var OPA = window.OPA;
  var el = OPA.el;

  function newCode(role) {
    OPA.request('POST', '/pair-codes', { role: role }, function (err, status, data) {
      if (err || status !== 200 || !data) {
        OPA.byId('code-value').textContent = '';
        OPA.byId('code-role').textContent = 'Could not create a code (' + (err || status) + ').';
        return;
      }
      OPA.byId('code-role').textContent = role === 'reviewer'
        ? 'Reviewer code (can save or dismiss drafts):'
        : 'Desk display code (read-only):';
      OPA.byId('code-value').textContent = data.display;
      OPA.byId('code-expiry').textContent = 'Single use. Expires at ' + OPA.hhmm(data.expires_at) + '.';
    });
  }

  function loadDevices() {
    OPA.request('GET', '/devices', null, function (err, status, data) {
      var body = OPA.byId('devices');
      var i, d, btn, row;
      if (err || status !== 200 || !data) { return; }
      OPA.clear(body);
      for (i = 0; i < data.devices.length; i++) {
        d = data.devices[i];
        btn = null;
        if (!d.revoked_at) {
          btn = el('button', { type: 'button', className: 'btn', text: 'Revoke' });
          btn.onclick = revoker(d.id);
        }
        row = el('tr', null, [
          el('td', { text: d.name }),
          el('td', { text: d.role === 'viewer' ? 'desk display' : d.role }),
          el('td', { text: d.revoked_at ? 'revoked' : 'active' }),
          el('td', null, [btn])
        ]);
        body.appendChild(row);
      }
    });
  }

  function revoker(id) {
    return function () {
      OPA.request('POST', '/devices/' + id + '/revoke', {}, function () { loadDevices(); });
    };
  }

  function demo(path, label) {
    OPA.request('POST', path, {}, function (err, status, data) {
      var msg = OPA.byId('demo-msg');
      if (err || status !== 200 || !data) { msg.textContent = label + ' failed.'; return; }
      msg.textContent = data.job ? 'Demo job ' + data.job.id + ' created.' : 'Removed ' + data.deleted_jobs + ' demo job(s). Devices untouched.';
    });
  }

  OPA.byId('code-reviewer').onclick = function () { newCode('reviewer'); };
  OPA.byId('code-viewer').onclick = function () { newCode('viewer'); };
  OPA.byId('demo-job').onclick = function () { demo('/demo/job', 'Create'); };
  OPA.byId('demo-reset').onclick = function () { demo('/demo/reset', 'Reset'); };
  loadDevices();
  window.setInterval(loadDevices, 5000);
}(window, document));
