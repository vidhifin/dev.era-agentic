#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  Install the ERA daily-update launchd job on macOS.
#  Run once:  bash install_cron.sh
#  To remove: bash install_cron.sh --uninstall
# ─────────────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLIST_SRC="$SCRIPT_DIR/com.era.daily-update.plist"
PLIST_DST="$HOME/Library/LaunchAgents/com.era.daily-update.plist"
LABEL="com.era.daily-update"

if [ "$1" = "--uninstall" ]; then
    echo "Uninstalling ERA daily update job..."
    launchctl unload "$PLIST_DST" 2>/dev/null
    rm -f "$PLIST_DST"
    echo "Done. Job removed."
    exit 0
fi

echo "Installing ERA daily update job..."

# Make scripts executable
chmod +x "$SCRIPT_DIR/update_daily.sh"

# Copy plist to LaunchAgents
cp "$PLIST_SRC" "$PLIST_DST"

# Load into launchd
launchctl unload "$PLIST_DST" 2>/dev/null   # unload first if already loaded
launchctl load   "$PLIST_DST"

# Verify
if launchctl list | grep -q "$LABEL"; then
    echo ""
    echo "✅  Job installed and active."
    echo "   Runs daily at 9:00 PM IST (15:30 UTC)"
    echo "   Log: $SCRIPT_DIR/update_daily.log"
    echo ""
    echo "   To run manually now:   bash $SCRIPT_DIR/update_daily.sh"
    echo "   To remove:             bash $SCRIPT_DIR/install_cron.sh --uninstall"
else
    echo ""
    echo "⚠️  Job may not have loaded. Check with:"
    echo "   launchctl list | grep era"
fi
