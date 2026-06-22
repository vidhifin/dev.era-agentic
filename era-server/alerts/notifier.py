"""
notifier.py — Sends emails via Resend and WhatsApp messages via Plivo.
Reads all credentials from environment variables (loaded from .env).
"""

import os
from dotenv import load_dotenv

# Load .env — check era-server/ first, then fall back to repo root (era-agentic/)
_SERVER_DIR = os.path.dirname(os.path.dirname(__file__))
_ENV_PATH = os.path.join(_SERVER_DIR, ".env")
if not os.path.exists(_ENV_PATH):
    _ENV_PATH = os.path.join(os.path.dirname(_SERVER_DIR), ".env")
load_dotenv(_ENV_PATH)

RESEND_API_KEY      = os.getenv("RESEND_API_KEY", "")
PLIVO_AUTH_ID       = os.getenv("PLIVO_AUTH_ID", "")
PLIVO_AUTH_TOKEN    = os.getenv("PLIVO_AUTH_TOKEN", "")
PLIVO_WA_FROM       = os.getenv("PLIVO_WHATSAPP_FROM", "")
ALERT_EMAIL_TO      = os.getenv("ALERT_EMAIL_TO", "")
ALERT_WHATSAPP_TO   = os.getenv("ALERT_WHATSAPP_TO", "")
ALERT_EMAIL_FROM    = os.getenv("ALERT_EMAIL_FROM", "ERA Alerts <onboarding@resend.dev>")
PLIVO_MORNING_BRIEF_TEMPLATE = os.getenv("PLIVO_MORNING_BRIEF_TEMPLATE_NAME", "morning_brief")
PLIVO_TEMPLATE_LANG = os.getenv("PLIVO_WHATSAPP_TEMPLATE_LANG", "en")


# ── Email via Resend ──────────────────────────────────────────────────

def send_email(subject: str, html: str, text: str = "") -> bool:
    """Send an HTML email via Resend. Returns True on success."""
    if not RESEND_API_KEY:
        print("[notifier] RESEND_API_KEY not set — skipping email")
        return False
    if not ALERT_EMAIL_TO:
        print("[notifier] ALERT_EMAIL_TO not set — skipping email")
        return False
    try:
        import resend
        resend.api_key = RESEND_API_KEY
        params = {
            "from":    ALERT_EMAIL_FROM,
            "to":      [ALERT_EMAIL_TO],
            "subject": subject,
            "html":    html,
        }
        if text:
            params["text"] = text
        r = resend.Emails.send(params)
        print(f"[notifier] Email sent — id: {r.get('id', '?')}")
        return True
    except Exception as e:
        print(f"[notifier] Email FAILED: {e}")
        return False


# ── WhatsApp via Plivo ────────────────────────────────────────────────

def send_whatsapp(message: str, to: str = None) -> bool:
    """Send a WhatsApp text message via Plivo. Returns True on success."""
    if not (PLIVO_AUTH_ID and PLIVO_AUTH_TOKEN and PLIVO_WA_FROM):
        print("[notifier] Plivo credentials not set — skipping WhatsApp")
        return False
    dst = to or ALERT_WHATSAPP_TO
    if not dst:
        print("[notifier] ALERT_WHATSAPP_TO not set — skipping WhatsApp")
        return False
    try:
        import plivo
        client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)
        response = client.messages.create(
            src   = PLIVO_WA_FROM,
            dst   = dst,
            text  = message,
            type_ = "whatsapp",
        )
        print(f"[notifier] WhatsApp sent — {response}")
        return True
    except Exception as e:
        print(f"[notifier] WhatsApp FAILED: {e}")
        return False


def send_whatsapp_template(
    params: list,
    to: str = None,
    template_name: str = None,
    lang: str = None,
) -> bool:
    """Send a WhatsApp template message via Plivo.

    params maps positionally to {{1}}, {{2}}, … in the approved template body.
    """
    if not (PLIVO_AUTH_ID and PLIVO_AUTH_TOKEN and PLIVO_WA_FROM):
        print("[notifier] Plivo credentials not set — skipping WhatsApp template")
        return False
    dst = to or ALERT_WHATSAPP_TO
    if not dst:
        print("[notifier] ALERT_WHATSAPP_TO not set — skipping WhatsApp template")
        return False
    tpl_name = template_name or PLIVO_MORNING_BRIEF_TEMPLATE
    tpl_lang = lang or PLIVO_TEMPLATE_LANG
    try:
        import plivo
        from plivo.utils.template import Template, Component, Parameter
        client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)
        # Build with proper objects so the SDK's is_template() validator passes
        template = Template(
            name=tpl_name,
            language=tpl_lang,
            components=[
                Component(
                    type="body",
                    parameters=[Parameter(type="text", text=str(p)) for p in params],
                )
            ],
        )
        # SDK does template.__dict__ but doesn't recurse into Component/Parameter,
        # causing JSON serialization to fail. Replace with plain dicts beforehand.
        template.components = [
            {
                "type": c.type,
                "parameters": [{"type": p.type, "text": p.text} for p in c.parameters],
            }
            for c in template.components
        ]
        response = client.messages.create(
            src=PLIVO_WA_FROM,
            dst=dst,
            type_="whatsapp",
            template=template,
        )
        print(f"[notifier] WhatsApp template '{tpl_name}' sent — {response}")
        return True
    except Exception as e:
        print(f"[notifier] WhatsApp template FAILED: {e}")
        return False
