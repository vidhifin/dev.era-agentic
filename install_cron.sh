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
GUI_DOMAIN="gui/$(id -u)"

if [ "$1" = "--uninstall" ]; then
    echo "Uninstalling ERA daily update job..."
    launchctl bootout "$GUI_DOMAIN/$LABEL" 2>/dev/null || \
    launchctl unload  "$PLIST_DST"         2>/dev/null
    rm -f "$PLIST_DST"
    echo "Done. Job removed."
    exit 0
fi

echo "Installing ERA daily update job..."

# Make scripts executable
chmod +x "$SCRIPT_DIR/update_daily.sh"

# Copy plist to LaunchAgents
mkdir -p "$HOME/Library/LaunchAgents"
cp "$PLIST_SRC" "$PLIST_DST"
chmod 644 "$PLIST_DST"

# Unload first if already registered (ignore errors)
launchctl bootout "$GUI_DOMAIN/$LABEL" 2>/dev/null || \
launchctl unload  "$PLIST_DST"         2>/dev/null

# Load — use bootstrap (macOS Ventura+) with fallback to load (older macOS)
if launchctl bootstrap "$GUI_DOMAIN" "$PLIST_DST" 2>/dev/null; then
    LOADED=true
elif launchctl load "$PLIST_DST" 2>/dev/null; then
    LOADED=true
else
    LOADED=false
fi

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
    echo "⚠️  launchctl didn't confirm registration."
    echo "   Try running manually to verify it works:"
    echo "   bash $SCRIPT_DIR/update_daily.sh"
    echo ""
    echo "   If that works, the job is fine — launchctl list sometimes"
    echo "   needs a moment to reflect newly loaded agents."
fi
