import { NextRequest, NextResponse } from "next/server";
import { Resend } from "resend";

// Request-only route — never statically evaluated at build time.
export const dynamic = "force-dynamic";

// Lazy singleton: the Resend client is created on the first request, NOT at module
// load. Next evaluates this module during "collect page data" at build time, and
// `new Resend()` throws when RESEND_API_KEY is absent — which fails the build.
// Lazy-init removes that build dependency.
let _resend: Resend | null = null;
function getResend(): Resend | null {
  const key = process.env.RESEND_API_KEY;
  if (!key) return null;
  if (!_resend) _resend = new Resend(key);
  return _resend;
}

export async function POST(req: NextRequest) {
  const { email } = await req.json();

  if (!email || !email.includes("@")) {
    return NextResponse.json({ error: "Invalid email" }, { status: 400 });
  }

  const resend = getResend();
  if (!resend) {
    return NextResponse.json({ error: "Email service not configured" }, { status: 503 });
  }

  try {
    await resend.emails.send({
      from: "Intrynsic <era@fintervue.com>",
      to: [email],
      subject: "Welcome to Intrynsic updates",
      html: `<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background:#07091a;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
<div style="max-width:520px;margin:40px auto;background:#111827;border:1px solid rgba(240,180,41,0.2);border-radius:16px;padding:40px;">
  <div style="text-align:center;margin-bottom:28px;">
    <div style="font-size:2rem;font-weight:900;color:#f0b429;letter-spacing:.06em;">Intrynsic</div>
    <div style="color:#8892a4;font-size:.78rem;margin-top:4px;letter-spacing:.1em;text-transform:uppercase;">Equity Research Assistant</div>
  </div>
  <h2 style="color:#e8eaf0;font-size:1.35rem;margin:0 0 8px;">You're subscribed!</h2>
  <p style="color:#8892a4;line-height:1.7;margin:0 0 24px;">
    Thanks for subscribing to Intrynsic updates. You'll get the latest news, features, and market insights delivered straight to your inbox.
  </p>
  <a href="https://era.fintervue.com" style="display:block;text-align:center;background:#f0b429;color:#07091a;font-weight:800;padding:15px;border-radius:10px;text-decoration:none;font-size:.95rem;letter-spacing:.02em;">
    Explore Intrynsic →
  </a>
  <p style="font-size:.7rem;color:#556070;text-align:center;margin-top:24px;line-height:1.6;">
    Intrynsic is for informational purposes only. Not financial advice.
  </p>
</div>
</body>
</html>`,
    });

    return NextResponse.json({ ok: true });
  } catch (err: any) {
    console.error("[Subscribe] Resend error:", err);
    return NextResponse.json({ error: "Failed to send email" }, { status: 500 });
  }
}
