/* dom.js - tiny DOM helpers. ES5 only (see docs/device-test-matrix.md).
 * Every piece of data reaches the page through textContent or setAttribute,
 * never through innerHTML. */
(function (window, document) {
  'use strict';
  var OPA = window.OPA = window.OPA || {};

  OPA.byId = function (id) { return document.getElementById(id); };

  OPA.el = function (tag, attrs, children) {
    var node = document.createElement(tag);
    var key, i;
    if (attrs) {
      for (key in attrs) {
        if (!attrs.hasOwnProperty(key) || attrs[key] === null || attrs[key] === undefined) { continue; }
        if (key === 'text') { node.textContent = String(attrs[key]); }
        else if (key === 'className') { node.className = attrs[key]; }
        else { node.setAttribute(key, String(attrs[key])); }
      }
    }
    if (children) {
      for (i = 0; i < children.length; i++) {
        if (children[i]) { node.appendChild(children[i]); }
      }
    }
    return node;
  };

  OPA.clear = function (node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  };

  OPA.show = function (node, visible) {
    if (visible) { node.removeAttribute('hidden'); } else { node.setAttribute('hidden', 'hidden'); }
  };

  function pad(n) { return n < 10 ? '0' + n : String(n); }

  /* Local hh:mm for a Date or an ISO UTC string ("2026-01-01T09:00:00Z"). */
  OPA.hhmm = function (value) {
    var d = value instanceof Date ? value : OPA.parseIso(value);
    if (!d) { return '--:--'; }
    return pad(d.getHours()) + ':' + pad(d.getMinutes());
  };

  /* Date.parse of ISO strings is unreliable on old WebKit, so parse by hand. */
  OPA.parseIso = function (s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$/.exec(String(s || ''));
    if (!m) { return null; }
    return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]));
  };

  OPA.requestId = function () {
    var out = '', bytes, i;
    var c = window.crypto || window.msCrypto;
    if (c && c.getRandomValues && window.Uint8Array) {
      bytes = new window.Uint8Array(12);
      c.getRandomValues(bytes);
      for (i = 0; i < bytes.length; i++) { out += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16); }
      return 'r' + out;
    }
    return 'r' + new Date().getTime().toString(16) + Math.random().toString(16).slice(2, 12);
  };
}(window, document));
