"""
ERA Waitlist Backend — FastAPI router
Postgres-based waitlist (SQLAlchemy 2.0; schema owned by Alembic) with:
  - Registration (name, email, phone, reason, heard_from, referral)
  - Position tracking (order + bonus points)
  - Action claiming: WhatsApp / email / LinkedIn share → +5 each (once per platform)
  - Confirmation email via Resend (uses RESEND_API_KEY from .env)
  - Auth logout (clears era_* cookies)
"""

import os
import string
import random
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from db.engine import SessionLocal
from db.models import Waitlist, WaitlistAction

router = APIRouter()


# ── Internal helpers ──────────────────────────────────────────────────────────

def _gen_code() -> str:
    """Generate unique 6-char referral code like ERA-X4F2KQ."""
    chars = string.ascii_uppercase + string.digits
    with SessionLocal() as db:
        while True:
            code = "ERA-" + "".join(random.choices(chars, k=6))
            row = db.scalar(
                select(Waitlist.id).where(Waitlist.referral_code == code)
            )
            if not row:
                return code


def _position_info(email: str) -> dict:
    """Return position data for a registered email."""
    with SessionLocal() as db:
        row = db.execute(
            select(
                Waitlist.id, Waitlist.name, Waitlist.bonus,
                Waitlist.referral_code, Waitlist.registered_at,
            ).where(Waitlist.email == email)
        ).first()
        if not row:
            return {}

        # Rank: sorted by (bonus DESC, registered_at ASC) — more bonus = higher up
        pos = db.scalar(
            select(func.count()).select_from(Waitlist).where(
                or_(
                    Waitlist.bonus > row.bonus,
                    (Waitlist.bonus == row.bonus) & (Waitlist.registered_at < row.registered_at),
                )
            )
        )
        position = (pos or 0) + 1

        total = db.scalar(select(func.count()).select_from(Waitlist))

        actions = db.scalars(
            select(WaitlistAction.action_type).where(WaitlistAction.email == email)
        ).all()
        claimed = list(actions)

        return {
            "name":            row.name,
            "email":           email,
            "position":        position,
            "total":           total,
            "bonus":           row.bonus,
            "claimed_actions": claimed,
            "referral_code":   row.referral_code,
        }


_BASE_URL = os.getenv("ERA_BASE_URL", "https://era.fintervue.com")


def _send_whatsapp(name: str, phone: str, position: int, code: str):
    """Send WhatsApp confirmation via Plivo (uses PLIVO_* env vars)."""
    auth_id    = os.getenv("PLIVO_AUTH_ID", "")
    auth_token = os.getenv("PLIVO_AUTH_TOKEN", "")
    src        = os.getenv("PLIVO_WHATSAPP_FROM", "")
    if not (auth_id and auth_token and src):
        print("[Waitlist] Plivo credentials not set — skipping WhatsApp", flush=True)
        return

    # Normalise destination: must start with country code, no +
    dst = phone.strip().lstrip("+")
    if not dst:
        return

    first        = name.split()[0]
    status_url   = f"{_BASE_URL}/waitlist/status?email="  # email appended by caller
    referral_url = f"{_BASE_URL}/waitlist?ref={code}"

    message = (
        f"Hi {first}! 🎉 You're *#{position}* on the ERA early access waitlist.\n\n"
        f"ERA is India's most obsessive equity research assistant — built for investors like you.\n\n"
        f"👇 *Jump the queue* — share your referral link:\n{referral_url}\n\n"
        f"📍 Track your position anytime:\n{_BASE_URL}/waitlist/status\n\n"
        f"_ERA — Equity Research Assistant · era.fintervue.com_"
    )

    try:
        import plivo
        client = plivo.RestClient(auth_id=auth_id, auth_token=auth_token)
        client.messages.create(
            src=src,
            dst=dst,
            text=message,
            type="whatsapp",
        )
        print(f"[Waitlist] WhatsApp → +{dst}", flush=True)
    except Exception as exc:
        print(f"[Waitlist] Plivo WhatsApp failed: {exc}", flush=True)


