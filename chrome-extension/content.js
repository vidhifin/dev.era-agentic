/**
 * ERA Stock Lens — Content Script
 * Detects the stock being viewed on any financial page and shows the floating card.
 */

const ERA_ID = 'era-stock-lens-card';

// Known NSE tickers for generic page detection
const NSE_TICKERS = new Set([
  'TCS','INFY','HCLTECH','WIPRO','TECHM','LTIM','MPHASIS','PERSISTENT','COFORGE',
  'HDFCBANK','ICICIBANK','SBIN','AXISBANK','KOTAKBANK','INDUSINDBK','BANDHANBNK','FEDERALBNK','IDFCFIRSTB',
  'BAJFINANCE','BAJAJFINSV','HDFCLIFE','SBILIFE','ICICIGI','MUTHOOTFIN',
  'RELIANCE','ONGC','COALINDIA','NTPC','POWERGRID','ADANIPORTS','ADANIENT','ADANIGREEN','ADANIPOWER',
  'MARUTI','TATAMOTORS','M&M','HEROMOTOCO','BAJAJ-AUTO','EICHERMOT','TVSMOTORS','ASHOKLEY',
  'SUNPHARMA','DRREDDY','CIPLA','DIVISLAB','APOLLOHOSP','MAXHEALTH','FORTIS','BIOCON','AUROPHARMA',
  'HINDUNILVR','ITC','NESTLEIND','BRITANNIA','MARICO','COLPAL','DABUR','GODREJCP',
  'TITAN','TATACONSUM','JUBLFOOD','NYKAA','DMART','ZOMATO','PAYTM',
  'ASIANPAINT','PIDILITIND','BERGERPAINTS','AKZOINDIA',
  'LT','SIEMENS','ABB','BHEL','CUMMINSIND','HAVELLS','VOLTAS',
  'JSWSTEEL','TATASTEEL','HINDALCO','VEDL','SAIL','NMDC','NATIONALUM',
  'IRCTC','INDIGO','SPICEJET','BHARTIARTL','VODAIDEA','IDEA','DLF','GODREJPROP','OBEROIRLTY',
  'NIFTY50','SENSEX','BANKNIFTY',
]);

