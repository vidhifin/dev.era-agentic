"""
Dry-run test for the morning brief WhatsApp output.
Runs the full pipeline (stock picker + Claude personalisation) but
PRINTS the WhatsApp message instead of sending it via Plivo.

Usage (from era-server/):
    python test_morning_brief.py
    python test_morning_brief.py --user-id <your-user-id>
"""
import sys, os, argparse
sys.path.insert(0, os.path.dirname(__file__))

from alerts.morning_brief import (
    load_cfg,
    _get_user_name,
    _log_brief_to_db,
    _get_recently_recommended,
    _get_investor_dna,
    _compute_sector_bias,
    _bias_by_sectors,
    _generate_personalised_content,
    build_whatsapp,
)
from alerts.stock_picker import (
    quality_at_reasonable_price,
    momentum_compounders,
    yesterday_dip_candidates,
)
from alerts.morning_brief import get_macro_pulse, get_radar_snapshot

parser = argparse.ArgumentParser()
parser.add_argument("--user-id", default="default")
args = parser.parse_args()
user_id = args.user_id

cfg = load_cfg()
mb  = cfg["morning_brief"]
name = _get_user_name(cfg, user_id)
print(f"[test] User: {name}  (id={user_id})")

print("[test] Fetching investor DNA for sector bias...")
dna = _get_investor_dna(user_id)
primary_sectors, secondary_sectors = _compute_sector_bias(dna)
print(f"[test] View sectors:  {dna.get('view_sectors', [])}")
print(f"[test] Chat sectors:  {dna.get('chat_sectors', [])}")
print(f"[test] Primary bias:  {primary_sectors[:4]}")
print(f"[test] Secondary bias:{secondary_sectors[:4]}")

print("[test] Fetching stock picks...")
recently_seen = _get_recently_recommended(user_id, days=mb.get("exclude_recent_days", 7))
print(f"[test] Excluding {len(recently_seen)} recently recommended tickers")
sector_cfg = mb.get("sector_picks", mb.get("quality_ideas", {}).get("criteria", {}))
count = sector_cfg.get("count", 6)
qarp     = quality_at_reasonable_price(sector_cfg, symbol_exclude=recently_seen or None)
qarp     = _bias_by_sectors(qarp, primary_sectors, secondary_sectors, count)[:3]
momentum = momentum_compounders(sector_cfg, symbol_exclude=recently_seen or None)
momentum = _bias_by_sectors(momentum, primary_sectors, secondary_sectors, count)[:3]
dips     = yesterday_dip_candidates(mb["yesterday_dips"], symbol_exclude=recently_seen or None)
dips     = _bias_by_sectors(dips, primary_sectors, secondary_sectors, mb["yesterday_dips"].get("count", 4))[:3]
print(f"[test] QARP={len(qarp)}  Momentum={len(momentum)}  Dips={len(dips)}")

print("[test] Fetching macro + radar...")
macro = get_macro_pulse([
    {"symbol": "^NSEI",  "label": "Nifty 50"},
    {"symbol": "^BSESN", "label": "Sensex"},
])
radar = get_radar_snapshot()

print(f"[test] DNA keys: {list(dna.keys())}")
print(f"[test] Interest pattern: {dna.get('interest_pattern')}")
print(f"[test] Recently clicked: {dna.get('recently_clicked_tickers')}")

print("[test] Generating Claude personalised content...")
narrative = _generate_personalised_content(name, dna, qarp, momentum, dips, macro, radar)
print(f"[test] Narrative keys: {list(narrative.keys()) if narrative else 'None'}")

print("\n" + "="*60)
print("WHATSAPP MESSAGE:")
print("="*60)
wa = build_whatsapp(name, macro, qarp, dips, radar, narrative)
print(wa)
print("="*60)

_log_brief_to_db(user_id, narrative, wa, qarp, momentum, dips, status="dry_run")
print("[test] Brief logged to morning_briefs table (status=dry_run)")
