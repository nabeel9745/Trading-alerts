# NSE order alerts

A single-instance Python 3.12 bot for confirmed order disclosures strictly above ₹100 crore. It starts offline and simulates alerts. There is no brokerage connection or trading code. Treat alerts as leads and verify each filing.

## Data access and evidence

The [NSE RSS directory](https://www.nseindia.com/rss-feed) lists [Online announcements](https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml). One XML response contained 416 items, including ETOETRANS and WELCORP. It advertised an .in self link and a five-minute RSS TTL. The directory describes real-time listings. Neither establishes an update guarantee or a permitted automated polling interval. No separate SME announcements URL was identified there. The bot applies no watchlist or board filter. The feed lacks a reliable segment field and completeness across main board and SME remains unverified.

[NSE terms](https://www.nseindia.com/nse-terms-of-use) prohibit systematic or automated data collection. **Leave NSE_AUTHORIZED=no unless you have confirmed free permission covering this use**, including feed polling, concurrent attachment retrieval, storage and Telegram redistribution. A configuration flag cannot grant permission. Do not use the live mode if those rights or the allowed request rates are unclear. Use only permitted local files. No website scraping, session emulation, alternate host retries or login is required.

The live reader waits at least the largest of 300 seconds, POLL_SECONDS and the feed TTL after a successful read. Set a longer interval when required. The floor is a conservative cache setting. A single snapshot cannot establish actual refresh frequency. The last build time is checked in live mode. A feed older than three intervals or one hour, whichever is longer, raises an outage. Quiet periods may trigger this.

## Windows PowerShell

Install Python 3.12 and Git. Open PowerShell as a regular user.

```powershell
git clone https://github.com/nabeel9745/Trading-alerts.git
cd Trading-alerts
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
New-Item -ItemType Directory -Force data | Out-Null
Copy-Item example.xml data\feed.xml
.\.venv\Scripts\python.exe -u bot.py
```

Expect a simulated EXAMPLE alert for ₹125 crore on the first run. In another PowerShell in the same directory run `.\.venv\Scripts\python.exe bot.py health` and inspect `$LASTEXITCODE`. Zero means healthy. Stop with Ctrl+C. For offline replay replace data/feed.xml with permitted RSS and put any corresponding PDFs under data using the exact link filenames. Restart to read immediately. Keep one instance per data directory.

The native process reads environment variables directly. It does not load .env. After confirming permission, start a new session in the project directory and run the following for live observation without Telegram.

```powershell
$env:NSE_AUTHORIZED = 'yes'
$env:POLL_SECONDS = '300'
.\.venv\Scripts\python.exe -u bot.py
```

Adjust the interval before starting. Stop with Ctrl+C. To enable delivery in that session, set the following and restart. The hidden prompt keeps the token out of shell history.

```powershell
$env:TELEGRAM_CHAT_ID = Read-Host 'Destination chat ID'
$token = Read-Host 'Telegram bot token' -AsSecureString
$env:TELEGRAM_BOT_TOKEN = [System.Net.NetworkCredential]::new('', $token).Password
$env:TELEGRAM_ENABLED = 'yes'
try { .\.venv\Scripts\python.exe -u bot.py } finally {
  Remove-Item Env:TELEGRAM_BOT_TOKEN
  Remove-Item Env:TELEGRAM_ENABLED
}
```

For unattended use, use Task Scheduler at startup under a restricted account. Set the executable to the absolute virtual environment python.exe path, arguments to `-u bot.py`, and Start in to the repository directory. Supply the settings through that account's protected launcher or secret manager. Avoid tokens in task arguments. Configure restart on failure and prevent parallel runs.

## Docker Desktop or Linux Docker

Use Linux containers with Compose v2. Clone the repo and enter its directory as above. On Windows PowerShell use the following commands. On Linux replace Copy-Item with cp.

```powershell
Copy-Item .env.example .env
docker compose build
docker compose create
docker compose cp example.xml bot:/data/feed.xml
docker compose start
docker compose logs -f bot
```

Ctrl+C exits log viewing. Check with `docker compose ps` and `docker compose exec bot python bot.py health`. If the copied file cannot be read, ensure container UID 10001 has read access. The named volume persists across recreations. To change settings edit .env privately, then run `docker compose up -d --build --force-recreate`. For permitted live operation set NSE_AUTHORIZED=yes and the approved POLL_SECONDS. Verify simulation first. Set TELEGRAM_ENABLED=yes and fill both Telegram variables only when ready. Offline fixture delivery is disabled. Stop with `docker compose down`. Never use the -v option unless deliberately discarding all history. Back up the stopped volume before upgrades. For an enterprise TLS proxy the Dockerfile supports a trusted CA bundle via BuildKit secret id ca. Keep certificate validation enabled.

## Authentication and request flow

1. In [bot.py](bot.py), main reads settings at startup. There is no web server, inbound login, user database, OAuth flow or token refresh. poll and fetch read RSS over HTTPS without NSE credentials. parse accepts matching NSE archive PDF URLs only. Redirects are disabled and downloads are capped at 12 MB.
2. SQLite records each candidate by attachment filename. Three scan threads use the headline first, then pypdf on the first eight pages if needed. amount uses decimal INR conversion, confirmation wording, context exclusions and a strict threshold. Multiple distinct eligible values are skipped. A separate alert worker takes qualifying jobs as soon as the scan stage is committed.
3. Create a bot through Telegram's official @BotFather. Start a private conversation with the bot or grant posting access to a chosen group. Obtain its numeric chat ID from a trusted Telegram client or a private [getUpdates](https://core.telegram.org/bots/api#getupdates) response after messaging the bot. Avoid third-party token services. notify calls [sendMessage](https://core.telegram.org/bots/api#sendmessage) over HTTPS with the bot token in the API path and destination ID and plain text in JSON. Successful responses provide the Telegram message date. No incoming webhook is needed.
4. The finance worker runs only after primary acceptance. It sends a separate message when dated financial data is available. The status worker reports feed failure and recovery independently.

Treat .env and process environments as secrets. Docker administrators can inspect them. Keep access restricted, disable URL/debug logging and protect outbound proxies. The bot logs error types and stores filing data and timestamps in SQLite. It does not save credentials there. Rotate an exposed token in @BotFather and restart with its replacement. The build context excludes .env and data.

## Optional free financial inputs

Supply permitted files under data or copy them with `docker compose cp financials.json bot:/data/financials.json` and similarly for bhav.csv. Refresh before alerts arrive. Missing inputs are skipped. No automatic financial data subscription or download is configured.

* bhav.csv accepts a permitted NSE common bhavcopy CSV with TckrSymb, SctySrs, TradDt and ClsPric. Supported series are EQ, BE, SM and ST. Supply a single trading day. Prices are closes in INR.
* financials.json is keyed by exact uppercase symbol. Each entry uses value, ISO date and source. Use audited full-year revenue from operations in crore with the fiscal year end. Use outstanding equity shares on the quote date for calculated market cap, or supply cap directly in crore. The following values are fictional.

```json
{"EXAMPLE":{"price":[50,"2025-04-01","Exchange close"],"shares":[10000000,"2025-04-01","Issuer filing"],"cap":[50,"2025-04-01","Issuer report"],"revenue":[500,"2025-03-31","Audited FY25 annual report"]}}
```

Price and cap expire after four days and revenue after 550 days. Same-day shares × CSV close ÷ 10,000,000 gives cap in crore. Order value ÷ revenue × 100 gives the percentage. Verify source accuracy, consolidation scope and corporate actions yourself. Missing or stale records do not delay the primary alert.

## Operations and validation

SQLite separates offline, live simulation and Telegram histories. Switching modes may process all currently visible filings, including old ones. Failed jobs persist across restarts with exponential delays from 10 seconds to one hour. Access denials wait a day and Retry-After can extend delays. Investigate denials and stop if permission is in doubt. Three failures degrade health. Telegram outages also block status delivery, so monitor health externally. Docker restart policy covers process exits, not health failures alone.

The tests in [test_bot.py](test_bot.py) exercise the service, restart, retries, synthetic text PDF, thresholds, stale feeds, financial follow-up and mocked Telegram. Eleven passed under Python and in the container. A saved feed replay detected [Welspun](https://nsearchives.nseindia.in/corporate/WELCORP_17122026083106_SEintimationdec.pdf) at approximately ₹2,200 crore from the description. [E To E](https://nsearchives.nseindia.in/corporate/ETOETRANS_17122026092333_Reg_30_-_Bagging_of_order_SR_37_Crs.pdf) queued for retry without its PDF. No amount was inferred from its filename. Real PDF accuracy and precision/recall remain unmeasured.

One local replay took 0.542 s from process start to simulated send and 0.111 s from detection to simulated send. These exclude actual feed wait and Telegram transport. For live measurements the alert stage records Telegram result.date minus RSS pubDate interpreted as IST in latency_s and logs the difference in seconds. This measures acceptance at Telegram with second precision. Device delivery and actual live latency remain unverified.

Limitations include keyword misses, unrelated figures, ambiguous filings, revised or renamed attachments, filename-derived symbols, unsupported links, scanned PDFs without OCR and gaps beyond the RSS window. Verify original documents. Repeated filenames are suppressed, but a crash or timeout after Telegram accepts a message and before SQLite commits can lead to repeat delivery. Retain the database and monitor its growth.