// ── Ticker detection ──────────────────────────────────────────────────────────
function detectTicker() {
  const url  = window.location.href;
  const host = window.location.hostname.replace('www.', '');
  let ticker = null;

  // Google Finance: /finance/quote/ICICIBANK:NSE  OR  /finance/beta/quote/ICICIBANK:NSE
  if (host.includes('google.com')) {
    const m = url.match(/\/finance\/(?:beta\/)?quote\/([^:?/]+)(?::NSE|:BSE)?/i);
    if (m) ticker = m[1].toUpperCase();
  }

  // Yahoo Finance: /quote/ICICIBANK.NS/ or /quote/ICICIBANK.BO/
  if (host.includes('yahoo.com')) {
    const m = url.match(/\/quote\/([^/.?]+)(?:\.NS|\.BO)?(?:\/|$|\?)/i);
    if (m) ticker = m[1].toUpperCase();
  }

  // Moneycontrol: /india/stockpricequote/banks-private-sector/icicibank/ICI02
  // IMPORTANT: only trigger on stock quote pages, NOT homepage or news pages
  if (host.includes('moneycontrol.com')) {
    if (!url.includes('/stockpricequote/')) return null; // homepage / news pages — don't show card

    // 1. Try page DOM — MC renders NSE code in known elements
    const nseEl = document.querySelector('#nse_id, #nse_nm, .nse_code, [id*="nse_sym"], [class*="nse_sym"]');
    if (nseEl) ticker = nseEl.textContent.trim().replace(/[^A-Z0-9&-]/gi, '').toUpperCase();

    // 2. Try body text: "NSE : ICICIBANK" pattern
    if (!ticker) {
      const nseMatch = (document.body?.innerText || '').match(/\bNSE\s*:\s*([A-Z0-9&-]{3,15})\b/);
      if (nseMatch) ticker = nseMatch[1].toUpperCase();
    }

    // 3. URL slug: /stockpricequote/{sector}/{company-slug}/{MC-internal-code}
    //    Capture {company-slug} (2nd-to-last), NOT the MC internal code (last segment)
    if (!ticker) {
      const parts = url.split('/').filter(p => p && !p.includes('?') && !p.includes('#'));
      const sqIdx = parts.findIndex(p => p === 'stockpricequote');
      if (sqIdx !== -1 && parts.length >= sqIdx + 4) {
        const slug = parts[sqIdx + 2]; // e.g. 'icicibank', 'south-indian-bank'
        ticker = slug.replace(/-/g, '').toUpperCase(); // 'ICICIBANK', 'SOUTHINDIANBANK'
      }
    }
  }

  // NSE India: /get-quotes/equity?symbol=ICICIBANK
  if (host.includes('nseindia.com')) {
    const m = url.match(/symbol=([A-Z0-9%&-]+)/i);
    if (m) ticker = decodeURIComponent(m[1]).toUpperCase();
  }

  // Screener.in: /company/ICICIBANK/ or /company/ICICIBANK/consolidated/
  if (host.includes('screener.in')) {
    const m = url.match(/\/company\/([A-Z0-9-]+)\//i);
    if (m) ticker = m[1].toUpperCase();
  }

  // Tickertape: /stocks/icici-bank-ICICIBANK/
  if (host.includes('tickertape.in')) {
    const m = url.match(/stocks\/[^/]+-([A-Z0-9]+)\/?/i);
    if (m) ticker = m[1].toUpperCase();
  }

  // Groww: /stocks/icici-bank-ICICIBANK
  if (host.includes('groww.in')) {
    const m = url.match(/stocks\/[^/]+-([A-Z0-9]+)/i);
    if (m) ticker = m[1].toUpperCase();
  }

  // Kite Zerodha: ticker in page title
  if (host.includes('zerodha.com')) {
    const m = document.title.match(/^([A-Z0-9&-]+)\s/);
    if (m) ticker = m[1].toUpperCase();
  }

  // Finology / Ticker
  if (host.includes('finology.in') || host.includes('ticker.finology')) {
    const m = url.match(/ticker\/([A-Z0-9-]+)/i);
    if (m) ticker = m[1].toUpperCase();
  }

  // TradingView: /symbols/NSE-ICICIBANK/
  if (host.includes('tradingview.com')) {
    const m = url.match(/symbols\/NSE-([A-Z0-9]+)/i);
    if (m) ticker = m[1].toUpperCase();
  }

  // Generic fallbacks: ONLY for unrecognised sites.
  // On known financial sites (MC, NSE, GF, etc.) we already tried — if we got no ticker
  // by now it means we're NOT on a stock page. Don't let the generic scanner fire and
  // pick up stray tickers from navbars, ads, or trending panels.
  const KNOWN_SITES = ['google.com','yahoo.com','moneycontrol.com','nseindia.com',
                       'screener.in','tickertape.in','groww.in','zerodha.com',
                       'finology.in','tradingview.com'];
  const isKnownSite = KNOWN_SITES.some(d => host.includes(d));

  if (!ticker && !isKnownSite) {
    // Generic fallback: scan page title for known NSE tickers
    const title = document.title.toUpperCase();
    for (const t of NSE_TICKERS) {
      if (title.includes(t)) { ticker = t; break; }
    }
  }

  if (!ticker && !isKnownSite) {
    // Generic fallback: scan URL for known NSE tickers
    const urlUp = url.toUpperCase();
    for (const t of NSE_TICKERS) {
      const re = new RegExp(`[/=_-]${t}(?:[/=_:?&.]|$)`);
      if (re.test(urlUp)) { ticker = t; break; }
    }
  }

  return ticker;
}

// ── Card HTML builder ─────────────────────────────────────────────────────────
function buildCard(data) {
  const { ticker, companyName, stockQuote, marketContext, newsSummary, redditPoints, portfolio, asOf, loading, error } = data;

  if (loading) {
    return `
      <div class="era-header">
        <span class="era-ticker">${ticker}</span>
        <span class="era-loading-dots">Fetching data<span>.</span><span>.</span><span>.</span></span>
        <button class="era-close">✕</button>
      </div>
      <div class="era-loading-bar"></div>`;
  }

  if (error) {
    return `
      <div class="era-header">
        <span class="era-ticker">${ticker}</span>
        <button class="era-close">✕</button>
      </div>
      <div class="era-section"><div class="era-muted">⚠ ${error}</div></div>`;
  }

  // Stock price header data
  const sqChgColor = (stockQuote?.chg ?? 0) >= 0 ? '#22c55e' : '#ef4444';
  const sqArrow    = (stockQuote?.chg ?? 0) >= 0 ? '▲' : '▼';
  const sqChgSign  = (stockQuote?.chg ?? 0) >= 0 ? '+' : '';
  const priceHtml  = stockQuote?.price
    ? `<div class="era-price-row">
         <span class="era-price">₹${stockQuote.price.toLocaleString('en-IN')}</span>
         <span class="era-price-chg" style="color:${sqChgColor}">${sqArrow}${Math.abs(stockQuote.chg).toFixed(2)}% (${sqChgSign}₹${Math.abs(stockQuote.chgAbs || 0).toFixed(2)})</span>
       </div>`
    : '';

  // Market context section
  const indices    = (marketContext?.indices || []);
  const broadMove  = marketContext?.broadMove;
  // Label is the key insight — pills already show the numbers, no need to repeat them in text
  const broadLabel = broadMove === true  ? '🌐 BROAD MARKET MOVE'
                   : broadMove === false ? '🎯 STOCK-SPECIFIC MOVE'
                   : '📊 MARKET CONTEXT';

  // Split indices: same-day vs prev-close
  const sameDayIdx = indices.filter(i => i.note === 'today'      && i.chg !== 0);
  const prevDayIdx = indices.filter(i => i.note === 'prev close' && i.chg !== 0);

  const pillsHtml = (arr, label) => {
    if (!arr.length) return '';
    const pills = arr.map(idx => {
      const c = idx.chg >= 0 ? '#22c55e' : '#ef4444';
      const a = idx.chg >= 0 ? '▲' : '▼';
      return `<span class="era-pill" style="border-color:${c}40;color:${c};background:${c}10">${idx.name} ${a}${Math.abs(idx.chg).toFixed(2)}%</span>`;
    }).join('');
    return `<div class="era-pill-group"><span class="era-pill-label">${label}</span>${pills}</div>`;
  };

  const indexHtml = pillsHtml(sameDayIdx, 'Today') + pillsHtml(prevDayIdx, 'Prev close');

  // News: 1-2 crisp bullet points explaining impact (from Claude or plain fallback)
  const summaryPoints = (newsSummary && newsSummary.length) ? newsSummary : ['No relevant news found in the last 48h.'];
  const newsBulletsHtml = summaryPoints.map(point =>
    `<div style="display:flex;gap:7px;margin-bottom:6px;align-items:flex-start">
       <span style="color:#58a6ff;font-size:13px;line-height:1.4;flex-shrink:0">•</span>
       <span style="font-size:12px;line-height:1.5;color:#c9d1d9">${point}</span>
     </div>`
  ).join('');

  // Reddit: per-post inference as clickable link (inference text IS the link)
  const redditHtml = (redditPoints || []).map(pt => {
    const linkAttr = pt.link ? `href="${pt.link}" target="_blank"` : '';
    const meta = [pt.source, pt.age].filter(Boolean).join(' · ');
    return `<div style="display:flex;gap:7px;align-items:flex-start;margin-bottom:7px">
      <span style="color:#f97316;font-size:12px;line-height:1.5;flex-shrink:0;margin-top:1px">•</span>
      <div style="min-width:0">
        <a ${linkAttr} class="era-reddit-link" style="font-size:12px;color:#c9d1d9;text-decoration:none;line-height:1.5;display:block">
          ${pt.inference}${pt.link ? ' <span style="color:#f97316;font-size:10px">↗</span>' : ''}
        </a>
        ${meta ? `<span style="font-size:10px;color:#484f58">${meta}</span>` : ''}
      </div>
    </div>`;
  }).join('');

  // Portfolio section
  let portfolioHtml = '';
  if (portfolio) {
    const pnlColor = portfolio.pnl_pct >= 0 ? '#22c55e' : '#ef4444';
    const dayColor = portfolio.day_change_pct >= 0 ? '#22c55e' : '#ef4444';
    const pnlSign  = portfolio.pnl_pct >= 0 ? '+' : '';
    const daySign  = portfolio.day_change_pct >= 0 ? '+' : '';
    const prompt   = buildPrompt(portfolio, marketContext);
    portfolioHtml = `
      <div class="era-section">
        <div class="era-section-label">📂 YOUR POSITION</div>
        <div class="era-portfolio-grid">
          <div class="era-port-item">
            <div class="era-port-key">Qty · Avg</div>
            <div class="era-port-val">${portfolio.quantity} × ₹${portfolio.avg_price.toLocaleString('en-IN')}</div>
          </div>
          <div class="era-port-item">
            <div class="era-port-key">Today</div>
            <div class="era-port-val" style="color:${dayColor}">${daySign}${portfolio.day_change_pct.toFixed(2)}%</div>
          </div>
          <div class="era-port-item">
            <div class="era-port-key">Invested</div>
            <div class="era-port-val">₹${portfolio.invested_value.toLocaleString('en-IN')}</div>
          </div>
          <div class="era-port-item">
            <div class="era-port-key">Overall P&L</div>
            <div class="era-port-val" style="color:${pnlColor}">${pnlSign}${portfolio.pnl_pct.toFixed(2)}% (₹${Math.abs(portfolio.pnl).toLocaleString('en-IN')})</div>
          </div>
        </div>
        ${prompt ? `<div class="era-prompt">${prompt}</div>` : ''}
      </div>`;
  }

  return `
    <div class="era-header">
      <div style="min-width:0">
        <div style="display:flex;align-items:center;gap:8px">
          <span class="era-ticker">${ticker}</span>
          ${companyName ? `<span class="era-company">${companyName}</span>` : ''}
        </div>
        ${priceHtml}
      </div>
      <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;align-self:flex-start">
        <span class="era-asof">${asOf || ''}</span>
        <button class="era-refresh-btn" title="Refresh">↻</button>
        <button class="era-close">✕</button>
      </div>
    </div>

    ${indexHtml ? `
    <div class="era-section era-context">
      <div class="era-section-label">${broadLabel}</div>
      ${indexHtml}
    </div>` : ''}

    <div class="era-section">
      <div class="era-section-label">📰 NEWS</div>
      ${newsBulletsHtml}
    </div>

    ${redditHtml ? `
    <div class="era-section">
      <div class="era-section-label">💬 REDDIT</div>
      ${redditHtml}
    </div>` : ''}

    ${portfolioHtml}

    <div class="era-footer">
      <span class="era-powered">ERA Stock Lens</span>
      <a href="https://screener.in/company/${ticker}/" target="_blank" class="era-screener-link">Screener ↗</a>
    </div>`;
}

function buildPrompt(portfolio, marketContext) {
  const day     = portfolio.day_change_pct;
  const overall = portfolio.pnl_pct;
  const broad   = marketContext?.broadMove;
  const nifty   = marketContext?.indices?.find(i => i.name === 'Nifty 50');
  const niftyChg = nifty?.chg || 0;

  if (day < -3 && broad) {
    return `💡 Down ${Math.abs(day).toFixed(1)}% today but Nifty is also down ${Math.abs(niftyChg).toFixed(1)}% — looks like broad market weakness, not ${portfolio.symbol}-specific.`;
  }
  if (day < -3 && !broad) {
    return `⚠️ Down ${Math.abs(day).toFixed(1)}% while market is flat/green — this is a stock-specific move. Check news above.`;
  }
  if (day > 4 && overall > 15) {
    return `📈 Up ${day.toFixed(1)}% today. Your overall gain is ${overall.toFixed(1)}% — consider whether to book partial profits.`;
  }
  if (overall < -15) {
    return `🔍 Position is down ${Math.abs(overall).toFixed(1)}% overall. Review if the original investment thesis still holds.`;
  }
  if (overall > 50) {
    return `🚀 Up ${overall.toFixed(1)}% overall. Strong position — keep monitoring for any change in fundamentals.`;
  }
  return '';
}

// ── Event listener attachment (CSP-safe — no inline handlers) ─────────────────
function attachCardListeners(card, ticker) {
  // Close buttons (present in loading, error, and full states)
  card.querySelectorAll('.era-close').forEach(btn => {
    btn.addEventListener('click', () => document.getElementById(ERA_ID)?.remove());
  });
  // Refresh button
  const refreshBtn = card.querySelector('.era-refresh-btn');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => eraRefresh(ticker));
  }
  // Reddit link hover
  card.querySelectorAll('.era-reddit-link').forEach(link => {
    link.addEventListener('mouseover', () => { link.style.color = '#f97316'; });
    link.addEventListener('mouseout',  () => { link.style.color = '#c9d1d9'; });
  });
}

