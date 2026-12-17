"""Install into a clean Bagged 127ca619 checkout. No credentials or exchange access needed."""

import hashlib
import html
import re
import runpy
import sys
import time
from pathlib import Path

BASE = "f79f1967dbdc514aa12635cec46a8ae0c6206a9e"
DENY = re.compile(
    r"\b(?:cancell?\w*|terminat\w*|withdraw\w*|amend\w*|corrigendum|revoked|"
    r"not (?:yet )?(?:been )?(?:awarded|received|won|secured)|no new orders?|"
    r"non.binding|letter of intent|mou|memorandum of understanding|lowest bidder|"
    r"l[ -]?1|preferred bidder|subject to approval|proposed|expected to receive)\b",
    re.I,
)
AWARD = re.compile(
    r"\b(?:(?:has been awarded|received|secured|won|bagged|bags|wins|receipt of|"
    r"award of|awarded to (?:us|the company)|signed|executed)\b[^.;]{0,80}?"
    r"\b(?:orders?|contracts?|loa|letter of (?:award|acceptance))|"
    r"(?:orders?|contracts?) (?:has been |was )?(?:received|secured|won|awarded to us))\b",
    re.I,
)


def confirmed(result, text):
    if (
        not result.is_order
        or result.is_amendment
        or result.order_type in {"loi", "mou", "l1", "amendment"}
    ):
        return False
    text = " ".join(text.split())
    return bool(AWARD.search(text) and not DENY.search(text))


