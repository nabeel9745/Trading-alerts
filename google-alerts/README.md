# Optional Google Alerts → Telegram

This separate news monitor runs in a **private** Google Apps Script project under your account. It does not run Bagged, trade, request exchange data, fetch articles or write to the confirmed order dashboard. No Apify subscription is involved. Google quotas apply.

## Setup

1. Sign in to [Google Alerts](https://www.google.com/alerts) with a Gmail account. Prefer a dedicated mailbox. Make two alerts using the queries below. Under Show options select As-it-happens, News, English, India, All results and delivery to this Gmail address. Confirm the previews look relevant.

   ```
   ("bags order" OR "secures contract" OR "receives work order" OR "letter of award") (shares OR NSE OR BSE)
   ("wins contract" OR "order worth" OR "wins project" OR "order win") (shares OR stock OR India)
   ```

2. Under the same account create a new standalone project at [Apps Script](https://script.google.com/home/start). Keep it private. Paste [News.gs](News.gs) into Code.gs, replacing the sample. In Project Settings enable showing appsscript.json. In Editor replace that manifest with [appsscript.json](appsscript.json) and save. This enables the Gmail advanced service. With a custom Cloud project also enable the Gmail API there.
3. Under Project Settings → Script properties add BOT_TOKEN (current private Telegram token from BotFather) and CHAT_ID (your numeric destination). The Windows encrypted token file cannot be used in Apps Script. Project editors can access properties. Never put tokens in source, GitHub, chat or screenshots. Use a replacement if your original token was exposed.
4. Select setupNews in the editor, click Run and review permissions. Gmail read access covers the entire mailbox. The script searches for Google Alerts mail and forwards matching snippets and Gmail thread links to the specified Telegram chat. It needs external requests and trigger management. No web deployment is needed. A test message should arrive. Verify a checkNews trigger under Triggers. Run stopNews to remove it. To fully disconnect also remove script properties and revoke access in your Google account.
5. After the next matching Google Alerts email, look in Executions for checkNews and check Telegram. If the link opens the wrong account, switch Gmail accounts. Run checkNews manually to troubleshoot. Only mail arriving after initial setup is eligible. No Windows task or open laptop required.

Each five-minute check considers the last 48 hours and sends at most ten matching emails. Failed sends are retried on subsequent checks within that window. Duplicate suppression uses Gmail message IDs. Separate stories about the same contract can repeat. A grouped email generates at most one lead. Only the snippet is examined. Query wording, publication delays, missing SME coverage, sender changes, quotas, negative headlines and unrelated articles can cause misses or false positives. The sender check is not proof of authenticity. There is no automatic confirmation, price, financial scoring or PDF processing in this path. Verify against a filing before relying on a lead.

Offline developer check with Node.js: `node google-alerts/test.cjs`. No login or messages required.
