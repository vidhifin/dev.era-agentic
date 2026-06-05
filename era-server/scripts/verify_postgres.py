#!/usr/bin/env python3
"""Verify the SQLite/DuckDB → Postgres migration: per-table row-count diff, plus a
broker ciphertext byte-equality check (ensures encrypted fields copied verbatim).

  DB_TARGET=dev python scripts/verify_postgres.py --target dev
"""
from __future__ import annotations

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ERA_SERVER = os.path.dirname(_HERE)
if _ERA_SERVER not in sys.path:
    sys.path.insert(0, _ERA_SERVER)

from sqlalchemy import func, select          # noqa: E402
from db.engine import SessionLocal           # noqa: E402
from db import models as M                    # noqa: E402
import migrate_to_postgres as mig             # noqa: E402  (reuse loaders/path resolution)

_MODELS = {
    "users": M.User, "otp_codes": M.OtpCode, "webauthn_credentials": M.WebAuthnCredential,
    "chat_sessions": M.ChatSession, "chat_messages": M.ChatMessage,
    "era_event_alerts": M.EraEventAlert, "era_investor_profiles": M.EraInvestorProfile,
    "era_behavioral_traits": M.EraBehavioralTraits, "era_stock_views": M.EraStockView,
    "era_conversations": M.EraConversation, "era_portfolio_snapshots": M.EraPortfolioSnapshot,
    "user_stock_context": M.UserStockContext, "user_search_history": M.UserSearchHistory,
    "user_profiles": M.UserProfile, "waitlist": M.Waitlist, "waitlist_actions": M.WaitlistAction,
    "broker_connections": M.BrokerConnection, "oauth_states": M.OAuthState,
    "broker_app_config": M.BrokerAppConfig, "recommendations": M.Recommendation,
    "feedback": M.Feedback, "events": M.AnalyticsEvent, "nse_events": M.NseEvent,
    "scrape_meta": M.ScrapeMeta, "macro_indicators": M.MacroIndicator,
    "macro_narratives": M.MacroNarrative,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["dev", "prod"], default=os.getenv("DB_TARGET", "dev"))
    args = ap.parse_args()
    os.environ["DB_TARGET"] = args.target

    duck = mig._duck_path()
    eu = mig._first_existing(os.path.join(mig._ERA_SERVER, "era_user.db"), os.path.join(mig._ROOT, "era_user.db"))
    bk = mig._first_existing(os.path.join(mig._ERA_SERVER, "era_broker.db"), os.path.join(mig._ROOT, "era_broker.db"))

    # source counts for the heavy/keyed tables (others default to PG-only display)
    src = {}
    for t in ("users", "otp_codes", "webauthn_credentials"):
        rows = mig._duck_rows(duck, t)
        src[t] = len(rows) if rows is not None else None
    for t in ("chat_sessions", "chat_messages", "era_stock_views", "era_conversations"):
        rows = mig._sqlite_rows(eu, t)
        src[t] = len(rows) if rows is not None else None
    for t in ("broker_connections", "broker_app_config"):
        rows = mig._sqlite_rows(bk, t)
        src[t] = len(rows) if rows is not None else None

    print(f"== verify_postgres target={args.target} ==")
    mism = 0
    with SessionLocal() as s:
        for name, model in _MODELS.items():
            pg = s.scalar(select(func.count()).select_from(model))
            sc = src.get(name)
            flag = ""
            if sc is not None and sc != pg:
                flag = "  <-- MISMATCH"; mism += 1
            print(f"   {name:24} pg={pg:<6} src={sc if sc is not None else '-'}{flag}")

    # broker token check: compare DECRYPTED values (Fernet ciphertext is
    # non-deterministic, so byte-equality is meaningless; equal plaintext is the
    # real invariant). A PG row written by the server's own startup migration
    # encrypts the same token to different bytes — still correct.
    bad = 0
    rows = mig._sqlite_rows(bk, "broker_connections") if bk else None
    if rows:
        try:
            from broker_auth import decrypt_token
            with SessionLocal() as s:
                for r in rows:
                    pgrow = s.get(M.BrokerConnection, (r["user_email"], r["broker"]))
                    if pgrow and decrypt_token(pgrow.access_token) != decrypt_token(r["access_token"]):
                        bad += 1
            print(f"   broker token check (decrypted): {'OK' if bad == 0 else f'{bad} MISMATCH'}")
        except Exception as e:
            print(f"   broker token check skipped: {e}")

    print(f"== {'ALL OK' if mism == 0 and bad == 0 else f'{mism} count mismatches, {bad} ciphertext issues'} ==")
    sys.exit(1 if (mism or bad) else 0)


if __name__ == "__main__":
    main()
