// Private Google Apps Script. Add the Gmail advanced service and script properties.
// Only sends news leads. No exchange requests, article downloads or trades.
function sendNews_(text, props) {
  const token = props.getProperty('BOT_TOKEN');
  const chat = props.getProperty('CHAT_ID');
  if (!/^\d+:[\w-]+$/.test(token || '') || !/^-?\d+$/.test(chat || ''))
    throw new Error('Check BOT_TOKEN and CHAT_ID in Script Properties.');
  try {
    const response = UrlFetchApp.fetch('https://api.telegram.org/bot' + token + '/sendMessage', {
      method:'post', contentType:'application/json',
      payload:JSON.stringify({chat_id:chat,text:text,disable_web_page_preview:true}),
      muteHttpExceptions:true, followRedirects:false
    });
    if (response.getResponseCode() === 200 && JSON.parse(response.getContentText()).ok) return;
  } catch (_) {}
  throw new Error('Telegram delivery failed. Check bot access or retry later.');
}

function newsText_(message) {
  const headers = message.payload.headers;
  const from = (headers.find(h => h.name.toLowerCase() === 'from') || {}).value || '';
  if (!/(?:^|<)googlealerts-noreply@google\.com>?$/i.test(from.trim())) return '';
  const summary = (message.snippet || '').replace(/&amp;/g,'&').replace(/&#39;/g,"'")
    .replace(/&quot;/g,'"').replace(/\s+/g,' ').trim();
  // Require an award phrase, not just the word "order".
  if (!/\b(?:bags?|secures?|secured|receives?|received|wins?|won|awarded|lands?)\b.{0,90}\b(?:orders?|contracts?|projects?|loa)\b|\bletter of award\b|\border wins?\b|\border worth\b/i.test(summary)) return '';
  return 'NEWS LEAD • Unverified Google Alert\n' + summary.slice(0,500) +
    '\nReview the original email and company filing.\nhttps://mail.google.com/mail/u/0/#all/' + message.threadId;
}

function checkNews() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const props = PropertiesService.getScriptProperties();
    const start = Number(props.getProperty('NEWS_START'));
    if (!start) throw new Error('Run setupNews first.');
    const now = Date.now();
    const seen = props.getProperties();
    for (const key of Object.keys(seen)) {
      if (key.startsWith('news_') && Number(seen[key]) < now - 3*86400000)
        props.deleteProperty(key);
    }
    const after = Math.max(start, now - 2*86400000);
    let pageToken, count = 0;
    do {
      const options = {q:'from:googlealerts-noreply@google.com after:' + Math.floor(after/1000), maxResults:100};
      if (pageToken) options.pageToken = pageToken;
      const page = Gmail.Users.Messages.list('me',options);
      for (const item of page.messages || []) {
        const key = 'news_' + item.id;
        if (seen[key]) continue;
        const msg = Gmail.Users.Messages.get('me',item.id,{
          format:'full',fields:'threadId,snippet,internalDate,payload(headers)'});
        const text = Number(msg.internalDate) >= after ? newsText_(msg) : '';
        if (text) sendNews_(text,props);
        props.setProperty(key,String(now));
        seen[key] = String(now);
        if (text && ++count >= 10) return;
      }
      pageToken = page.nextPageToken;
    } while (pageToken);
  } finally { lock.releaseLock(); }
}

function stopNews() {
  for (const trigger of ScriptApp.getProjectTriggers())
    if (trigger.getHandlerFunction() === 'checkNews') ScriptApp.deleteTrigger(trigger);
}

function setupNews() {
  const props = PropertiesService.getScriptProperties();
  Gmail.Users.Messages.list('me',{q:'from:googlealerts-noreply@google.com',maxResults:1});
  sendNews_('TEST • Google Alerts to Telegram connection confirmed. News leads only.',props);
  if (!props.getProperty('NEWS_START')) props.setProperty('NEWS_START',String(Date.now()));
  stopNews();
  ScriptApp.newTrigger('checkNews').timeBased().everyMinutes(5).create();
}
