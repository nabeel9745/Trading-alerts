import unittest, tempfile, time, json, datetime
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import Future
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
import bot


class Tests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        p = patch.multiple(bot, DATA=Path(t.name), SEND=False, LIVE=False)
        p.start()
        self.addCleanup(p.stop)
        self.xml = Path("example.xml").read_bytes()
        self.key, self.job = next(iter(bot.parse(self.xml)[1].items()))

    def test_threshold(self):
        for value in [
            "100 crore",
            "99.99 cr",
            "10000 lakhs",
            "1 billion",
            "1,00,00,00,0",
        ]:
            self.assertIsNone(bot.amount("Received order worth Rs. " + value))
        self.assertEqual(str(bot.amount("Secured order of ₹100.01 crore")), "100.01")

    def test_units(self):
        for value in [
            "INR 1,250 million",
            "₹1,25,00,00,000",
            "Rs. 125 Cr.",
            "12500 lakhs",
            "INR 1.25 billion",
        ]:
            self.assertEqual(bot.amount("Received order for " + value), 125)

    def test_rejections(self):
        for s in [
            "L1 bidder",
            "proposed",
            "order book",
            "court",
            "cancelled",
            "turnover",
            "USD",
            "not received",
            "up to",
            "clarification",
            "₹50 crore and",
        ]:
            self.assertIsNone(bot.amount("Received order " + s + " 200 crore"), s)

    def test_feed(self):
        self.assertGreaterEqual(bot.parse(self.xml)[0], 300)
        self.assertFalse(
            bot.parse(self.xml.replace(b"nsearchives.nseindia.in", b"example.com"))[1]
        )
        with self.assertRaises(ValueError):
            bot.parse(b"<rss><channel/></rss>")

    def test_pdf(self):
        w = PdfWriter()
        page = w.add_blank_page(600, 600)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(
            b"BT /F1 12 Tf 20 400 Td (We received a work order worth INR 150 crore) Tj ET"
        )
        page[NameObject("/Contents")] = stream
        w.write(bot.DATA / self.key)
        self.job["desc"] = "Bagging/Receiving of orders/contracts"
        self.assertEqual(bot.detect(self.job), 150)

    def test_retry_restart(self):
        db = bot.database()
        bot.add(db, self.key, "alert", self.job)
        f = Future()
        f.set_exception(TimeoutError())
        bot.finish(db, self.key, "alert", self.job, 0, f)
        db.close()
        db = bot.database()
        bot.add(db, self.key, "scan", self.job)
        self.assertEqual(
            db.execute("select stage,failures from jobs").fetchall(), [("alert", 1)]
        )
        db.close()

    def test_flow(self):
        today = datetime.date.today().isoformat()
        (bot.DATA / "financials.json").write_text(
            json.dumps(
                {
                    "EXAMPLE": {
                        "shares": [10000000, today, "filing"],
                        "revenue": [500, today, "annual report"],
                    }
                }
            )
        )
        (bot.DATA / "bhav.csv").write_text(
            "TckrSymb,SctySrs,TradDt,ClsPric\nEXAMPLE,SM," + today + ",50\n"
        )
        with patch.object(
            bot, "notify", return_value=self.job["published"] + 42
        ) as send:
            stage = bot.run("scan", self.job)
            self.assertEqual(bot.run(stage, self.job), "finance")
            self.assertEqual(self.job["latency_s"], 42)
            self.assertEqual(send.call_count, 1)
            bot.run("finance", self.job)
            self.assertEqual(send.call_count, 2)
            self.assertIn("25.00%", send.call_args.args[0])
            self.assertIn("Market cap ₹ cr 50", send.call_args.args[0])

    def test_telegram(self):
        with patch.dict(
            bot.os.environ, TELEGRAM_CHAT_ID="123", TELEGRAM_BOT_TOKEN="123:test"
        ), patch.object(bot, "SEND", True), patch.object(
            bot, "fetch", return_value=b'{"ok":true,"result":{"date":123}}'
        ) as fetch:
            self.assertEqual(bot.notify("test"), 123)
            self.assertNotIn(b"123:test", fetch.call_args.args[1])

    def test_live_stale(self):
        old = self.xml.replace(
            b"<channel>",
            b"<channel><lastBuildDate>Wed, 01 Jan 2020 00:00:00 GMT</lastBuildDate>",
        )
        with patch.object(bot, "LIVE", True), patch.object(
            bot, "fetch", return_value=old
        ):
            with self.assertRaisesRegex(ValueError, "stale"):
                bot.poll()

    def test_throttle(self):
        err = bot.error.HTTPError(
            "https://example.org", 429, "limited", {"Retry-After": "600"}, None
        )
        with patch.object(bot.request, "build_opener") as factory:
            factory.return_value.open.side_effect = err
            with self.assertRaises(bot.Throttled) as ctx:
                bot.fetch("https://example.org")
            self.assertEqual(ctx.exception.seconds, 600)

    def test_service(self):
        import os, subprocess, sys

        env = dict(
            os.environ, DATA=str(bot.DATA), NSE_AUTHORIZED="no", TELEGRAM_ENABLED="no"
        )

        # Reproduce legacy Windows pipe encoding even on Linux.
        env["PYTHONIOENCODING"] = "cp1252"

        def replay(marker):
            signal = bot.DATA / marker
            signal.unlink(missing_ok=True)
            with subprocess.Popen(
                [sys.executable, "-u", "bot.py"],
                env=env,
                stdout=subprocess.PIPE,
                encoding="utf-8",
            ) as p:
                try:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        if p.poll() is not None:
                            self.fail(f"service exited with {p.returncode}")
                        if signal.exists():
                            db = bot.database()
                            try:
                                pending = db.execute(
                                    "select count(*) from jobs where stage != 'done'"
                                ).fetchone()[0]
                            finally:
                                db.close()
                            if not pending:
                                break
                        time.sleep(0.05)
                    else:
                        self.fail("service timeout")
                finally:
                    p.terminate()
                    out = p.communicate(timeout=5)[0]
                return out

        self.assertIn("Feed unavailable", replay("outage"))
        (bot.DATA / "feed.xml").write_bytes(self.xml)
        out = replay("healthy")
        self.assertIn("Feed recovered", out)
        self.assertEqual(out.count("New order"), 1)
        self.assertIn("₹125 crore", out)
        self.assertNotIn("New order", replay("healthy"))