def _send_email(name: str, email: str, code: str, position: int):
    """Send confirmation email via Resend (uses RESEND_API_KEY from .env)."""
    api_key = os.getenv("RESEND_API_KEY", "")
    if not api_key:
        print("[Waitlist] RESEND_API_KEY not set — skipping confirmation email", flush=True)
        return

    first        = name.split()[0]
    status_url   = f"{_BASE_URL}/waitlist/status?email={email}"
    referral_url = f"{_BASE_URL}/waitlist?ref={code}"

    html = f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background:#07091a;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
<div style="max-width:520px;margin:40px auto;background:#111827;border:1px solid rgba(240,180,41,0.2);border-radius:16px;padding:40px;">
  <div style="text-align:center;margin-bottom:28px;">
    <div style="font-size:2rem;font-weight:900;color:#f0b429;letter-spacing:.06em;">ERA</div>
    <div style="color:#8892a4;font-size:.78rem;margin-top:4px;letter-spacing:.1em;text-transform:uppercase;">Equity Research Assistant</div>
  </div>
  <h2 style="color:#e8eaf0;font-size:1.35rem;margin:0 0 8px;">You're on the list, {first}! 🎉</h2>
  <p style="color:#8892a4;line-height:1.7;margin:0 0 24px;">
    You're currently <strong style="color:#f0b429;">#{position}</strong> on the ERA early access waitlist.
    Move up by sharing ERA with people who care about investing as much as you do.
  </p>
  <div style="background:#07091a;border:1px solid rgba(240,180,41,0.12);border-radius:12px;padding:18px;margin-bottom:24px;">
    <div style="font-size:.72rem;text-transform:uppercase;letter-spacing:.1em;color:#556070;margin-bottom:8px;">Your unique referral link</div>
    <div style="font-family:monospace;color:#f0b429;font-size:.88rem;word-break:break-all;">{referral_url}</div>
  </div>
  <div style="margin-bottom:28px;">
    <div style="font-size:.82rem;font-weight:700;color:#e8eaf0;margin-bottom:12px;">Jump the queue:</div>
    <table cellpadding="0" cellspacing="0" style="width:100%;">
      <tr>
        <td style="padding:4px 6px 4px 0;">
          <span style="background:rgba(34,197,94,.12);color:#22c55e;border-radius:20px;padding:5px 12px;font-size:.78rem;font-weight:600;white-space:nowrap;">📱 WhatsApp 5 people → +5 spots</span>
        </td>
      </tr>
      <tr>
        <td style="padding:4px 6px 4px 0;">
          <span style="background:rgba(34,197,94,.12);color:#22c55e;border-radius:20px;padding:5px 12px;font-size:.78rem;font-weight:600;white-space:nowrap;">✉️ Email 5 people → +5 spots</span>
        </td>
      </tr>
      <tr>
        <td style="padding:4px 0 4px 0;">
          <span style="background:rgba(34,197,94,.12);color:#22c55e;border-radius:20px;padding:5px 12px;font-size:.78rem;font-weight:600;white-space:nowrap;">💼 Share on LinkedIn → +5 spots</span>
        </td>
      </tr>
    </table>
  </div>
  <a href="{status_url}" style="display:block;text-align:center;background:#f0b429;color:#07091a;font-weight:800;padding:15px;border-radius:10px;text-decoration:none;font-size:.95rem;letter-spacing:.02em;">
    Track your position →
  </a>
  <p style="font-size:.7rem;color:#556070;text-align:center;margin-top:24px;line-height:1.6;">
    ERA is for informational purposes only. Not financial advice.<br>
    You signed up at era.fintervue.com
  </p>
