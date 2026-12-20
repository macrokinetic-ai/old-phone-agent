/* render.js - builds one job card. Text only: no innerHTML anywhere. */
(function (window) {
  'use strict';
  var OPA = window.OPA = window.OPA || {};
  var el = OPA.el;

  var PROC_LABEL = {
    scheduled: 'Scheduled',
    running: 'Checking now',
    done: 'Checked',
    failed: 'Check failed'
  };
  var REVIEW_LABEL = {
    none: '',
    needs_review: 'Needs review',
    draft_saved: 'Draft saved',
    dismissed: 'Dismissed'
  };

  function statusLine(job) {
    var parts = [PROC_LABEL[job.proc_state] || job.proc_state];
    if (job.proc_state === 'scheduled') { parts[0] += ' for ' + OPA.hhmm(job.due_at); }
    if (job.proc_state === 'done' && job.last_run_at) { parts[0] += ' at ' + OPA.hhmm(job.last_run_at); }
    return parts.join('');
  }

  function resultBlock(job) {
    var r = job.result;
    var items = [];
    var i;
    if (!r) { return el('p', { className: 'muted', text: 'Waiting for the first check.' }); }
    if (r.error) { return el('p', { className: 'bad', text: 'Error: ' + r.error }); }
    for (i = 0; i < (r.headings_removed || []).length; i++) {
      items.push(el('li', { text: 'Removed heading: "' + r.headings_removed[i] + '"' }));
    }
    for (i = 0; i < (r.headings_added || []).length; i++) {
      items.push(el('li', { text: 'New heading: "' + r.headings_added[i] + '"' }));
    }
    if (r.price_unchanged) {
      items.push(el('li', { className: 'price', text: 'Price: ' + r.price_after + ' (unchanged)' }));
    } else {
      items.push(el('li', { className: 'price', text: 'Price: ' + r.price_before + ' -> ' + r.price_after }));
    }
    return el('div', { className: 'result' }, [
      el('p', { className: 'summary', text: r.summary }),
      el('ul', { className: 'facts' }, items),
      el('p', { className: 'muted small', text: 'Source: bundled ' + r.provider + ' snapshots' + (r.late ? ' - ran late after host sleep' : '') })
    ]);
  }

  function draftBlock(job) {
    var r = job.result;
    if (job.draft) {
      return el('div', { className: 'draft saved' }, [
        el('h4', { text: 'Saved draft' }),
        el('pre', { className: 'text', text: job.draft.body })
      ]);
    }
    if (!r || !r.proposed_draft) { return null; }
    return el('div', { className: 'draft' }, [
      el('h4', { text: 'Proposed draft' }),
      el('pre', { className: 'text', text: r.proposed_draft })
    ]);
  }

  function reviewButtons(job, ctx) {
    var save, dismiss, ui = ctx.ui(job.id);
    if (ctx.role !== 'reviewer') {
      return el('p', { className: 'readonly', text: 'Read-only desk display' });
    }
    if (job.review_state !== 'needs_review') { return null; }
    save = el('button', { type: 'button', className: 'btn primary', 'data-action': 'save_draft', text: ui.pending === 'save_draft' ? 'Saving...' : 'Save draft' });
    dismiss = el('button', { type: 'button', className: 'btn', 'data-action': 'dismiss', text: ui.pending === 'dismiss' ? 'Dismissing...' : 'Dismiss' });
    save.onclick = function () { ctx.decide(job, 'save_draft'); };
    dismiss.onclick = function () { ctx.decide(job, 'dismiss'); };
    return el('div', { className: 'actions' }, [save, dismiss]);
  }

  function handoffBlock(job, ctx) {
    var ui = ctx.ui(job.id);
    var toggle = el('button', { type: 'button', className: 'btn link', 'aria-expanded': ui.handoffOpen ? 'true' : 'false', text: (ui.handoffOpen ? 'Hide' : 'Show') + ' manual handoff' });
    var body, area, copyBtn, copyMsg, link, noteArea, noteBtn, noteMsg, children;
    toggle.onclick = function () { ctx.toggleHandoff(job); };
    if (!ui.handoffOpen) { return el('div', { className: 'handoff' }, [toggle]); }

    area = el('textarea', { className: 'handoff-text', readonly: 'readonly', rows: '8', 'aria-label': 'Task text to copy' });
    area.value = job.handoff_text;
    copyMsg = el('p', { className: 'msg small', role: 'status' });
    copyBtn = el('button', { type: 'button', className: 'btn', text: 'Copy text' });
    copyBtn.onclick = function () { ctx.copy(area, copyMsg); };
    children = [
      el('p', { className: 'small', text: 'Copy this task and paste it into your assistant yourself. Nothing is sent automatically and this job\'s status will not change.' }),
      area, copyBtn, copyMsg
    ];
    if (ctx.handoffUrl) {
      link = el('a', { className: 'btn link-out', href: ctx.handoffUrl, target: '_blank', rel: 'noopener noreferrer', text: (ctx.handoffLabel || 'Open assistant') + ' (opens a new tab)' });
      children.push(link);
    }
    if (job.handoff_note) {
      children.push(el('h4', { text: 'Your note' }));
      children.push(el('pre', { className: 'text note', text: job.handoff_note }));
    }
    if (ctx.role === 'reviewer') {
      noteArea = el('textarea', { className: 'note-input', rows: '4', maxlength: '4000', 'aria-label': 'Paste the answer back (optional)', placeholder: 'Optional: paste the answer here to keep it as your note' });
      noteArea.value = ui.noteDraft || '';
      noteArea.oninput = function () { ui.noteDraft = noteArea.value; };
      noteMsg = el('p', { className: 'msg small', role: 'status', text: ui.noteMessage || '' });
      noteBtn = el('button', { type: 'button', className: 'btn', text: 'Save as my note' });
      noteBtn.onclick = function () { ctx.saveNote(job, noteArea.value); };
      children.push(el('label', { text: 'Paste the answer back (optional)' }));
      children.push(noteArea);
      children.push(noteBtn);
      children.push(noteMsg);
    }
    body = el('div', { className: 'handoff-body' }, children);
    return el('div', { className: 'handoff open' }, [toggle, body]);
  }

  OPA.renderJob = function (job, ctx) {
    var review = REVIEW_LABEL[job.review_state] || '';
    var badges = [];
    if (job.late) { badges.push(el('span', { className: 'badge late', text: 'Late' })); }
    if (review) { badges.push(el('span', { className: 'badge ' + job.review_state, text: review })); }
    if (job.is_demo) { badges.push(el('span', { className: 'badge demo', text: 'Demo' })); }
    return el('article', { className: 'job', id: 'job-' + job.id, 'data-revision': job.revision }, [
      el('h3', { text: job.title }),
      el('p', { className: 'status', text: statusLine(job) }),
      el('p', { className: 'badges' }, badges),
      resultBlock(job),
      draftBlock(job),
      reviewButtons(job, ctx),
      el('p', { className: 'msg', role: 'status', text: ctx.ui(job.id).message || '' }),
      handoffBlock(job, ctx)
    ]);
  };
}(window));
