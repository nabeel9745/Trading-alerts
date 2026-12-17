"""Single-instance RSS reader. One durable job per filing."""

import concurrent.futures as futures
import datetime as dt
import csv, html, io, json, os, re, sqlite3, sys, time, email.utils
from decimal import Decimal
from pathlib import Path
from urllib import request, error
from defusedxml import ElementTree
from pypdf import PdfReader

DATA = Path(os.getenv("DATA", "data"))
FEED = "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"
LIVE = os.getenv("NSE_AUTHORIZED") == "yes"
SEND = os.getenv("TELEGRAM_ENABLED") == "yes"
INTERVAL = max(300, int(os.getenv("POLL_SECONDS", "300")))
LINK = re.compile(
    r"https://(?:nsearchives|archives)\.nseindia\.(?:com|in)/corporate/([A-Za-z0-9&.-]+)_[^/?#]+?\.pdf",
    re.I,
)
CANDIDATE = re.compile(
    r"\b(?:orders?|contracts?|award|loa|purchase|secured|wins?|bagging|work order|letter of acceptance)\b",
    re.I,
)
CONFIRM = re.compile(
    r"\b(?:(?:received|secured|won|bagged|bags|wins|awarded|receipt of|award of|receiving of)\b.{0,85}?\b(?:orders?|contracts?|letter of (?:award|acceptance)|loa)\b|(?:order|contract) (?:has been )?(?:received|won|secured))",
    re.I,
)
REJECT = re.compile(
    r"\b(?:no new orders?|not been awarded|not secured|not won|not awarded|awarded to another|awarded by the company|placed an order|intends?|bidder|likely|potential|pending|l[- ]?1|lowest bidder|preferred bidder|propos\w+|may receive|expected|subject to approval|cancel\w*|terminat\w*|withdraw\w*|revok\w*|amend\w*|revision|corrigendum|clarification|non.binding|letter of intent|mou|penalty|tax demand|court|tribunal|show cause|not received|denial|order book)\b",
    re.I,
)
MONEY = re.compile(
    r"(?<![\d,.])(?:(₹|rs\.?|inr|rupees)\s*)?(\d+(?:,\d{2,3})*(?:\.\d+)?)\s*(crores?|crs?|lakhs?|lacs?|million|billion|rupees)?\b",
    re.I,
)


def amount(text):
    text = " ".join(html.unescape(text).lower().split())
    if REJECT.search(text) or not CONFIRM.search(text):
        return
    values = set()
    for m in MONEY.finditer(text):
        currency, n, u = m.groups()
        if not currency and (not u or u.startswith(("million", "billion"))):
            continue
        before = text[max(0, m.start() - 145) : m.start()]
        if not re.search(
            r"\b(?:orders?|contracts?|worth|valued at|consideration|quantum|loa|awarded|letter of award|size of the order)\b",
            before,
        ):
            continue
        if re.search(
            r"revenue|turnover|profit|taxes of|dividend|fine|penalty|net worth|capital|guarantee|previous|up to|upto|usd|eur|\$",
            before[-70:],
        ):
            continue
        if re.match(r"\s*(?:-|to\b)\s*(?:₹|rs|\d)", text[m.end() :]):
            return
        if "," in n and not re.fullmatch(
            r"\d{1,3}(?:(?:,\d{2})*,\d{3}|(?:,\d{3})+)(?:\.\d+)?", n
        ):
            return
        factor = {"cr": 1, "la": ".01", "mi": ".1", "bi": 100}.get(
            (u or "")[:2], ".0000001"
        )
        values.add(Decimal(n.replace(",", "")) * Decimal(factor))
    if len(values) == 1:
        value = values.pop()
        if value > 100:
            return value


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Throttled(Exception):
    def __init__(self, seconds):
        self.seconds = seconds


def fetch(url, body=None):
    try:
        with request.build_opener(NoRedirect).open(url, body, timeout=15) as r:
            raw = r.read(12000001)
            if len(raw) > 12000000:
                raise ValueError("size")
            return raw
    except error.HTTPError as exc:
        if exc.code == 429 or exc.headers.get("Retry-After"):
            retry = exc.headers.get("Retry-After", "")
            try:
                delay = (
                    int(retry)
                    if retry.isdigit()
                    else email.utils.parsedate_to_datetime(retry).timestamp()
                    - time.time()
                )
            except (ValueError, TypeError, OverflowError):
                delay = 86400
            raise Throttled(max(60, delay)) from None
        if exc.code in (401, 403):
            raise PermissionError from None
        raise


