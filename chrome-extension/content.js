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

  // Never inject on localhost / ERA's own dashboard
  if (host === 'localhost' || host === '127.0.0.1' || host.startsWith('192.168.') || host === '') {
    return null;
  }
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
  const {
    ticker, loading, error, asOf,
    // Server v2 payload fields
    company_name,
    move_type, move_label,
    market_closed, last_trade_date,
    stock_price, stock_change_pct,
    nifty_change_pct, banknifty_change_pct, sensex_change_pct,
    pe_ttm, week52_high, week52_low,
    news_insights,
    reddit_sentiment, reddit_signal, reddit_posts,
    is_holding, portfolio_data,
    synthesis, overall_signal,
    // Macro causal context (v3)
    macro_sector_label,
    macro_net_signal,
    macro_active_events,
    macro_immediate_view,
    macro_medium_term_view,
    macro_primary_risks,
    macro_primary_tailwinds,
    macro_cascade_warnings,
  } = data;

  if (loading) {
    return `
      <div class="era-header">
        <span class="era-ticker">${ticker}</span>
        <span class="era-loading-dots">Fetching data<span>.</span><span>.</span><span>.</span></span>
        <button class="era-close">✕</button>
      </div>
      <div class="era-body"><div class="era-loading-bar"></div></div>`;
  }

  if (error) {
    return `
      <div class="era-header">
        <span class="era-ticker">${ticker}</span>
        <button class="era-close">✕</button>
      </div>
      <div class="era-body"><div class="era-section"><div class="era-muted">⚠ ${error}</div></div></div>`;
  }

  // ── Overall signal badge ──────────────────────────────────────────────────
  const sigCfg = {
    bullish: { color: '#22c55e', bg: '#22c55e18', label: '▲ BULLISH' },
    bearish: { color: '#ef4444', bg: '#ef444418', label: '▼ BEARISH' },
    watch:   { color: '#f97316', bg: '#f9731618', label: '⚡ WATCH'  },
    neutral: { color: '#6b7280', bg: '#6b728018', label: '◆ NEUTRAL' },
  };
  const sig = sigCfg[overall_signal] || sigCfg.neutral;
  const signalBadge = `<span style="font-size:10px;font-weight:700;letter-spacing:.5px;padding:2px 7px;border-radius:4px;color:${sig.color};background:${sig.bg};border:1px solid ${sig.color}40">${sig.label}</span>`;

  // ── Price header ──────────────────────────────────────────────────────────
  const chg      = stock_change_pct ?? 0;
  const chgColor = chg >= 0 ? '#22c55e' : '#ef4444';
  const chgArrow = chg >= 0 ? '▲' : '▼';
  const priceHtml = stock_price
    ? `<div class="era-price-row">
         <span class="era-price">₹${Number(stock_price).toLocaleString('en-IN')}</span>
         <span class="era-price-chg" style="color:${chgColor}">${chgArrow}${Math.abs(chg).toFixed(2)}%</span>
       </div>`
    : '';

  // ── Market context pills ──────────────────────────────────────────────────
  const idxData = [
    { name: 'Nifty 50',   chg: nifty_change_pct    },
    { name: 'Bank Nifty', chg: banknifty_change_pct },
    { name: 'Sensex',     chg: sensex_change_pct    },
  ].filter(i => i.chg != null && i.chg !== undefined);

  const pillsHtml = idxData.map(idx => {
    const c = idx.chg >= 0 ? '#22c55e' : '#ef4444';
    const a = idx.chg >= 0 ? '▲' : '▼';
    return `<span class="era-pill" style="border-color:${c}40;color:${c};background:${c}10">${idx.name} ${a}${Math.abs(idx.chg).toFixed(2)}%</span>`;
  }).join('');

  const closedBanner = market_closed
    ? `<div style="margin-bottom:7px;padding:5px 8px;background:#1f6feb18;border:1px solid #1f6feb30;border-radius:6px;display:flex;align-items:center;gap:6px">
         <span style="font-size:11px">🔒</span>
         <span style="font-size:11px;color:#8b949e">Market closed — showing ${last_trade_date ? last_trade_date + ' session' : 'previous session'} data</span>
       </div>`
    : '';

  const contextHtml = `
    <div class="era-section era-context">
      <div class="era-section-label">${move_label || '📊 MARKET CONTEXT'}</div>
      ${closedBanner}
      ${pillsHtml ? `<div class="era-pill-group">${pillsHtml}</div>` : '<div class="era-muted" style="font-size:11px">Index data unavailable</div>'}
    </div>`;

  // ── Synthesis paragraph ───────────────────────────────────────────────────
  const synthesisHtml = synthesis
    ? `<div class="era-section">
         <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px">
           <div class="era-section-label" style="margin-bottom:0">🧠 ERA ANALYSIS</div>
           ${signalBadge}
         </div>
         <div style="font-size:12px;line-height:1.6;color:#c9d1d9">${synthesis}</div>
       </div>`
    : '';

  // ── Macro causal outlook ─────────────────────────────────────────────────
  const macroSigCfg = {
    bullish: { color: '#22c55e', bg: '#22c55e12', label: '▲ TAILWIND'  },
    bearish: { color: '#ef4444', bg: '#ef444412', label: '▼ HEADWIND'  },
    watch:   { color: '#f97316', bg: '#f9731612', label: '⚡ MIXED'     },
    neutral: { color: '#6b7280', bg: '#6b728012', label: '◆ NEUTRAL'   },
  };
  let macroHtml = '';
  if (macro_active_events && macro_active_events.length) {
    const ms   = macroSigCfg[macro_net_signal] || macroSigCfg.neutral;
    const mBadge = `<span style="font-size:10px;font-weight:700;padding:2px 7px;border-radius:4px;color:${ms.color};background:${ms.bg};border:1px solid ${ms.color}40">${ms.label}</span>`;

    // Only show events that actually impact this sector (filter out neutral)
    const relevantEvents = macro_active_events.filter(ev => ev.stock_impact !== 'neutral');
    const dirColor = { positive: '#22c55e', negative: '#ef4444', neutral: '#6b7280' };
    const evPills = relevantEvents.slice(0, 4).map(ev => {
      const dc = dirColor[ev.stock_impact] || '#6b7280';
      const arr = ev.stock_impact === 'positive' ? '▲' : (ev.stock_impact === 'negative' ? '▼' : '◆');
      return `<div style="display:flex;gap:6px;align-items:flex-start;margin-bottom:6px">
        <span style="color:${dc};font-size:11px;flex-shrink:0;margin-top:2px">${arr}</span>
        <div style="min-width:0">
          <div style="font-size:11px;color:#484f58;margin-bottom:1px">
            <span style="color:${dc};font-weight:600">${ev.event_label}</span>
            <span style="color:#30363d"> · ${ev.magnitude} · ${ev.timeframe.replace('_',' ')}</span>
          </div>
          <div style="font-size:11.5px;color:#8b949e;line-height:1.45">${ev.impact_reason}</div>
        </div>
      </div>`;
    }).join('');

    // Immediate + medium-term text
    const horizonHtml = `
      <div style="margin-top:8px;display:flex;flex-direction:column;gap:5px">
        ${macro_immediate_view ? `<div style="font-size:11.5px;color:#c9d1d9;line-height:1.5"><span style="color:#484f58;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;margin-right:5px">0-2d</span>${macro_immediate_view}</div>` : ''}
        ${macro_medium_term_view ? `<div style="font-size:11.5px;color:#8b949e;line-height:1.5"><span style="color:#484f58;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;margin-right:5px">1-3mo</span>${macro_medium_term_view}</div>` : ''}
      </div>`;

    // Cascade warnings — only show if sector is known and there are cascades worth surfacing
    const relevantCascades = (macro_cascade_warnings || []).slice(0, 2);
    const cascadeHtml = (relevantCascades.length && macro_sector_label !== 'Broad Market')
      ? `<div style="margin-top:7px;padding:6px 8px;background:#30363d30;border-radius:6px">
           <div style="font-size:9.5px;color:#8b949e;font-weight:700;letter-spacing:.4px;margin-bottom:4px">WHAT COULD FOLLOW</div>
           ${relevantCascades.map(w => `<div style="font-size:11px;color:#6b7280;line-height:1.5;margin-bottom:3px">→ ${w}</div>`).join('')}
         </div>`
      : '';

    const evPillsHtml = evPills; // already joined above
    const noRelevantEvents = relevantEvents.length === 0;

    macroHtml = `
      <div class="era-section">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px">
          <div style="display:flex;align-items:center;gap:6px">
            <div class="era-section-label" style="margin-bottom:0">🌐 MACRO OUTLOOK</div>
            <span style="font-size:9.5px;color:#484f58">${macro_sector_label || ''}</span>
          </div>
          ${mBadge}
        </div>
        ${noRelevantEvents
          ? `<div class="era-muted" style="font-size:11.5px">No macro events directly impacting ${macro_sector_label || 'this sector'} right now.</div>`
          : evPillsHtml + horizonHtml + cascadeHtml
        }
      </div>`;
  }

  // ── News insights ─────────────────────────────────────────────────────────
  const impactColor = { positive: '#22c55e', negative: '#ef4444', neutral: '#6b7280', mixed: '#f97316' };
  const themeEmoji  = { earnings: '📊', regulatory: '⚖️', strategic: '♟️', competitive: '⚔️', macro: '🌍', analyst_action: '🔭', other: '📌' };

  const newsHtml = (news_insights && news_insights.length)
    ? news_insights.map(n => {
        const ic = impactColor[n.impact] || '#6b7280';
        const te = themeEmoji[n.theme] || '📌';
        return `<div style="display:flex;gap:8px;margin-bottom:8px;align-items:flex-start">
          <span style="color:${ic};font-size:11px;flex-shrink:0;margin-top:2px">●</span>
          <div style="min-width:0">
            <div style="font-size:11px;color:#484f58;margin-bottom:2px">
              ${te} <span style="text-transform:uppercase;letter-spacing:.3px">${n.theme}</span>
              · <span style="color:${ic}">${n.impact}</span>
              · <span>${n.timeframe === 'immediate' ? '⚡ now' : '📅 long-term'}</span>
            </div>
            <div style="font-size:12px;line-height:1.5;color:#c9d1d9">${n.insight}</div>
          </div>
        </div>`;
      }).join('')
    : '<div class="era-muted">No relevant news found.</div>';

  // ── Reddit ────────────────────────────────────────────────────────────────
  const sentColor = { bullish: '#22c55e', bearish: '#ef4444', neutral: '#6b7280', mixed: '#f97316' };
  const sc = sentColor[reddit_sentiment] || '#6b7280';

  const redditPostsHtml = (reddit_posts && reddit_posts.length)
    ? reddit_posts.map(pt =>
        `<div style="display:flex;gap:7px;align-items:flex-start;margin-bottom:7px">
          <span style="color:#f97316;font-size:12px;flex-shrink:0;margin-top:1px">•</span>
          <div style="min-width:0">
            <a href="${pt.url}" target="_blank" class="era-reddit-link"
               style="font-size:12px;color:#c9d1d9;text-decoration:none;line-height:1.5;display:block">
              ${pt.inference} <span style="color:#f97316;font-size:10px">↗</span>
            </a>
          </div>
        </div>`
      ).join('')
    : '';

  const redditHtml = reddit_signal
    ? `<div class="era-section">
         <div style="display:flex;align-items:center;gap:6px;margin-bottom:8px">
           <div class="era-section-label" style="margin-bottom:0">💬 REDDIT</div>
           <span style="font-size:10px;font-weight:700;padding:1px 6px;border-radius:3px;color:${sc};background:${sc}18;border:1px solid ${sc}40;text-transform:uppercase">${reddit_sentiment}</span>
         </div>
         <div style="font-size:12px;color:#8b949e;margin-bottom:8px;line-height:1.5">${reddit_signal}</div>
         ${redditPostsHtml}
       </div>`
    : '';

  // ── Valuation strip ───────────────────────────────────────────────────────
  let valuationHtml = '';
  if (pe_ttm || week52_high || week52_low) {
    const peStr  = pe_ttm    ? `PE ${pe_ttm.toFixed(1)}x` : null;
    const hiStr  = week52_high ? `52W H ₹${Number(week52_high).toLocaleString('en-IN')}` : null;
    const loStr  = week52_low  ? `52W L ₹${Number(week52_low).toLocaleString('en-IN')}`  : null;
    const parts  = [peStr, hiStr, loStr].filter(Boolean);

    // 52-week position bar
    let rangeBar = '';
    if (week52_high && week52_low && stock_price) {
      const pct = Math.max(0, Math.min(100, ((stock_price - week52_low) / (week52_high - week52_low)) * 100));
      rangeBar = `
        <div style="margin-top:6px">
          <div style="font-size:10px;color:#484f58;margin-bottom:3px">52W position</div>
          <div style="background:#30363d;border-radius:4px;height:4px;position:relative">
            <div style="position:absolute;left:${pct.toFixed(0)}%;transform:translateX(-50%);width:8px;height:8px;border-radius:50%;background:#58a6ff;top:-2px"></div>
          </div>
          <div style="display:flex;justify-content:space-between;font-size:10px;color:#484f58;margin-top:2px">
            <span>Low</span><span>High</span>
          </div>
        </div>`;
    }

    valuationHtml = `
      <div class="era-section">
        <div class="era-section-label">📐 VALUATION</div>
        <div style="display:flex;gap:12px;flex-wrap:wrap">
          ${parts.map(p => `<span style="font-size:12px;color:#8b949e">${p}</span>`).join('')}
        </div>
        ${rangeBar}
      </div>`;
  }

  // ── Portfolio ─────────────────────────────────────────────────────────────
  let portfolioHtml = '';
  if (is_holding && portfolio_data) {
    const p       = portfolio_data;
    const pnlColor = p.pnl_pct >= 0 ? '#22c55e' : '#ef4444';
    const dayColor = p.day_change_pct >= 0 ? '#22c55e' : '#ef4444';
    const pnlSign  = p.pnl_pct >= 0 ? '+' : '';
    const daySign  = p.day_change_pct >= 0 ? '+' : '';
    const prompt   = buildPrompt(p, stock_change_pct, nifty_change_pct, move_type);
    portfolioHtml = `
      <div class="era-section">
        <div class="era-section-label">📂 YOUR POSITION</div>
        <div class="era-portfolio-grid">
          <div class="era-port-item">
            <div class="era-port-key">Qty · Avg</div>
            <div class="era-port-val">${p.qty} × ₹${Number(p.avg_price).toLocaleString('en-IN')}</div>
          </div>
          <div class="era-port-item">
            <div class="era-port-key">Today</div>
            <div class="era-port-val" style="color:${dayColor}">${daySign}${p.day_change_pct.toFixed(2)}%</div>
          </div>
          <div class="era-port-item">
            <div class="era-port-key">Invested</div>
            <div class="era-port-val">₹${Number(p.invested).toLocaleString('en-IN')}</div>
          </div>
          <div class="era-port-item">
            <div class="era-port-key">Overall P&L</div>
            <div class="era-port-val" style="color:${pnlColor}">${pnlSign}${p.pnl_pct.toFixed(2)}% (₹${Math.abs(p.pnl).toLocaleString('en-IN')})</div>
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
          ${company_name ? `<span class="era-company">${company_name}</span>` : ''}
        </div>
        ${priceHtml}
      </div>
      <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;align-self:flex-start">
        <span class="era-asof">${asOf || ''}</span>
        <button class="era-refresh-btn" title="Refresh">↻</button>
        <button class="era-close">✕</button>
      </div>
    </div>

    <div class="era-body">
      ${contextHtml}
      ${synthesisHtml}
      ${macroHtml}

      <div class="era-section">
        <div class="era-section-label">📰 NEWS</div>
        ${newsHtml}
      </div>

      ${redditHtml}
      ${valuationHtml}
      ${portfolioHtml}
    </div>

    <div class="era-footer">
      <span class="era-powered">ERA Stock Lens v2</span>
      <a href="https://screener.in/company/${ticker}/" target="_blank" class="era-screener-link">Screener ↗</a>
    </div>`;
}

function buildPrompt(portfolio, stockChangePct, niftyChangePct, moveType) {
  const day     = portfolio.day_change_pct;
  const overall = portfolio.pnl_pct;

  if (day < -3 && moveType === 'broad-market') {
    return `💡 Down ${Math.abs(day).toFixed(1)}% today but Nifty is also down ${Math.abs(niftyChangePct).toFixed(1)}% — broad market weakness, not stock-specific.`;
  }
  if (day < -3 && moveType !== 'broad-market') {
    return `⚠️ Down ${Math.abs(day).toFixed(1)}% while market is flat/green — stock-specific move. Check news above.`;
  }
  if (day > 4 && overall > 15) {
    return `📈 Up ${day.toFixed(1)}% today with ${overall.toFixed(1)}% overall gain — consider whether to book partial profits.`;
  }
  if (overall < -15) {
    return `🔍 Position down ${Math.abs(overall).toFixed(1)}% overall. Review if the original investment thesis still holds.`;
  }
  if (overall > 50) {
    return `🚀 Up ${overall.toFixed(1)}% overall. Strong position — keep monitoring fundamentals.`;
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