// ── Card lifecycle ────────────────────────────────────────────────────────────
function showCard(ticker) {
  document.getElementById(ERA_ID)?.remove();

  const card = document.createElement('div');
  card.id = ERA_ID;
  card.innerHTML = buildCard({ ticker, loading: true });
  document.body.appendChild(card);
  attachCardListeners(card, ticker);
  makeDraggable(card);

  chrome.runtime.sendMessage({ type: 'FETCH_STOCK_DATA', ticker }, (response) => {
    if (chrome.runtime.lastError) {
      card.innerHTML = buildCard({ ticker, error: 'Could not connect to extension background.' });
      attachCardListeners(card, ticker);
      return;
    }
    if (response?.error) {
      card.innerHTML = buildCard({ ticker, error: response.error });
      attachCardListeners(card, ticker);
      return;
    }
    if (response?.data) {
      card.innerHTML = buildCard({ ticker, ...response.data });
      attachCardListeners(card, ticker);
      makeDraggable(card);
    }
  });
}

function eraRefresh(ticker) {
  chrome.runtime.sendMessage({ type: 'CLEAR_CACHE', ticker }, () => showCard(ticker));
}

// ── Drag ─────────────────────────────────────────────────────────────────────
function makeDraggable(el) {
  let ox, oy, startL, startT, dragging = false;
  const header = el.querySelector('.era-header');
  if (!header) return;
  header.style.cursor = 'grab';

  header.addEventListener('mousedown', e => {
    if (['era-close','era-refresh-btn'].some(c => e.target.classList.contains(c))) return;
    dragging = true;
    ox = e.clientX; oy = e.clientY;
    const r = el.getBoundingClientRect();
    startL = r.left; startT = r.top;
    header.style.cursor = 'grabbing';
    e.preventDefault();
  });
  document.addEventListener('mousemove', e => {
    if (!dragging) return;
    el.style.left = (startL + e.clientX - ox) + 'px';
    el.style.top  = (startT + e.clientY - oy) + 'px';
    el.style.right = 'auto'; el.style.bottom = 'auto';
  });
  document.addEventListener('mouseup', () => { dragging = false; header.style.cursor = 'grab'; });
}

// ── Init ──────────────────────────────────────────────────────────────────────
function init() {
  const ticker = detectTicker();
  if (!ticker) return;
  if (ticker === 'NIFTY50' || ticker === 'SENSEX' || ticker === 'BANKNIFTY') return; // skip indices

  chrome.storage.sync.get(['enabled', 'disabledSites'], (prefs) => {
    if (prefs.enabled === false) return;
    const host = window.location.hostname;
    if ((prefs.disabledSites || []).includes(host)) return;

    // Don't re-show if card already open for same ticker
    const existing = document.getElementById(ERA_ID);
    if (existing && existing.dataset.ticker === ticker) return;
    if (existing) existing.remove();

    showCard(ticker);
    document.getElementById(ERA_ID).dataset.ticker = ticker;
  });
}

setTimeout(init, 1400);

// Re-trigger on SPA navigation
let _lastUrl = location.href;
new MutationObserver(() => {
  if (location.href !== _lastUrl) {
    _lastUrl = location.href;
    setTimeout(init, 1600);
  }
}).observe(document.body, { subtree: true, childList: true });
