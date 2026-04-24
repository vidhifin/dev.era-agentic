# ERA Stock Lens — Chrome Extension

Shows a floating card whenever you view a stock on Google Finance, Moneycontrol, NSE, Screener, Tickertape, or Groww. The card shows:

1. **Market context** — Is Nifty, Nasdaq, Hang Seng up or down? Is today's move broad-market or stock-specific?
2. **Top 3 news** — Ranked by price impact, tagged positive/negative, sourced from ET, Moneycontrol, LiveMint RSS feeds
3. **Your position** — If ERA server is running, shows your Zerodha holding: avg price, overall P&L, today's change, and a contextual prompt (e.g. "broad selloff, not stock-specific")

---

## Install (takes ~2 minutes)

### Step 1 — Load the extension in Chrome

1. Open Chrome → go to `chrome://extensions`
2. Enable **Developer mode** (top-right toggle)
3. Click **Load unpacked**
4. Select this folder: `ERA/chrome-extension/`
5. The ERA Stock Lens icon appears in your toolbar

### Step 2 — Add your Claude API key

1. Click the ERA Stock Lens icon in your toolbar
2. Paste your Anthropic API key (`sk-ant-…`) in the Claude API Key field
3. Click **Save Key**

Without the key, the card still works — it shows plain market context and unranked news. The key enables AI ranking and sentiment tagging.

### Step 3 — Make sure ERA server is running (for portfolio context)

```bash
cd ERA/
python3 stock_server.py
```

The popup will show a green dot "Connected · Zerodha" if everything is working. If you haven't connected Zerodha yet, go to `http://localhost:5050/zerodha/login`.

---

## Supported sites

| Site | Ticker detection method |
|---|---|
| Google Finance | URL: `/finance/quote/ICICIBANK:NSE` |
| Moneycontrol | URL path + page element |
| NSE India | URL: `?symbol=ICICIBANK` |
| Screener.in | URL: `/company/ICICIBANK/` |
| Tickertape | URL: `/stocks/icici-bank-ICICIBANK/` |
| Groww | URL: `/stocks/icici-bank-ICICIBANK` |
| Kite Zerodha | Page title |

---

## Data sources

| Data | Source | Cost |
|---|---|---|
| Index performance (Nifty, Nasdaq, etc.) | Yahoo Finance public API | Free |
| Stock news | ET / Moneycontrol / LiveMint RSS | Free |
| NSE corporate announcements | NSE public API | Free |
| News ranking + sentiment | Claude Haiku API | ~₹0.002 per lookup |
| Portfolio holdings | ERA `localhost:5050` | Free (your own server) |

---

## Files changed for git

### NEW files (all in `ERA/chrome-extension/`):
```
ERA/chrome-extension/
├── manifest.json
├── background.js
├── content.js
├── popup.html
├── popup.js
├── styles.css
├── icons/icon16.png
├── icons/icon48.png
├── icons/icon128.png
└── README.md
```

### MODIFIED files:
```
(none — ERA/stock_server.py already had flask-cors applied globally)
```

---

## How it works

```
You open Google Finance → ICICIBANK
    ↓
content.js detects "ICICIBANK" from URL
    ↓
Asks background.js for data (parallel fetch):
    • Yahoo Finance  → Nifty -1.1%, Nasdaq -1.8%, Hang Seng -0.9%
    • ET/MC/Mint RSS → filters news mentioning "icici" in last 24h
    • localhost:5050 → your holdings: 200 shares @ ₹1100, today -2.1%
    ↓
Claude Haiku ranks top 3 news by price impact, adds sentiment
    ↓
Floating card appears in bottom-right corner
```

---

## Customisation

**Add a new site:** Add a match pattern to `manifest.json` → `content_scripts.matches`, then add detection logic in `content.js` → `detectTicker()`.

**Change cache duration:** Edit `CACHE_TTL_MS` in `background.js` (default: 15 minutes).

**Add more news sources:** Add RSS feed objects to the `RSS_FEEDS` array in `background.js`.
