/* net.js - XMLHttpRequest wrapper. No fetch, no Promise (old browsers). */
(function (window) {
  'use strict';
  var OPA = window.OPA = window.OPA || {};
  var TIMEOUT_MS = 8000;

  /* cb(err, status, data): err is a string for network failures/timeouts. */
  OPA.request = function (method, url, body, cb) {
    var xhr = new window.XMLHttpRequest();
    var done = false;
    var timer = window.setTimeout(function () {
      if (done) { return; }
      done = true;
      try { xhr.abort(); } catch (e) { /* ignore */ }
      cb('timeout', 0, null);
    }, TIMEOUT_MS);

    xhr.onreadystatechange = function () {
      var data = null;
      if (xhr.readyState !== 4 || done) { return; }
      done = true;
      window.clearTimeout(timer);
      if (xhr.status === 0) { cb('network', 0, null); return; }
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = null; }
      cb(null, xhr.status, data);
    };
    xhr.open(method, url, true);
    xhr.setRequestHeader('Accept', 'application/json');
    if (method !== 'GET') {
      xhr.setRequestHeader('Content-Type', 'application/json');
      xhr.setRequestHeader('X-OPA', '1');
    }
    xhr.send(body === null || body === undefined ? null : JSON.stringify(body));
  };
}(window));
