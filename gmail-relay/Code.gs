/**
 * Anchorline Gmail relay (Google Apps Script), version 2 (16 Dec: BCC + threaded replies). Paste into a new project at script.google.com while signed in
 * to the Gmail account that will send the reports and receive squad_1's instructions.
 *
 * It talks to the backend over HTTPS only (free Render blocks SMTP), every 5 minutes:
 *   1. collects queued emails from the backend, sends each from this Gmail account (with the owner's BCC, and
 *      replies inside the original email's thread), and reports the Gmail message id back (an email counts as
 *      sent only after that);
 *   2. passes new emails FROM the authorised sender to the backend, which checks Gmail's DKIM/DMARC result
 *      and decides what to do. Nothing else in this mailbox is read or sent anywhere.
 *
 * Setup: Project Settings -> Script properties -> add
 *   RELAY_URL     the backend address, e.g. https://anchorline-api.onrender.com
 *   RELAY_SECRET  the same value as MAIL_RELAY_SECRET on the backend
 * Then select install in the toolbar, press Run, and approve the permissions once.
 */

function install() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'relay') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('relay').timeBased().everyMinutes(5).create();
  relay();
  Logger.log('Installed: relay runs every 5 minutes.');
}

function relay() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return; // previous run still going
  try {
    var c = config_();
    var out = call_(c, 'get', '/internal/mail/outbox');
    out.messages.forEach(function (m) {
      var res;
      try {
        var opts = { htmlBody: m.html, name: 'Anchorline Capital (paper trading)' };
        var bcc = (m.bcc || []).join(',');
        if (bcc) opts.bcc = bcc;
        var original = m.thread_id ? GmailApp.getMessageById(m.thread_id) : null;
        // a reply goes inside the original email's thread (to its sender, squad_1); otherwise a new email
        var draft = original ? original.createDraftReply(m.text, opts) : GmailApp.createDraft(m.to, m.subject, m.text, opts);
        var sent = draft.send();
        res = { id: m.id, ok: true, gmail_message_id: sent.getId(), bcc_sent: !!bcc };
      } catch (e) {
        res = { id: m.id, ok: false, error: String(e).slice(0, 500) };
      }
      call_(c, 'post', '/internal/mail/result', res);
    });
    pullInbound_(c, out.inbound_query, out.authorised_sender);
  } finally {
    lock.releaseLock();
  }
}

function pullInbound_(c, query, sender) {
  var props = PropertiesService.getScriptProperties();
  var done = JSON.parse(props.getProperty('FORWARDED_IDS') || '[]');
  var seen = {};
  done.forEach(function (id) { seen[id] = true; });
  var batch = [];
  GmailApp.search(query, 0, 20).forEach(function (thread) {
    thread.getMessages().forEach(function (m) {
      if (seen[m.getId()] || batch.length >= 10) return;
      if (String(m.getFrom()).toLowerCase().indexOf(sender) === -1) return; // only the authorised sender's messages
      batch.push({ id: m.getId(), raw: m.getRawContent() });
    });
  });
  if (!batch.length) return;
  call_(c, 'post', '/internal/mail/inbound', { messages: batch });
  // remember only after the backend accepted them (it also ignores duplicates)
  props.setProperty('FORWARDED_IDS', JSON.stringify(done.concat(batch.map(function (b) { return b.id; })).slice(-200)));
}

function config_() {
  var p = PropertiesService.getScriptProperties();
  var url = p.getProperty('RELAY_URL'), secret = p.getProperty('RELAY_SECRET');
  if (!url || !secret) throw new Error('Add RELAY_URL and RELAY_SECRET under Project Settings -> Script properties');
  return { url: url.replace(/\/+$/, ''), secret: secret };
}

function call_(c, method, path, body) {
  var opts = { method: method, muteHttpExceptions: true, headers: { 'X-Relay-Secret': c.secret } };
  if (body) { opts.contentType = 'application/json'; opts.payload = JSON.stringify(body); }
  var r = UrlFetchApp.fetch(c.url + path, opts);
  if (r.getResponseCode() >= 300) {
    throw new Error(method.toUpperCase() + ' ' + path + ' -> ' + r.getResponseCode() + ': ' + r.getContentText().slice(0, 200));
  }
  return JSON.parse(r.getContentText());
}
