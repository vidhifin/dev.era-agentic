#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# ERA Blog Automation — Cron Installer
# Run this ONCE on your EC2 server to set up everything.
#
# Usage:
#   chmod +x setup_cron.sh
#   ./setup_cron.sh
# ─────────────────────────────────────────────────────────────────────────────

set -e  # exit on any error

BLOG_DIR="$(cd "$(dirname "$0")" && pwd)"
RUNNER="$BLOG_DIR/run_blog.sh"
ENV_FILE="$BLOG_DIR/.env.local"
LOG_DIR="$BLOG_DIR/logs"

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  ERA Blog Automation — Server Setup"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""

# ── 1. Install Python dependencies ───────────────────────────────────────────
echo "📦 Installing Python dependencies..."
pip3 install -r "$BLOG_DIR/requirements.txt" -q
echo "   ✅ Done"

# ── 2. Create logs directory ─────────────────────────────────────────────────
mkdir -p "$LOG_DIR"
echo "📁 Log directory: $LOG_DIR"

# ── 3. Make runner executable ────────────────────────────────────────────────
chmod +x "$RUNNER"
echo "🔑 Made $RUNNER executable"

# ── 4. Check .env.local exists and has the EC2 URL set ───────────────────────
echo ""
if [ ! -f "$ENV_FILE" ]; then
    echo "⚠️  .env.local not found — creating template..."
    cat > "$ENV_FILE" << 'EOF'
# Set your actual values below
GEMINI_API_KEY=
PUBLISH_API_URL=http://localhost:5050/api/blogs
BLOG_ADMIN_KEY=era-blog-secret-2025
EOF
    echo "   Created $ENV_FILE"
    echo "   ➜  Fill in GEMINI_API_KEY before the cron runs!"
fi

# Show current PUBLISH_API_URL
API_URL=$(grep "^PUBLISH_API_URL" "$ENV_FILE" 2>/dev/null | cut -d= -f2-)
echo "🌐 PUBLISH_API_URL = ${API_URL:-not set}"
if [[ "$API_URL" == *"localhost"* ]]; then
    echo "   ✅ Using localhost (automation runs on same EC2 as Flask — correct)"
fi

# ── 5. Install cron jobs ──────────────────────────────────────────────────────
#
# Schedule (IST → UTC):
#   10:00 AM IST  =  04:30 UTC
#    5:00 PM IST  =  11:30 UTC
#
echo ""
echo "⏰ Installing cron jobs (UTC times)..."

CRON_10AM="30 4 * * * $RUNNER"
CRON_5PM="30 11 * * * $RUNNER"

# Remove any existing ERA blog cron entries, then add fresh ones
( crontab -l 2>/dev/null | grep -v "run_blog.sh" ; echo "$CRON_10AM" ; echo "$CRON_5PM" ) | crontab -

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  ✅ Cron jobs installed:"
crontab -l | grep "run_blog.sh"
echo ""
echo "  Schedule:"
echo "    10:00 AM IST  →  04:30 UTC  (daily)"
echo "     5:00 PM IST  →  11:30 UTC  (daily)"
echo ""
echo "  Logs:  $LOG_DIR/YYYY-MM-DD.log"
echo ""
echo "  Test run now:  $RUNNER"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
