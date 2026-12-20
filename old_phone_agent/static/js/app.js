/* app.js - pairing, polling, offline state and review actions. ES5 only.
 *
 * Polling: every 5 s while the page is visible; an immediate refresh when
 * it becomes visible again; no polling at all while hidden.
 */
(function (window, document) {
  'use strict';
  var OPA = window.OPA;
  var POLL_MS = 5000;

  var state = {
    device: null,
    jobs: {},
    cursor: 0,
    epoch: '',
    lastSync: null,
    failing: false,
    timer: null,
    inflight: false,
    ui: {},
    handoffUrl: '',
    handoffLabel: ''
  };

  var hiddenProp = ('hidden' in document) ? 'hidden' : (('webkitHidden' in document) ? 'webkitHidden' : null);
  var visEvent = hiddenProp === 'webkitHidden' ? 'webkitvisibilitychange' : 'visibilitychange';

  function isHidden() { return hiddenProp ? !!document[hiddenProp] : false; }

  function ui(id) {
    if (!state.ui[id]) {
      state.ui[id] = { handoffOpen: false, noteDraft: '', noteMessage: '', pending: null, requestId: null, revision: 0, message: '' };
    }
    return state.ui[id];
  }

  /* ------------------------------------------------------------ banner */

  function updateSyncLine() {
    var sync = OPA.byId('sync');
    var banner = OPA.byId('banner');
    var when = state.lastSync ? OPA.hhmm(state.lastSync) : 'never';
    sync.textContent = 'Last sync ' + when;
    sync.className = state.failing ? 'sync stale' : 'sync';
    if (state.failing) {
      banner.textContent = 'Offline: cannot reach the host. Showing data from ' + when + '. Retrying every 5 s.';
      OPA.show(banner, true);
    } else {
      OPA.show(banner, false);
    }
  }

  function markOk() { state.failing = false; state.lastSync = new Date(); updateSyncLine(); }
  function markFailing() { state.failing = true; updateSyncLine(); }

  /* ------------------------------------------------------------ views */

  function showPair(reason) {
    stopPolling();
    state.device = null;
    OPA.show(OPA.byId('jobs-view'), false);
    OPA.show(OPA.byId('pair-view'), true);
    OPA.byId('who').textContent = 'Not paired';
    if (reason) { OPA.byId('pair-reason').textContent = reason; }
  }

  function showJobs() {
    var d = state.device;
    OPA.show(OPA.byId('pair-view'), false);
    OPA.show(OPA.byId('jobs-view'), true);
    OPA.byId('who').textContent = d.role === 'reviewer'
      ? 'Reviewer: ' + d.name
      : 'Desk display (read-only): ' + d.name;
    document.body.className = 'role-' + d.role;
  }

  var ctx = {
    ui: ui,
    decide: decide,
    copy: copy,
    saveNote: saveNote,
    toggleHandoff: function (job) {
      var u = ui(job.id);
      u.handoffOpen = !u.handoffOpen;
      renderJob(state.jobs[job.id]);
    }
  };

  function renderJob(job) {
    var list = OPA.byId('jobs');
    var old = OPA.byId('job-' + job.id);
    var card, i, next = null, kids;
    ctx.role = state.device ? state.device.role : 'viewer';
    ctx.handoffUrl = state.handoffUrl;
    ctx.handoffLabel = state.handoffLabel;
    card = OPA.renderJob(job, ctx);
    if (old) { list.replaceChild(card, old); return; }
    kids = list.childNodes;
    for (i = 0; i < kids.length; i++) {
      if (+kids[i].id.replace('job-', '') < job.id) { next = kids[i]; break; }
    }
    list.insertBefore(card, next); /* newest first */
  }

  function applyJobs(jobs) {
    var i;
    for (i = 0; i < jobs.length; i++) {
      state.jobs[jobs[i].id] = jobs[i];
      renderJob(jobs[i]);
    }
    OPA.show(OPA.byId('empty'), OPA.byId('jobs').childNodes.length === 0);
  }

  /* ------------------------------------------------------------ polling */

  function stopPolling() {
    if (state.timer) { window.clearTimeout(state.timer); state.timer = null; }
  }

  function schedule(ms) {
    stopPolling();
    if (isHidden() || !state.device) { return; }
    state.timer = window.setTimeout(poll, ms === undefined ? POLL_MS : ms);
  }

  function poll() {
    state.timer = null;
    if (state.inflight || !state.device) { return; }
    state.inflight = true;
    OPA.request('GET', '/jobs?after=' + state.cursor + '&epoch=' + encodeURIComponent(state.epoch), null,
      function (err, status, data) {
        state.inflight = false;
        if (status === 401) { showPair('This phone is not paired, or it was unpaired on the host.'); return; }
        if (err || status !== 200 || !data) { markFailing(); schedule(); return; }
        if (data.reset) {
          state.jobs = {};
          OPA.clear(OPA.byId('jobs'));
        }
        state.epoch = data.epoch;
        state.cursor = data.cursor;
        applyJobs(data.jobs);
        markOk();
        schedule(data.more ? 0 : POLL_MS);
      });
  }

  function onVisibility() {
    if (isHidden()) { stopPolling(); } else if (state.device) { schedule(0); }
  }

  /* ------------------------------------------------------------ actions */

  function decide(job, action) {
    var u = ui(job.id);
    if (u.pending && u.pending !== action) { return; }
    if (!u.pending) {
      /* One request id per intended action: repeat taps and retries after a
       * network failure reuse it, so the server treats them as one. */
      u.pending = action;
      u.requestId = OPA.requestId();
      u.revision = job.revision;
      u.message = '';
      renderJob(job);
    }
    OPA.request('POST', '/jobs/' + job.id + '/decision',
      { action: action, expected_revision: u.revision, request_id: u.requestId },
      function (err, status, data) {
        if (err) {
          u.message = 'Not sent: host unreachable. Tap again to retry.';
          markFailing();
          renderJob(state.jobs[job.id]);
          return;
        }
        u.pending = null;
        if (status === 200 && data && data.job) {
          u.message = action === 'save_draft' ? 'Draft saved.' : 'Dismissed.';
          applyJobs([data.job]);
        } else if (status === 409) {
          u.message = 'Already handled on another phone, or the job changed. Showing the latest.';
          if (data && data.job) { applyJobs([data.job]); } else { renderJob(state.jobs[job.id]); }
        } else if (status === 401) {
          showPair('This phone was unpaired on the host.');
        } else {
          u.message = (data && data.message) ? data.message : 'Refused (' + status + ').';
          renderJob(state.jobs[job.id]);
        }
      });
  }

  function saveNote(job, text) {
    var u = ui(job.id);
    OPA.request('POST', '/jobs/' + job.id + '/note', { note: text }, function (err, status, data) {
      if (!err && status === 200 && data && data.job) {
        u.noteDraft = '';
        u.noteMessage = 'Note saved. The job status was not changed.';
        applyJobs([data.job]);
        return;
      }
      u.noteMessage = err ? 'Not saved: host unreachable.' : ((data && data.message) || 'Not saved.');
      renderJob(state.jobs[job.id]);
    });
  }

  function copy(area, msg) {
    var text = area.value;
    function fallback() {
      var ok = false;
      try {
        area.removeAttribute('readonly');
        area.focus();
        area.select();
        if (area.setSelectionRange) { area.setSelectionRange(0, text.length); }
        ok = !!(document.execCommand && document.execCommand('copy'));
      } catch (e) { ok = false; }
      area.setAttribute('readonly', 'readonly');
      msg.textContent = ok ? 'Copied.' : 'Text selected. Use your phone\'s own Copy option.';
    }
    var nav = window.navigator;
    if (nav.clipboard && nav.clipboard.writeText && window.isSecureContext) {
      try {
        nav.clipboard.writeText(text).then(function () { msg.textContent = 'Copied.'; }, fallback);
        return;
      } catch (e) { /* fall through */ }
    }
    fallback();
  }

  /* ------------------------------------------------------------ pairing */

  function onPairSubmit(ev) {
    var msg = OPA.byId('pair-msg');
    var btn = OPA.byId('pair-btn');
    if (ev && ev.preventDefault) { ev.preventDefault(); }
    msg.textContent = 'Pairing...';
    btn.disabled = true;
    OPA.request('POST', '/pair', { code: OPA.byId('pair-code').value, name: OPA.byId('pair-name').value },
      function (err, status, data) {
        btn.disabled = false;
        if (err) { msg.textContent = 'Cannot reach the host. Check Wi-Fi and the address.'; return; }
        if (status === 200 && data && data.device) {
          msg.textContent = '';
          OPA.byId('pair-code').value = '';
          start();
          return;
        }
        if (status === 429) { msg.textContent = 'Too many tries. Wait a minute, then try again.'; return; }
        msg.textContent = 'That code is wrong, already used or expired. Ask the host for a new one.';
      });
    return false;
  }

  /* ------------------------------------------------------------ start */

  function start() {
    OPA.request('GET', '/me', null, function (err, status, data) {
      if (status === 401) { showPair(); updateSyncLine(); return; }
      if (err || status !== 200 || !data) {
        markFailing();
        window.setTimeout(start, POLL_MS);
        return;
      }
      state.device = data.device;
      state.handoffUrl = data.handoff_url || '';
      state.handoffLabel = data.handoff_label || '';
      showJobs();
      schedule(0);
    });
  }

  OPA.byId('pair-form').onsubmit = onPairSubmit;
  if (hiddenProp) { document.addEventListener(visEvent, onVisibility, false); }
  OPA._state = state; /* exposed for debugging on old devices */
  start();
}(window, document));