def setup(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS option_d(
        id TEXT PRIMARY KEY, first_message TEXT, followup TEXT,
        stage INTEGER DEFAULT 0, due REAL DEFAULT 0, company TEXT, exchange TEXT, amount REAL, filed TEXT)"""
    )


def deliver(conn, send, stage, key=None):
    rows = conn.execute(
        """SELECT id, first_message, followup FROM option_d
        WHERE stage=? AND due<=? AND (? IS NULL OR id=?)""",
        (stage, time.time(), key, key),
    ).fetchall()
    for identifier, first, second in rows:
        message = first if stage == 0 else second
        if not message:
            continue
        try:
            ok, _ = send(message)
        except Exception:
            ok = False
        if not ok:
            print("Option D delivery pending. Check Telegram configuration.")
        conn.execute(
            "UPDATE option_d SET stage=?,due=? WHERE id=?",
            (stage + int(ok), 0 if ok else time.time() + 300, identifier),
        )
        conn.commit()


def primary(conn, send, rec, company, result, pdf_text, filed, dry, stats):
    text = " ".join(filter(None, [rec.get("headline"), rec.get("body"), pdf_text]))
    if not confirmed(result, text):
        return False
    value = result.order_value_inr
    if (
        value
        and conn.execute(
            """SELECT 1 FROM option_d WHERE company=? AND exchange<>?
        AND amount=? AND abs(julianday(filed)-julianday(?))<=3""",
            (company["company_id"], rec["exchange"], value, filed),
        ).fetchone()
    ):
        stats["n_duplicates"] += 1
        return False
    if dry:
        stats["n_alerts"] += 1
        return False
    value = result.order_value_inr
    amount = (
        f"₹{value/1e7:,.4f}".rstrip("0").rstrip(".") + " crore"
        if value
        else "Value unavailable"
    )
    if result.value_is_range:
        amount = "Range disclosed — see filing"
    key = rec["ann_id"]
    title = html.escape(company["name"])
    url = rec.get("pdf_url") or ""
    link = "\n" + html.escape(url) if url.startswith("https://") else ""
    msg = f"<b>New contract</b> · {title}\n{amount}\n{html.escape(str(rec['exchange']))} · {html.escape(str(key))}{link}"
    added = conn.execute(
        "INSERT OR IGNORE INTO option_d(id,first_message,company,exchange,amount,filed) VALUES(?,?,?,?,?,?)",
        (key, msg, company["company_id"], rec["exchange"], value, filed),
    ).rowcount
    conn.commit()
    if added:
        deliver(conn, send, 0, key)
        stats["n_alerts"] += conn.execute(
            "SELECT stage FROM option_d WHERE id=?", (key,)
        ).fetchone()[0]
    return bool(added)


def followup(conn, row, company):
    lines = [
        "<b>Financial follow-up</b> · " + html.escape(company["name"]),
        "Filing " + html.escape(str(row["ann_id"])),
        f"Bagged priority {row['tier']} · {row['score']:.1f}/100",
        "Data quality " + html.escape(str(row["data_quality"])),
    ]
    rev = row.get("ttm_revenue_inr")
    val = row.get("order_value_inr")
    cap = row.get("market_cap_inr")
    if cap and cap > 0:
        lines.append(f"Market cap ₹{cap/1e7:,.2f} crore")
    if rev and rev > 0:
        lines.append(f"Trailing 12-month revenue ₹{rev/1e7:,.2f} crore")
    if rev and rev > 0 and val and not row["value_is_range"]:
        lines.append(f"Order / trailing revenue {100*val/rev:.2f}%")
    else:
        lines.append("Order / trailing revenue unavailable")
    conn.execute(
        "UPDATE option_d SET followup=? WHERE id=?", ("\n".join(lines), row["ann_id"])
    )
    conn.commit()


def transform(source):
    raw = source.encode()
    if hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest() != BASE:
        raise SystemExit(
            "Expected unmodified Bagged pipeline at 127ca619. No files changed."
        )

    def insert_before(marker, block):
        nonlocal source
        if source.count(marker) != 1:
            raise SystemExit("Unexpected Bagged layout")
        source = source.replace(marker, block + "\n" + marker)

    insert_before(
        "        for rec in records:\n            rec[",
        """        from . import option_d
        deferred_d = []
        option_d.setup(conn)
        if not dry_run:
            option_d.deliver(conn, send_telegram, 0)""",
    )
    start = source.index("                funds = fund_src.resolve")
    end = source.index("                history = company_order_history", start)
    block = source[start:end]
    source = (
        source[:start]
        + """                notify_d = option_d.primary(conn, send_telegram, rec, company, result,
                                            pdf_text, ann_row["filed_at"], dry_run, stats)
                deferred_d.append((rec, company, result, ann_row, notify_d))
            except Exception as exc:
                log.exception("Extraction failed")
                stats["errors"].append(type(exc).__name__)

        for rec, company, result, ann_row, notify_d in deferred_d:
            try:
                try:
"""
        + "".join("    " + line for line in block.splitlines(True))
        + """                except Exception:
                    funds = None
                    log.warning("Financial enrichment unavailable")
"""
        + source[end:]
    )
    start = source.index("                dup_of = _duplicate_order_id", start)
    end = source.index("            except Exception as exc:", start)
    source = source[:start] + """                if notify_d:
                    option_d.followup(conn, order_row, company)

""" + source[end:]
    insert_before(
        "        if watch_rows and not dry_run:",
        """        if not dry_run:
            option_d.deliver(conn, send_telegram, 1)""",
    )
    compile(source, "pipeline.py", "exec")
    return source


def check(root):
    import os
    from unittest.mock import patch
    from types import SimpleNamespace
    from tempfile import TemporaryDirectory

    sys.path.insert(0, str(root))
    os.environ["TELEGRAM_BOT_TOKEN"] = ""
    with TemporaryDirectory() as tmp:
        with patch("tempfile.mkdtemp", return_value=tmp):
            fixture = runpy.run_path(str(root / "tests/test_pipeline_smoke.py"))
        p = fixture["pipeline"]
        if (
            not hasattr(p, "__file__")
            or Path(p.__file__).resolve().parent != root / "order_scanner"
        ):
            raise RuntimeError("Wrong Bagged path")
        events = []

        def send(msg):
            events.append(msg)
            return True, None

        resolve = p.fund_src.resolve

        def funds(conn, company, **kwargs):
            events.append("financial lookup")
            return resolve(conn, company, **kwargs)

        p.fund_src.resolve = funds
        p.send_telegram = send
        p.send_digest = lambda *_: sys.exit("Unexpected digest")
        sample = fixture["FAKE"]
        sample.append(
            dict(
                sample[1],
                native_id="N5",
                headline="New work order",
                body="We have received a work order from XYZ Limited for supply of equipment.",
            )
        )
        sample.append(dict(sample[0], exchange="NSE", native_id="N6"))
        result = p.run_scan(force=True)
        assert result["n_duplicates"] == 1, result
        assert not result["errors"], result["errors"]
        assert (
            events[0].startswith("<b>New contract") and events[3] == "financial lookup"
        ), events
        assert sum("New contract" in x for x in events) == 3, events
        assert sum("Financial follow-up" in x for x in events) == 3, events
        assert any("36.96" in x for x in events) and any(
            "Value unavailable" in x for x in events
        )
        assert not any("Delta Cancel" in x for x in events)
        assert not p.run_scan(force=True)["n_alerts"]
        obj = SimpleNamespace(
            is_order=True, is_amendment=False, order_type="work_order"
        )
        for phrase in (
            "L1 bidder",
            "not received",
            "MoU",
            "letter of intent",
            "cancelled",
        ):
            assert not confirmed(obj, phrase + " received an order")
        with fixture["connect"]() as conn:
            conn.execute(
                "INSERT INTO option_d(id,first_message,followup) VALUES('retry','first','second')"
            )
            with patch("builtins.print"):
                deliver(conn, lambda _: (False, None), 0)
            deliver(conn, send, 1)
            assert "second" not in events
            conn.execute("UPDATE option_d SET due=0 WHERE id='retry'")
            deliver(conn, send, 0)
            deliver(conn, send, 1)
            assert events[-2:] == ["first", "second"]
        print(
            "PASS: 3 primary alerts, 3 follow-ups, exclusions, deduplication and ordered retry. Offline only."
        )


if __name__ == "__main__":
    root = Path.cwd().resolve()
    target = root / "order_scanner/pipeline.py"
    plugin = target.with_name("option_d.py")
    if sys.argv[1:] == ["install"]:
        source = target.read_text(encoding="utf8")
        patched = transform(source)
        if plugin.exists():
            raise SystemExit("option_d.py already exists")
        backup = target.with_suffix(".py.before-option-d")
        if backup.exists():
            raise SystemExit("Backup already exists")
        backup.write_bytes(target.read_bytes())
        plugin.write_bytes(Path(__file__).read_bytes())
        temp = target.with_suffix(".option_d.tmp")
        temp.write_text(patched, encoding="utf8")
        temp.replace(target)
        print("Option D installed locally. No scans started.")
    elif sys.argv[1:] == ["undo"]:
        backup = target.with_suffix(".py.before-option-d")
        if (
            target.read_text(encoding="utf8")
            != transform(backup.read_text(encoding="utf8"))
            or plugin.read_bytes() != Path(__file__).read_bytes()
        ):
            raise SystemExit("Local changes detected. Restore manually.")
        backup.replace(target)
        plugin.unlink()
    elif sys.argv[1:] == ["check"]:
        check(root)
    else:
        sys.exit("From Bagged run this script with install or check")