def notify(message):
    if not SEND:
        print("SIMULATION", message, flush=True)
        return time.time()
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    body = json.dumps(
        dict(
            chat_id=os.environ["TELEGRAM_CHAT_ID"],
            text=message,
            disable_web_page_preview=True,
        )
    ).encode()
    req = request.Request(
        "https://api.telegram.org/bot" + token + "/sendMessage",
        headers={"Content-Type": "application/json"},
    )
    response = json.loads(fetch(req, body))
    if not response.get("ok"):
        raise ValueError("delivery")
    return response["result"]["date"]


def parse(raw):
    channel = ElementTree.fromstring(raw).find("channel")
    items = channel.findall("item")
    if not items:
        raise ValueError("empty feed")
    jobs = {}
    for item in items:
        desc = re.sub("in order to", "", item.findtext("description") or "", flags=re.I)
        if not CANDIDATE.search(desc) or re.search(
            r"empanelment|trading window", desc, re.I
        ):
            continue
        url = (item.findtext("link") or "").strip()
        match = LINK.fullmatch(url)
        if not match:
            print("Unsupported attachment", item.findtext("title"))
            continue
        published = (
            dt.datetime.strptime(item.findtext("pubDate"), "%d-%b-%Y %H:%M:%S")
            .replace(tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
            .timestamp()
        )
        jobs[url.rsplit("/", 1)[1]] = dict(
            url=url, symbol=match[1].upper(), desc=desc, published=published
        )
    return max(INTERVAL, 60 * int(channel.findtext("ttl", "0"))), jobs


def detect(job):
    value = amount(job["desc"])
    if value is None and not REJECT.search(job["desc"]):
        name = job["url"].split("/")[-1]
        raw = fetch(job["url"]) if LIVE else (DATA / name).read_bytes()
        pdf = PdfReader(io.BytesIO(raw))
        body = " ".join(page.extract_text() or "" for page in pdf.pages[:8])
        if not body.strip():
            raise ValueError("unreadable")
        value = amount(body)
        job["pdf_approx"] = bool(re.search(r"approx", body, re.I))
    return value


def enrich(job):
    path = DATA / "financials.json"
    row = (
        json.loads(path.read_text(encoding="utf8")).get(job["symbol"], {})
        if path.exists()
        else {}
    )
    quotes = DATA / "bhav.csv"
    if quotes.exists():
        with quotes.open(encoding="utf-8-sig", newline="") as fh:
            for q in csv.DictReader(fh):
                if q["TckrSymb"] == job["symbol"] and q["SctySrs"] in (
                    "EQ",
                    "BE",
                    "SM",
                    "ST",
                ):
                    row["price"] = [
                        q["ClsPric"],
                        q["TradDt"],
                        "NSE close " + q["SctySrs"],
                    ]
                    if "shares" in row:
                        shares, asof, source = row["shares"]
                        if source and asof == q["TradDt"]:
                            row["cap"] = [
                                Decimal(shares) * Decimal(q["ClsPric"]) / 10000000,
                                asof,
                                source + " × close",
                            ]
                    break
    if not row:
        return
    lines = [job["symbol"] + " • ₹" + job["value"] + " cr order"]
    for field, label, days in [
        ("price", "Price ₹", 4),
        ("cap", "Market cap ₹ cr ", 4),
        ("revenue", "Annual revenue ₹ cr ", 550),
    ]:
        if field not in row:
            continue
        value, date, source = row[field]
        age = (dt.date.today() - dt.date.fromisoformat(date)).days
        n = Decimal(str(value))
        if not source or not n.is_finite() or n <= 0 or not 0 <= age <= days:
            continue
        lines.append(f"{label}{n} ({date}, {source})")
        if field == "revenue":
            lines.append(f"Order / revenue {100*Decimal(job['value'])/n:.2f}%")
    if len(lines) > 1:
        notify("\n".join(lines))


def run(stage, j):
    if stage == "scan":
        value = detect(j)
        if value:
            j.update(
                value=str(value),
                detected=time.time(),
                approx=j.get("pdf_approx", False)
                or bool(re.search(r"approx|about ₹", j["desc"], re.I)),
            )
            return "alert"
    elif stage == "alert":
        sent = notify(
            f"{j['symbol']} • New order {'approx. ' if j.get('approx') else ''}₹{j['value']} crore\n{j['url']}"
        )
        j.update(sent=sent, latency_s=sent - j["published"])
        print(
            "Telegram" if SEND else "Simulation",
            j["symbol"],
            "publication to acceptance seconds",
            j["latency_s"],
        )
        return "finance"
    elif stage == "finance":
        enrich(j)
    elif stage == "status":
        notify(j["message"])
    return "done"


def database():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(
        DATA
        / (("rss-" if LIVE else "offline-") + ("live.db" if SEND else "simulation.db"))
    )
    db.execute(
        "create table if not exists jobs(id text primary key, stage text, payload text, due real, failures integer)"
    )
    db.execute("create index if not exists queue on jobs(stage,due)")
    db.execute(
        "create index if not exists unhealthy on jobs(failures) where failures>=3"
    )
    return db


def add(db, key, stage, payload):
    db.execute(
        "insert or ignore into jobs values(?,?,?,0,0)",
        (key, stage, json.dumps(payload)),
    )


def finish(db, key, stage, j, failures, f):
    try:
        next_stage = f.result()
    except Exception as exc:
        print("Failed", stage, type(exc).__name__, flush=True)
        delay = min(3600, 10 * 2 ** min(failures, 9))
        if isinstance(exc, PermissionError):
            delay = 86400
        if isinstance(exc, Throttled):
            delay = max(delay, exc.seconds)
        if failures == 2 and stage not in ("status", "alert"):
            add(
                db,
                "failure:" + key + stage,
                "status",
                dict(message=f"Repeated {stage} failure for {j.get('symbol')}"),
            )
        db.execute(
            "update jobs set failures=failures+1,due=? where id=?",
            (time.time() + delay, key),
        )
    else:
        db.execute(
            "update jobs set stage=?,payload=?,due=0,failures=0 where id=?",
            (next_stage, json.dumps(j), key),
        )
    db.commit()


def poll():
    raw = fetch(FEED) if LIVE else (DATA / "feed.xml").read_bytes()
    interval, jobs = parse(raw)
    if LIVE:
        built = email.utils.parsedate_to_datetime(
            ElementTree.fromstring(raw).findtext("channel/lastBuildDate")
        )
        if time.time() - built.timestamp() > max(3600, interval * 3):
            raise ValueError("stale feed")
    return interval, jobs


def main():
    if SEND and not LIVE:
        sys.exit("Offline fixtures cannot be sent to Telegram")
    if SEND and (
        not re.fullmatch(r"\d+:[\w-]+", os.getenv("TELEGRAM_BOT_TOKEN", ""))
        or not os.getenv("TELEGRAM_CHAT_ID")
    ):
        sys.exit("Missing or invalid Telegram settings")
    db = database()
    pools = {
        s: futures.ThreadPoolExecutor(n)
        for s, n in dict(scan=3, alert=1, finance=1, status=1, feed=1).items()
    }
    running = {}
    pending = None
    duefile = DATA / "next"
    due = float(duefile.read_text()) if LIVE and duefile.exists() else 0
    outage = (DATA / "outage").exists()
    healthy = False
    while True:
        now = time.time()
        if pending and pending.done():
            try:
                interval, jobs = pending.result()
                for key, j in jobs.items():
                    add(db, key, "scan", j)
                if outage:
                    add(db, str(now), "status", dict(message="Feed recovered"))
                (DATA / "outage").unlink(missing_ok=True)
                outage = False
                healthy = True
            except Exception as exc:
                print("Feed error", type(exc).__name__, flush=True)
                interval = 86400 if isinstance(exc, PermissionError) else INTERVAL
                if isinstance(exc, Throttled):
                    interval = max(interval, exc.seconds)
                if not outage:
                    add(
                        db,
                        str(now),
                        "status",
                        dict(
                            message="Feed unavailable. Check bot logs and permissions."
                        ),
                    )
                (DATA / "outage").touch()
                outage = True
                healthy = False
            db.commit()
            pending = None
            due = now + interval
            if LIVE:
                duefile.write_text(str(due))
        if not pending and now >= due:
            if LIVE:
                duefile.write_text(str(now + INTERVAL))
            pending = pools["feed"].submit(poll)
        for key, (f, s, j, count) in list(running.items()):
            if f.done():
                finish(db, key, s, j, count, f)
                del running[key]
        for s, limit in dict(alert=1, scan=3, finance=1, status=1).items():
            available = limit - sum(v[1] == s for v in running.values())
            if not available:
                continue
            for key, payload, count in db.execute(
                "select id,payload,failures from jobs where stage=? and due<=? order by rowid limit ?",
                (s, now, limit),
            ):
                if key in running:
                    continue
                j = json.loads(payload)
                running[key] = (pools[s].submit(run, s, j), s, j, count)
                available -= 1
                if not available:
                    break
        bad = db.execute("select 1 from jobs where failures>=3 limit 1").fetchone()
        heartbeat = DATA / "healthy"
        if healthy and not bad and now < due + 60:
            heartbeat.touch()
        else:
            heartbeat.unlink(missing_ok=True)
        time.sleep(0.1)


if __name__ == "__main__":
    if sys.argv[1:] == ["health"]:
        h = DATA / "healthy"
        sys.exit(0 if h.exists() and time.time() - h.stat().st_mtime < 45 else 1)
    # Windows pipes can default to a code page that cannot encode ₹.
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except KeyboardInterrupt:
        print("Bot stopped.")
