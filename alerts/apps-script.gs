/**
 * BORP website calendar: email alerts.
 * Runs as youthsports@borp.org. GitHub sends a short message here when the automatic
 * calendar update stops, and once when it works again. This script emails Molly.
 *
 * Safety:
 * - Only requests with the right token are accepted. The token lives in Script Properties,
 *   never in this code. GitHub keeps its copy in a GitHub Secret.
 * - The recipients are fixed below. A request can only ask for test mode
 *   (youthsports@borp.org instead of Molly). It cannot choose any other address.
 * - The weekly warnings email ("kind": "weekly") also goes to the address in the
 *   Script Property WEEKLY_CC, if set. That address is kept out of this code on purpose.
 * - At most 10 emails a day, in case something goes wrong.
 * - Plain text email, so it reads well with a screen reader.
 */
const TO = 'molly@borp.org';
// Test mode: a request with "test": true goes here instead of to Molly.
const TEST_TO = 'youthsports@borp.org';
const MAX_PER_DAY = 10;

function doPost(e) {
  let data;
  try {
    data = JSON.parse(e.postData.contents);
  } catch (err) {
    return reply_('bad request');
  }
  const token = PropertiesService.getScriptProperties().getProperty('ALERT_TOKEN');
  if (!token || typeof data.token !== 'string' || data.token !== token) {
    return reply_('denied');
  }
  const subject = String(data.subject || '').slice(0, 150);
  const body = String(data.body || '').slice(0, 6000);
  if (!subject || !body) {
    return reply_('empty');
  }
  if (!underDailyLimit_()) {
    return reply_('daily limit');
  }
  let to = data.test === true ? TEST_TO : TO;
  if (data.test !== true && data.kind === 'weekly') {
    const cc = PropertiesService.getScriptProperties().getProperty('WEEKLY_CC');
    if (cc) to = TO + ',' + cc;
  }
  MailApp.sendEmail({ to: to, subject: (data.test === true ? '[TEST] ' : '') + subject, body: body, name: 'BORP website calendar' });
  return reply_('sent');
}

function underDailyLimit_() {
  const props = PropertiesService.getScriptProperties();
  const today = Utilities.formatDate(new Date(), 'America/Los_Angeles', 'yyyy-MM-dd');
  const key = 'count_' + today;
  const n = Number(props.getProperty(key) || '0');
  if (n >= MAX_PER_DAY) return false;
  props.setProperty(key, String(n + 1));
  return true;
}

function reply_(text) {
  return ContentService.createTextOutput(text);
}