</div>
</body>
</html>"""

    try:
        import resend
        resend.api_key = api_key
        resend.Emails.send({
            "from":    "ERA Early Access <era@fintervue.com>",
            "to":      [email],
            "subject": f"You're #{position} on the ERA waitlist 🚀",
            "html":    html,
        })
        print(f"[Waitlist] Confirmation email → {email}", flush=True)
    except Exception as exc:
        print(f"[Waitlist] Resend email failed: {exc}", flush=True)


# ── Request models ────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    name:       str
    email:      str
    phone:      Optional[str] = None
    reason:     Optional[str] = None
    heard_from: Optional[str] = None
    ref:        Optional[str] = None   # referral code that brought this person


class ActionRequest(BaseModel):
    email:       str
    action_type: str   # 'whatsapp' | 'email_share' | 'linkedin'


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/waitlist/register")
def register(req: RegisterRequest):
    email = req.email.lower().strip()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Invalid email address")

    with SessionLocal() as db:
        # Duplicate check
        if db.scalar(select(Waitlist.id).where(Waitlist.email == email)):
            raise HTTPException(status_code=409, detail="Email already on waitlist")

        # Validate referral code
        referrer = None
        if req.ref:
            referrer = db.scalar(
                select(Waitlist.email).where(Waitlist.referral_code == req.ref.strip())
            )

        code = _gen_code()
        now  = datetime.utcnow().isoformat()

        db.add(Waitlist(
            name=req.name.strip(),
            email=email,
            phone=req.phone or None,
            reason=req.reason or None,
            heard_from=req.heard_from or None,
            referral_code=code,
            referred_by=referrer,
            registered_at=now,
        ))
        db.commit()

    info = _position_info(email)

    # Fire-and-forget email
    try:
        _send_email(req.name.strip(), email, code, info.get("position", 1))
    except Exception as exc:
        print(f"[Waitlist] send_email error: {exc}", flush=True)

    # Fire-and-forget WhatsApp (only if phone provided)
    if req.phone:
        try:
            _send_whatsapp(req.name.strip(), req.phone, info.get("position", 1), code)
        except Exception as exc:
            print(f"[Waitlist] send_whatsapp error: {exc}", flush=True)

    return {
        "ok":            True,
        "position":      info.get("position"),
        "total":         info.get("total"),
        "referral_code": code,
        "status_url":    f"/waitlist/status?email={email}",
    }


@router.get("/waitlist/status-data")
def status_data(email: str):
    """JSON status for the live tracker page — called client-side via fetch."""
    email = email.lower().strip()
    with SessionLocal() as db:
        if not db.scalar(select(Waitlist.id).where(Waitlist.email == email)):
            raise HTTPException(status_code=404, detail="Email not found on waitlist")
    return _position_info(email)


@router.post("/waitlist/action")
def claim_action(req: ActionRequest):
    email       = req.email.lower().strip()
    action_type = req.action_type.lower().strip()

    VALID = {"whatsapp", "email_share", "linkedin"}
    if action_type not in VALID:
        raise HTTPException(status_code=400, detail=f"action_type must be one of {VALID}")

    with SessionLocal() as db:
        if not db.scalar(select(Waitlist.id).where(Waitlist.email == email)):
            raise HTTPException(status_code=404, detail="Email not found on waitlist")

        try:
            db.add(WaitlistAction(
                email=email,
                action_type=action_type,
                claimed_at=datetime.utcnow().isoformat(),
            ))
            db.execute(
                update(Waitlist)
                .where(Waitlist.email == email)
                .values(bonus=Waitlist.bonus + 5)
            )
            db.commit()
            new_claim = True
        except IntegrityError:
            db.rollback()
            new_claim = False

    info = _position_info(email)
    return {
        "ok":        True,
        "new_claim": new_claim,
        "message":   "🎉 +5 positions earned!" if new_claim else "Already claimed",
        "position":  info.get("position"),
        "bonus":     info.get("bonus"),
    }


@router.get("/waitlist/count")
def waitlist_count():
    """Public count — used on landing page to show "X people on waitlist"."""
    with SessionLocal() as db:
        total = db.scalar(select(func.count()).select_from(Waitlist))
    return {"total": total}


# ── Auth logout ───────────────────────────────────────────────────────────────

@router.post("/auth/logout")
def logout(response: Response):
    """Clear all ERA session cookies."""
    for cookie in ("era_user_name", "era_user_email", "era_user_picture"):
        response.delete_cookie(cookie, path="/")
    return {"ok": True}
