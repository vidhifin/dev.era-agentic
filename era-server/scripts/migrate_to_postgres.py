#!/usr/bin/env python3
"""One-time, idempotent migration of APP data from the legacy SQLite/DuckDB files
into Postgres.

- Auth tables (users / otp_codes / webauthn_credentials) are read OUT of the
  analytical india_market.duckdb (where they used to live) into Postgres.
- All other app data is read from the legacy SQLite files.
- Analytical market data (prices/financials/etc.) is NOT migrated — it stays in
  DuckDB.

Safe to re-run: every insert is ON CONFLICT DO NOTHING keyed on the PK, and
integer sequences are re-synced at the end.

Usage:
  DB_TARGET=dev  python scripts/migrate_to_postgres.py --target dev  [--dry-run]
  DB_TARGET=prod python scripts/migrate_to_postgres.py --target prod
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))      # era-server/scripts
_ERA_SERVER = os.path.dirname(_HERE)                    # era-server
_ROOT = os.path.dirname(_ERA_SERVER)                    # era-agentic
_PARENT = os.path.dirname(_ROOT)                        # Code/
if _ERA_SERVER not in sys.path:
    sys.path.insert(0, _ERA_SERVER)

from sqlalchemy import text                              # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from db.engine import SessionLocal, get_engine           # noqa: E402
from db import models as M                                # noqa: E402


def _first_existing(*paths):
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def _duck_path():
    return _first_existing(
        os.getenv("LOCAL_DB_PATH", "").strip() or None,
        os.path.join(_ERA_SERVER, "india_market.duckdb"),
        os.path.join(_ROOT, "india_market.duckdb"),
        os.path.join(_PARENT, "india_market.duckdb"),
    )


def _sqlite_rows(db_path, table):
    if not db_path or not os.path.exists(db_path):
        return None
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f"SELECT * FROM {table}").fetchall()]
    except sqlite3.OperationalError:
        return None   # table absent
    finally:
        con.close()


def _duck_rows(db_path, table):
    if not db_path or not os.path.exists(db_path):
        return None
    import duckdb
    con = duckdb.connect(db_path, read_only=True)
    try:
        cur = con.execute(f"SELECT * FROM {table}")
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception:
        return None
    finally:
        con.close()


def _upsert(model, rows, dry):
    if rows is None:
        return ("absent", 0, 0)
    cols = {c.name for c in model.__table__.columns}
    cleaned = [{k: v for k, v in r.items() if k in cols} for r in rows]
    if dry:
        return ("ok", len(cleaned), 0)
    inserted = 0
    with SessionLocal() as s:
        for r in cleaned:
            res = s.execute(pg_insert(model.__table__).values(**r).on_conflict_do_nothing())
            inserted += res.rowcount or 0
        s.commit()
    return ("ok", len(cleaned), inserted)


# Integer autoincrement PK tables whose ids we copy verbatim → need a setval after.
_SEQFIX = ["chat_messages", "era_event_alerts", "waitlist", "waitlist_actions",
           "feedback", "events", "nse_events", "user_search_history"]


def _resync_sequences(dry):
    if dry:
        return
    with get_engine().begin() as c:
        for t in _SEQFIX:
            c.execute(text(
                "SELECT setval(pg_get_serial_sequence(:t, 'id'), "
                "GREATEST((SELECT COALESCE(MAX(id), 0) FROM " + t + "), 1), true)"
            ), {"t": t})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["dev", "prod"], default=os.getenv("DB_TARGET", "dev"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    os.environ["DB_TARGET"] = args.target

    duck = _duck_path()
    eu = _first_existing(os.path.join(_ERA_SERVER, "era_user.db"), os.path.join(_ROOT, "era_user.db"))
    wl = _first_existing(os.path.join(_ERA_SERVER, "waitlist.db"), os.path.join(_ROOT, "waitlist.db"))
    bk = _first_existing(os.path.join(_ERA_SERVER, "era_broker.db"), os.path.join(_ROOT, "era_broker.db"))
    rc = _first_existing(os.path.join(_ERA_SERVER, "era_recommendations.db"), os.path.join(_ROOT, "era_recommendations.db"))
    fb = _first_existing(os.path.join(_ROOT, "era_feedback.db"), os.path.join(_ERA_SERVER, "era_feedback.db"))
    an = _first_existing(os.path.join(_ROOT, "era_analytics.db"), os.path.join(_ERA_SERVER, "era_analytics.db"))
    nse = _first_existing(os.path.join(_ERA_SERVER, "era_nse_calendar.db"), os.path.join(_ROOT, "era_nse_calendar.db"))
    mac = _first_existing(os.path.join(_ERA_SERVER, "era_macro_web.db"), os.path.join(_ROOT, "era_macro_web.db"))

    # (label, rows-or-None, model)
    jobs = [
        ("users", _duck_rows(duck, "users"), M.User),
        ("otp_codes", _duck_rows(duck, "otp_codes"), M.OtpCode),
        ("webauthn_credentials", _duck_rows(duck, "webauthn_credentials"), M.WebAuthnCredential),
        ("chat_sessions", _sqlite_rows(eu, "chat_sessions"), M.ChatSession),
        ("chat_messages", _sqlite_rows(eu, "chat_messages"), M.ChatMessage),
        ("era_event_alerts", _sqlite_rows(eu, "era_event_alerts"), M.EraEventAlert),
        ("era_investor_profiles", _sqlite_rows(eu, "era_investor_profiles"), M.EraInvestorProfile),
        ("era_behavioral_traits", _sqlite_rows(eu, "era_behavioral_traits"), M.EraBehavioralTraits),
        ("era_stock_views", _sqlite_rows(eu, "era_stock_views"), M.EraStockView),
        ("era_conversations", _sqlite_rows(eu, "era_conversations"), M.EraConversation),
        ("era_portfolio_snapshots", _sqlite_rows(eu, "era_portfolio_snapshots"), M.EraPortfolioSnapshot),
        ("user_stock_context", _sqlite_rows(eu, "user_stock_context"), M.UserStockContext),
        ("user_search_history", _sqlite_rows(eu, "user_search_history"), M.UserSearchHistory),
        ("user_profiles", _sqlite_rows(eu, "user_profiles"), M.UserProfile),
        ("waitlist", _sqlite_rows(wl, "waitlist"), M.Waitlist),
        ("waitlist_actions", _sqlite_rows(wl, "waitlist_actions"), M.WaitlistAction),
        ("broker_connections", _sqlite_rows(bk, "broker_connections"), M.BrokerConnection),
        ("oauth_states", _sqlite_rows(bk, "oauth_states"), M.OAuthState),
        ("broker_app_config", _sqlite_rows(bk, "broker_app_config"), M.BrokerAppConfig),
        ("recommendations", _sqlite_rows(rc, "recommendations"), M.Recommendation),
        ("feedback", _sqlite_rows(fb, "feedback"), M.Feedback),
        ("events", _sqlite_rows(an, "events"), M.AnalyticsEvent),
        ("nse_events", _sqlite_rows(nse, "nse_events"), M.NseEvent),
        ("scrape_meta", _sqlite_rows(nse, "scrape_meta"), M.ScrapeMeta),
        ("macro_indicators", _sqlite_rows(mac, "macro_indicators"), M.MacroIndicator),
        ("macro_narratives", _sqlite_rows(mac, "macro_narratives"), M.MacroNarrative),
    ]

    print(f"== migrate_to_postgres → target={args.target} dry_run={args.dry_run} ==")
    print(f"   duckdb(auth)={duck}\n   era_user.db={eu}  broker={bk}  analytics={an}  feedback={fb}")
    total = 0
    for label, rows, model in jobs:
        status, seen, ins = _upsert(model, rows, args.dry_run)
        total += ins
        print(f"   {label:24} {status:7} read={seen if rows is not None else '-':>5} inserted={ins}")

    _resync_sequences(args.dry_run)
    print(f"== done. inserted {total} rows. sequences re-synced. ==")


if __name__ == "__main__":
    main()
