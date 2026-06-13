#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ⚠️  DEPRECATED — installs the legacy macOS/launchd jobs (update_daily.sh,
#  which uses the retired bhavcopy path). The live system schedules everything
#  from the EC2 crontab instead (server_update.sh, cron_refresh_financials.sh,
#  cap_refresh.sh, load_bse_companies — see CLAUDE.md "Live data pipeline").
#  Kept for history; do not run.
# ─────────────────────────────────────────────────────────────────
#  Install ERA scheduled launchd jobs on macOS.  (legacy)
#  Run once:  bash install_cron.sh
#  To remove: bash install_cron.sh --uninstall
#
#  Jobs installed:
#    com.era.daily-update      — NSE price pull, Mon–Fri at 5:00 PM IST
#    com.era.trendlyne-scraper — Broker report refresh, every Monday 7:00 AM IST
# ─────────────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GUI_DOMAIN="gui/$(id -u)"

# ── Job definitions ───────────────────────────────────────────────
declare -a LABELS=("com.era.daily-update" "com.era.trendlyne-scraper")
declare -a PLIST_SRCS=(
    "$SCRIPT_DIR/com.era.daily-update.plist"
    "$SCRIPT_DIR/com.era.trendlyne-scraper.plist"
)
declare -a SCRIPTS=(
    "$SCRIPT_DIR/update_daily.sh"
    "$SCRIPT_DIR/scrape_trendlyne.sh"
)
declare -a DESCRIPTIONS=(
    "NSE price pull — daily at 5:00 PM IST"
    "Trendlyne broker reports — every Monday 7:00 AM IST"
)

# ── Uninstall ─────────────────────────────────────────────────────
if [ "$1" = "--uninstall" ]; then
    echo "Uninstalling all ERA launchd jobs..."
    for LABEL in "${LABELS[@]}"; do
        PLIST_DST="$HOME/Library/LaunchAgents/$LABEL.plist"
        launchctl bootout "$GUI_DOMAIN/$LABEL" 2>/dev/null || \
        launchctl unload  "$PLIST_DST"         2>/dev/null
        rm -f "$PLIST_DST"
        echo "  Removed: $LABEL"
    done
    echo "Done. All jobs removed."
    exit 0
fi

# ── Install ───────────────────────────────────────────────────────
echo "Installing ERA launchd jobs..."
mkdir -p "$HOME/Library/LaunchAgents"

ALL_OK=true
for i in "${!LABELS[@]}"; do
    LABEL="${LABELS[$i]}"
    PLIST_SRC="${PLIST_SRCS[$i]}"
    SCRIPT="${SCRIPTS[$i]}"
    DESC="${DESCRIPTIONS[$i]}"
    PLIST_DST="$HOME/Library/LaunchAgents/$LABEL.plist"

    chmod +x "$SCRIPT"
    cp "$PLIST_SRC" "$PLIST_DST"
    chmod 644 "$PLIST_DST"

    # Unload first (ignore errors)
    launchctl bootout "$GUI_DOMAIN/$LABEL" 2>/dev/null || \
    launchctl unload  "$PLIST_DST"         2>/dev/null

    # Load
    if launchctl bootstrap "$GUI_DOMAIN" "$PLIST_DST" 2>/dev/null || \
       launchctl load "$PLIST_DST" 2>/dev/null; then
        echo "  ✅  $LABEL  ($DESC)"
    else
        echo "  ⚠️  $LABEL — registered but launchctl didn't confirm yet"
        ALL_OK=false
    fi
done

echo ""
if [ "$ALL_OK" = true ]; then
    echo "All jobs installed and active."
else
    echo "Jobs registered — launchctl list sometimes needs a moment to reflect changes."
fi

echo ""
echo "  To run broker scrape now:    bash $SCRIPT_DIR/scrape_trendlyne.sh"
echo "  Log:                         $SCRIPT_DIR/trendlyne_scraper.log"
echo ""
echo "  To run price update now:     bash $SCRIPT_DIR/update_daily.sh"
echo "  Log:                         $SCRIPT_DIR/update_daily.log"
echo ""
echo "  To remove all jobs:          bash $SCRIPT_DIR/install_cron.sh --uninstall"
