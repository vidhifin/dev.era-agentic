/**
 * ERA Stock Lens — Background Service Worker v1.3
 *
 * Fixes:
 * - YF crumb: Yahoo Finance v7 now requires a crumb token. We get it first.
 * - Keywords: Use company name from YF quote (e.g. "South Indian Bank Limited")
 *   so searches are always specific. No more generic short forms like 'sib'/'south bank'.
 * - Reddit: Quoted phrase search ("south indian bank") for exact match.
 * - Market data fetched first; company name used to build precise news keywords.
 * - RSS: Stricter post-filter — headline must contain primary keyword verbatim.
 */

const CACHE_TTL_MS = 15 * 60 * 1000;
const ERA_PORT     = 5050;
const cache        = {};

// Yahoo Finance crumb cache (valid ~1 hr)
let _yfCrumb   = null;
let _yfCrumbTs = 0;

// ── RSS feeds ─────────────────────────────────────────────────────────────────
const RSS_FEEDS = [
  { name: 'Economic Times',    url: 'https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms' },
  { name: 'Moneycontrol',      url: 'https://www.moneycontrol.com/rss/latestnews.xml'                          },
  { name: 'Mint Markets',      url: 'https://www.livemint.com/rss/markets'                                     },
  { name: 'Business Standard', url: 'https://www.business-standard.com/rss/markets-106.rss'                   },
  { name: 'NDTV Profit',       url: 'https://feeds.feedburner.com/ndtvprofit-latest'                           },
];

const REDDIT_SUBS = ['IndianStreetBets', 'IndiaInvestments', 'IndianStockMarket'];

// ── Message listener ──────────────────────────────────────────────────────────
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === 'FETCH_STOCK_DATA') {
    handleFetch(msg.ticker).then(sendResponse).catch(err => sendResponse({ error: err.message }));
    return true;
  }
  if (msg.type === 'CLEAR_CACHE') {
    delete cache[msg.ticker];
    sendResponse({ ok: true });
    return true;
  }
});

// ── Main orchestrator ─────────────────────────────────────────────────────────
async function handleFetch(ticker) {
  const hit = cache[ticker];
  if (hit && Date.now() - hit.ts < CACHE_TTL_MS) return { data: hit.data };

  const { claudeKey } = await chrome.storage.sync.get(['claudeKey']);

  // Step 1: Fetch market data first — we need the company name for precise keyword matching
  const marketData  = await fetchMarketData(ticker);
  const { stockQuote, indices } = marketData;

  // Company name from Yahoo Finance (e.g. "South Indian Bank Limited" → "South Indian Bank")
  const rawName     = stockQuote?.shortName || stockQuote?.longName || null;
  const companyName = rawName ? rawName.replace(/\s+(limited|ltd|inc|co\.)$/i, '').trim() : null;

  // Build precise keywords using company name
  const keywords = buildKeywords(ticker, companyName);
  console.log(`[ERA] ${ticker} keywords:`, keywords);

  // Step 2: Fetch news + portfolio in parallel using precise keywords
  const [rssItems, redditItems, portfolioHoldings] = await Promise.all([
    fetchRSSNews(ticker, companyName, keywords),
    fetchRedditNews(keywords),
    fetchPortfolio(),
  ]);

  const nifty     = indices.find(i => i.name === 'Nifty 50');
  const broadMove = nifty ? Math.abs(nifty.chg) > 0.8 : false;

  let marketContext = {
    indices,
    broadMove,
    summary: buildFallbackContext(stockQuote, indices, broadMove),
  };

  // Build summaries — Claude preferred; plain fallback if no key or Claude fails
  let newsSummary  = [];  // 1-2 strings, each one impact bullet
  let redditPoints = [];  // {inference, link, source, age} — per relevant Reddit post

  if (claudeKey && (rssItems.length > 0 || redditItems.length > 0 || indices.length > 0)) {
    const aiResult = await callClaude(
      claudeKey, ticker, companyName, stockQuote, indices,
      rssItems.slice(0, 8), redditItems.slice(0, 5), broadMove
    );
    if (aiResult) {
      if (aiResult.newsSummary?.length) newsSummary = aiResult.newsSummary;
      if (aiResult.redditPoints?.length) {
        // Map ref numbers back to original Reddit posts to get URLs
        redditPoints = aiResult.redditPoints.map(pt => {
          const idx  = Math.max(0, (pt.ref || 1) - 1);
          const orig = redditItems[Math.min(idx, redditItems.length - 1)];
          return { inference: pt.inference, link: orig?.link, source: orig?.source, age: orig?.age };
        }).filter(pt => pt.inference);
      }
    }
  }

  // Fallback when Claude key missing or Claude failed
  if (!newsSummary.length) {
    if (rssItems.length > 0) {
      // Key present but Claude failed → tell user to retry
      // Key absent → show raw headlines as-is
      newsSummary = claudeKey
        ? ['Analysis unavailable — click ↻ to retry. Raw headlines below.']
            .concat(rssItems.slice(0, 2).map(n => {
              const h = n.headline.length > 65 ? n.headline.slice(0, 62) + '…' : n.headline;
              return `${h} [${n.source}]`;
            }))
        : rssItems.slice(0, 2).map(n => {
            const h = n.headline.length > 65 ? n.headline.slice(0, 62) + '…' : n.headline;
            return `${h} [${n.source}]`;
          });
    } else {
      newsSummary = ['No relevant news found in the last 48h.'];
    }
  }
  if (!redditPoints.length && redditItems.length > 0) {
    redditPoints = redditItems.slice(0, 3).map(p => ({
      inference: p.headline.length > 70 ? p.headline.slice(0, 67) + '…' : p.headline,
      link: p.link, source: p.source, age: p.age,
    }));
  }

  const portfolio = portfolioHoldings?.find(h =>
    h.symbol === ticker || h.symbol === ticker.replace(/[-&]/g, '')
  ) || null;

  const now  = new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
  const data = {
    ticker, companyName, stockQuote, marketContext,
    newsSummary, redditPoints, portfolio, asOf: now,
  };

  cache[ticker] = { data, ts: Date.now() };
  return { data };
}

// ── Yahoo Finance crumb (required since ~2024) ────────────────────────────────
async function getYFCrumb() {
  if (_yfCrumb && Date.now() - _yfCrumbTs < 3600000) return _yfCrumb;

  try {
    // Visit Yahoo Finance to establish session cookies in the extension's cookie jar
    await fetch('https://finance.yahoo.com/', {
      credentials: 'include',
      mode: 'no-cors', // we only need the cookies, not the response
    });
  } catch (_) { /* ignore */ }

  try {
    const r = await fetch('https://query2.finance.yahoo.com/v1/test/getcrumb', {
      credentials: 'include',
      signal: AbortSignal.timeout(5000),
    });
    if (r.ok) {
      _yfCrumb   = (await r.text()).trim();
      _yfCrumbTs = Date.now();
      console.log('[ERA] YF crumb obtained:', _yfCrumb.slice(0, 6) + '…');
      return _yfCrumb;
    }
  } catch (e) {
    console.warn('[ERA] Could not get YF crumb:', e.message);
  }
  return null;
}

// ── Market data: stock + all indices in one batch call ────────────────────────
const INDEX_MAP = [
  { sym: '^NSEI',  label: 'Nifty 50',  note: 'today'      },
  { sym: '^BSESN', label: 'Sensex',    note: 'today'      },
  { sym: '^HSI',   label: 'Hang Seng', note: 'today'      },
  { sym: '^N225',  label: 'Nikkei',    note: 'today'      },
  { sym: '^IXIC',  label: 'Nasdaq',    note: 'prev close' },
  { sym: '^GSPC',  label: 'S&P 500',   note: 'prev close' },
];

async function fetchMarketData(ticker) {
  // ── Approach 1: v7 batch with crumb ──────────────────────────────────────
  const result = await tryV7Batch(ticker);
  if (result && result.indices.length >= 2) return result;

  console.log('[ERA] v7 batch returned no indices — falling back to v8 chart API');

  // ── Approach 2: v8 chart API (individual calls, no crumb needed) ──────────
  return await tryV8Chart(ticker);
}

async function tryV7Batch(ticker) {
  const crumb = await getYFCrumb();

  const symbols  = [`${ticker}.NS`, `${ticker}.BO`, ...INDEX_MAP.map(i => i.sym)];
  const symParam = encodeURIComponent(symbols.join(','));
  const crumbQ   = crumb ? `&crumb=${encodeURIComponent(crumb)}` : '';

  for (const base of ['https://query1.finance.yahoo.com', 'https://query2.finance.yahoo.com']) {
    try {
      const resp = await fetch(`${base}/v7/finance/quote?symbols=${symParam}${crumbQ}`, {
        credentials: 'include',
        headers: { Accept: 'application/json' },
        signal: AbortSignal.timeout(8000),
      });
      if (resp.status === 401 || resp.status === 403) { _yfCrumb = null; continue; }
      if (!resp.ok) continue;

      const json   = await resp.json();
      const quotes = json?.quoteResponse?.result || [];
      if (!quotes.length) continue;

      const find = sym => quotes.find(q => q.symbol === sym);
      const sq   = find(`${ticker}.NS`) || find(`${ticker}.BO`);
      const stockQuote = sq ? quoteToStock(sq) : null;
      const indices    = INDEX_MAP.map(({ sym, label, note }) => {
        const q = find(sym); if (!q) return null;
        const chg = q.regularMarketChangePercent ?? 0;
        return { name: label, chg: Math.round(chg * 100) / 100, note };
      }).filter(Boolean);

      return { stockQuote, indices };
    } catch (e) {
      console.warn('[ERA] v7 batch failed:', e.message);
    }
  }
  return null;
}

async function tryV8Chart(ticker) {
  // Each symbol gets its own v8/chart call — no crumb required
  const allSyms = [
    { sym: `${ticker}.NS`, role: 'stock' },
    { sym: `${ticker}.BO`, role: 'stock_bo' },
    ...INDEX_MAP.map(i => ({ sym: i.sym, role: 'index', meta: i })),
  ];

  const results = await Promise.allSettled(allSyms.map(async ({ sym, role, meta }) => {
    const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?interval=1d&range=2d`;
    const r = await fetch(url, {
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(6000),
    });
    if (!r.ok) throw new Error(`${r.status}`);
    const json  = await r.json();
    const m     = json?.chart?.result?.[0]?.meta;
    if (!m) throw new Error('no meta');
    return { role, meta, sym, price: m.regularMarketPrice, chg: m.regularMarketChangePercent ?? 0, sq: m };
  }));

  let stockQuote = null;
  const indices  = [];

  results.forEach((res, i) => {
    if (res.status !== 'fulfilled') return;
    const { role, meta, chg, price, sym, sq } = res.value;
    if (role === 'stock' && !stockQuote) {
      stockQuote = {
        price,
        chg:       Math.round(chg * 100) / 100,
        chgAbs:    sq.regularMarketChange ?? 0,
        shortName: sq.shortName || sq.instrumentType || ticker,
        longName:  sq.longName || null,
        prevClose: sq.previousClose,
        dayHigh:   sq.dayHigh,
        dayLow:    sq.dayLow,
        volume:    sq.regularMarketVolume,
      };
    }
    if (role === 'stock_bo' && !stockQuote) {
      stockQuote = { price, chg: Math.round(chg * 100) / 100, chgAbs: sq.regularMarketChange ?? 0, shortName: ticker };
    }
    if (role === 'index') {
      indices.push({ name: meta.label, chg: Math.round(chg * 100) / 100, note: meta.note });
    }
  });

  console.log('[ERA] v8 chart result — stockQuote:', !!stockQuote, '| indices:', indices.length);
  return { stockQuote, indices };
}

function quoteToStock(sq) {
  return {
    price:     sq.regularMarketPrice,
    chg:       sq.regularMarketChangePercent ?? 0,
    chgAbs:    sq.regularMarketChange ?? 0,
    shortName: sq.shortName || sq.longName,
    longName:  sq.longName,
    prevClose: sq.regularMarketPreviousClose,
    dayHigh:   sq.regularMarketDayHigh,
    dayLow:    sq.regularMarketDayLow,
    volume:    sq.regularMarketVolume,
  };
}

// ── Keyword builder: precise, company-name-first ──────────────────────────────
// Primary keyword is always the full company name (from Yahoo Finance).
// We never use short/ambiguous forms like 'sib', 'south bank', 'cipla' (ticker).
function buildKeywords(ticker, companyName) {
  const t = ticker.toLowerCase().replace(/[-&]/g, '');

  // If we have the company name from Yahoo Finance, use it as primary keyword.
  // This is always the most accurate source (e.g. "South Indian Bank" not "south bank").
  if (companyName) {
    const primary = companyName.toLowerCase(); // e.g. "south indian bank"
    const secondary = ticker.toLowerCase();    // e.g. "southbank"
    // Only add secondary if it's long enough to be unambiguous (> 5 chars)
    const keys = [primary];
    if (secondary.length > 5 && secondary !== primary.replace(/\s/g, '')) {
      keys.push(secondary);
    }
    return keys;
  }

  // Fallback curated map — only precise, long phrases. No short forms.
  const map = {
    'icicibank':    ['icici bank'],
    'hdfcbank':     ['hdfc bank'],
    'sbin':         ['state bank of india'],
    'tatamotors':   ['tata motors'],
    'reliance':     ['reliance industries'],
    'infy':         ['infosys'],
    'tcs':          ['tata consultancy services'],
    'bajfinance':   ['bajaj finance'],
    'bajajfinsv':   ['bajaj finserv'],
    'hindunilvr':   ['hindustan unilever'],
    'nestleind':    ['nestle india'],
    'kotakbank':    ['kotak mahindra bank'],
    'axisbank':     ['axis bank'],
    'ltim':         ['ltimindtree'],
    'maruti':       ['maruti suzuki'],
    'sunpharma':    ['sun pharmaceutical'],
    'drreddy':      ["dr reddy's laboratories"],
    'divislab':     ["divi's laboratories"],
    'asianpaint':   ['asian paints'],
    'pidilitind':   ['pidilite industries'],
    'ongc':         ['oil and natural gas corporation'],
    'coalindia':    ['coal india'],
    'ntpc':         ['ntpc limited'],
    'adaniports':   ['adani ports'],
    'bhartiartl':   ['bharti airtel'],
    'southbank':    ['south indian bank'],
    'federalbnk':   ['federal bank'],
    'idfcfirstb':   ['idfc first bank'],
    'bandhanbnk':   ['bandhan bank'],
    'indusindbk':   ['indusind bank'],
    'wipro':        ['wipro limited'],
    'hcltech':      ['hcl technologies'],
    'irctc':        ['irctc'],
    'zomato':       ['zomato'],
    'paytm':        ['paytm'],
    'dmart':        ['avenue supermarts'],
    'titan':        ['titan company'],
    'jswsteel':     ['jsw steel'],
    'tatasteel':    ['tata steel'],
    'cipla':        ['cipla limited'],
    'itc':          ['itc limited'],   // prevents "ITC Hotels" matching ITC Ltd searches
  };

  return map[t] || [ticker.toLowerCase()];
}

// ── News: Google News search + article content fetch ─────────────────────────
// Mirrors what you'd get by typing "[Company] stock news" into Google News.
// Also tries to fetch full article text via CORS proxy so Claude can actually read it.

const RSS_NOISE = [
  /share price highlights/i, /stock price (history|today|live)/i,
  /live updates?.*stock/i,   /\bprice live\b/i, /intraday (update|chart)/i,
];

async function fetchRSSNews(ticker, companyName, keywords) {
  const company  = companyName || ticker;
  const allItems = [];

  // ── Primary: Google News search (like typing in Google) ──────────────────
  const gnQuery  = `"${company}" stock`;
  const gnUrl    = `https://news.google.com/rss/search?q=${encodeURIComponent(gnQuery)}&hl=en-IN&gl=IN&ceid=IN:en`;

  // ── Secondary: curated Indian financial feeds ─────────────────────────────
  const feeds = [
    { name: 'Google News', url: gnUrl },
    ...RSS_FEEDS,
  ];

  const headlineMatches = (h, kw) => {
    const k = kw.toLowerCase();
    if (k.length <= 4) return new RegExp(`(?:^|[\\s(])${k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?=[\\s,.):]|$)`, 'i').test(h);
    return h.toLowerCase().includes(k);
  };

  await Promise.all(feeds.map(async feed => {
    try {
      const resp = await fetch(feed.url, {
        headers: { Accept: 'application/rss+xml,text/xml,*/*' },
        signal: AbortSignal.timeout(8000),
      });
      if (!resp.ok) return;
      const items = parseRSS(await resp.text(), feed.name);
      const relevant = items.filter(item => {
        if (RSS_NOISE.some(p => p.test(item.headline))) return false;
        return keywords.some(kw => headlineMatches(item.headline, kw));
      });
      allItems.push(...relevant);
    } catch (e) {
      console.warn(`[ERA] RSS failed (${feed.name}):`, e.message);
    }
  }));

  // Dedupe by headline similarity, sort by recency
  const seen = new Set();
  const deduped = allItems.filter(i => {
    const key = i.headline.toLowerCase().slice(0, 40);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).sort((a, b) => b.pubDate - a.pubDate).slice(0, 6);

  // ── Enrich top 3 items with full article text via CORS proxy ─────────────
  // This lets Claude actually read the article, not just the headline.
  const enriched = await Promise.allSettled(deduped.slice(0, 3).map(async item => {
    const text = await tryFetchArticleText(item.link);
    return { ...item, articleText: text };
  }));

  const withContent = enriched
    .filter(r => r.status === 'fulfilled')
    .map(r => r.value);

  // Append remaining items (no content fetch attempted)
  return [...withContent, ...deduped.slice(3)];
}

// Fetch article HTML via allorigins CORS proxy and extract readable text
async function tryFetchArticleText(url) {
  if (!url) return null;
  try {
    const proxy = `https://api.allorigins.win/get?url=${encodeURIComponent(url)}`;
    const r = await fetch(proxy, { signal: AbortSignal.timeout(8000) });
    if (!r.ok) return null;
    const data = await r.json();
    const html = data.contents || '';
    // Strip scripts, styles, nav, ads — keep body text
    const clean = html
      .replace(/<(script|style|nav|header|footer|aside|form)[^>]*>[\s\S]*?<\/\1>/gi, ' ')
      .replace(/<[^>]+>/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    // Return first 2000 chars — enough for Claude to understand the article
    return clean.length > 100 ? clean.slice(0, 2000) : null;
  } catch {
    return null;
  }
}

// ── Reddit News ───────────────────────────────────────────────────────────────
async function fetchRedditNews(keywords) {
  const primary = keywords[0]; // e.g. "south indian bank"
  // Use quoted phrase for exact match — prevents "south" matching "south bank london"
  const query   = `"${primary}"`;
  const allPosts = [];

  await Promise.all(REDDIT_SUBS.map(async sub => {
    try {
      // restrict_sr=1 = stay within this subreddit (CRITICAL — without it searches all Reddit)
      const url = `https://www.reddit.com/r/${sub}/search.json?q=${encodeURIComponent(query)}&sort=new&limit=20&t=month&restrict_sr=1`;
      const resp = await fetch(url, {
        headers: { Accept: 'application/json', 'User-Agent': 'ERA-StockLens/1.3' },
        signal: AbortSignal.timeout(8000),
      });
      if (!resp.ok) return;

      const data  = await resp.json();
      const posts = data?.data?.children || [];

      posts.forEach(p => {
        const post  = p.data;
        const title = post.title.toLowerCase();

        // STRICT: the TITLE must mention the company — body-only mentions are noise.
        // We only show/analyse the title, so body-only = we can't verify relevance.
        // e.g. "I made 9.5L profit" with ITC buried in the body looks like a general post
        // because its title has nothing about ITC — don't include it.
        if (!keywords.some(kw => title.includes(kw.toLowerCase()))) return;

        const ageMs = Date.now() - post.created_utc * 1000;
        const age   = ageMs < 3600000
          ? `${Math.round(ageMs / 60000)}m ago`
          : ageMs < 86400000
            ? `${Math.round(ageMs / 3600000)}h ago`
            : `${Math.round(ageMs / 86400000)}d ago`;

        allPosts.push({
          headline:    post.title,
          source:      `r/${sub}`,
          age, pubDate: post.created_utc * 1000,
          link:        `https://reddit.com${post.permalink}`,
          sentiment:   'neutral',
          score:       post.score,
        });
      });
    } catch (e) {
      console.warn(`[ERA] Reddit failed (r/${sub}):`, e.message);
    }
  }));

  return allPosts.sort((a, b) => (b.score || 0) - (a.score || 0)).slice(0, 10);
}

// ── Regex RSS parser (no DOMParser — works in service workers) ────────────────
function parseRSS(xml, sourceName) {
  const items  = [];
  const now    = Date.now();
  const blocks = xml.match(/<item[\s>][\s\S]*?<\/item>/gi) || [];

  blocks.forEach(block => {
    const title   = extractTag(block, 'title');
    const pubDate = extractTag(block, 'pubDate');
    const link    = extractTag(block, 'link') || extractTag(block, 'guid');
    if (!title || title.length < 8) return;

    const pd    = pubDate ? new Date(pubDate).getTime() : now;
    if (isNaN(pd)) return;
    const ageMs = now - pd;
    if (ageMs > 48 * 3600000) return; // 48h window

    const age = ageMs < 3600000
      ? `${Math.round(ageMs / 60000)}m ago`
      : `${Math.round(ageMs / 3600000)}h ago`;

    // Extract description/snippet — gives Claude more than just the headline
    const rawDesc = extractTag(block, 'description') || extractTag(block, 'content:encoded') || '';
    const description = rawDesc
      .replace(/<[^>]+>/g, ' ')  // strip HTML tags from description
      .replace(/\s+/g, ' ').trim()
      .slice(0, 400);

    items.push({ headline: title, description, source: sourceName, age, pubDate: pd, link, sentiment: 'neutral' });
  });
  return items;
}

function extractTag(xml, tag) {
  const re = new RegExp(`<${tag}[^>]*>(?:<!\\[CDATA\\[)?([\\s\\S]*?)(?:\\]\\]>)?<\\/${tag}>`, 'i');
  const m  = xml.match(re);
  if (!m) return null;
  return m[1].trim()
    .replace(/\]\]>\s*$/, '')          // strip any trailing CDATA close marker
    .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'");
}

// ── Portfolio from ERA server ─────────────────────────────────────────────────
async function fetchPortfolio() {
  try {
    const s = await fetch(`http://localhost:${ERA_PORT}/api/portfolio/status`, { signal: AbortSignal.timeout(2000) });
    if (!s.ok) return null;
    const status = await s.json();
    if (!status.connected) return null;
    const h = await fetch(`http://localhost:${ERA_PORT}/api/portfolio/holdings`, { signal: AbortSignal.timeout(5000) });
    if (!h.ok) return null;
    return (await h.json()).holdings || null;
  } catch (_) { return null; }
}

// ── Fallback market context ───────────────────────────────────────────────────
// NOTE: % numbers are already shown in the index pills — don't repeat them here.
// This text is ONLY shown in the "marketContext" summary when Claude is unavailable.
// With Claude, this function's output is overwritten by the AI response.
function buildFallbackContext(stockQuote, indices, broadMove) {
  const nifty = indices.find(i => i.name === 'Nifty 50');
  if (!nifty) return null;

  const stockDir = (stockQuote?.chg ?? 0) >= 0 ? 'moving up' : 'falling';
  if (broadMove) {
    const mktDir = nifty.chg >= 0 ? 'broad rally' : 'broad selloff';
    return `${mktDir.charAt(0).toUpperCase() + mktDir.slice(1)} across indices — stock ${stockDir} likely tracks the market, not a company-specific event.`;
  }
  if (stockQuote?.chg != null && Math.abs(stockQuote.chg) > 1.5) {
    return `Indices broadly flat while stock has moved — likely a company-specific catalyst. Check news.`;
  }
  return null; // flat market + flat stock — nothing useful to say
}

// ── Claude Haiku ─────────────────────────────────────────────────────────────
async function callClaude(apiKey, ticker, companyName, stockQuote, indices, rssItems, redditItems, broadMove) {
  const stockLine = stockQuote
    ? `${ticker} (${companyName || ticker}): ₹${stockQuote.price} | ${stockQuote.chg >= 0 ? '+' : ''}${stockQuote.chg?.toFixed(2)}%`
    : `${ticker}: price unavailable`;

  const indexLines = indices
    .filter(i => i.chg !== 0)
    .map(i => `  ${i.name} (${i.note}): ${i.chg >= 0 ? '+' : ''}${i.chg.toFixed(2)}%`)
    .join('\n');

  // Build news lines — include article text when available so Claude reads the actual article
  const newsLines = rssItems.map((n, i) => {
    const base = `N${i + 1}. [${n.source}] ${n.headline} (${n.age})`;
    const body  = n.articleText ? `\n     Article text: ${n.articleText.slice(0, 800)}` : (n.description ? `\n     Snippet: ${n.description.slice(0, 300)}` : '');
    return base + body;
  }).join('\n\n') || '  (none)';

  const redditLines = redditItems.map((n, i) =>
    `R${i + 1}. [${n.source}] ${n.headline} (${n.age})${n.score ? ` ↑${n.score}` : ''}`
  ).join('\n') || '  (none)';

  const prompt = `You are a concise financial analyst for Indian retail investors. Be direct.

Stock: ${stockLine}
Broad market move (Nifty >0.8%): ${broadMove ? 'YES' : 'NO'}
Index moves (already shown in UI — do NOT repeat % numbers):
${indexLines || '  (no data)'}

News articles (N1, N2…):
${newsLines}

Reddit posts (R1, R2…):
${redditLines}

Respond ONLY with valid JSON, no markdown, no extra text:
{
  "newsSummary": ["impact sentence 1", "impact sentence 2"],
  "redditPoints": [
    {"inference": "what this post implies for the stock", "ref": 1}
  ]
}

Rules for newsSummary:
- READ the article text provided, not just the headline. Base your insight on what the article actually says.
- For each relevant article: 1-2 sentences on WHAT happened and HOW it specifically impacts ${companyName || ticker} — price, earnings, business, sentiment.
- If the article only mentions ${companyName || ticker} in passing (e.g. as one example among many), SKIP IT.
- If no articles are genuinely about this company: return exactly ["No company-specific news in the last 48h — today's move appears macro-driven."]
- End each insight with [Source name].

Rules for redditPoints:
- Max 2 items. Only where the POST TITLE directly discusses this stock.
- 1 sentence: what is the community thinking/asking/doing about this stock?
- ref = R-number. If titles are vague or off-topic: return []

General: No % numbers (shown in pills). No URLs. Be specific — name the actual catalyst, not generic statements.`;

  try {
    const resp = await fetch('https://api.anthropic.com/v1/messages', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': apiKey,
        'anthropic-version': '2023-06-01',
        'anthropic-dangerous-direct-browser-access': 'true',
      },
      body: JSON.stringify({
        model: 'claude-haiku-4-5-20251001',
        max_tokens: 800,
        messages: [{ role: 'user', content: prompt }],
      }),
      signal: AbortSignal.timeout(20000),
    });

    if (!resp.ok) {
      const errBody = await resp.text().catch(() => '');
      console.error(`[ERA] Claude HTTP ${resp.status}:`, errBody.slice(0, 200));
      return null;
    }
    const json = await resp.json();
    const raw  = json?.content?.[0]?.text || '';
    console.log('[ERA] Claude raw response:', raw.slice(0, 300));
    const m = raw.match(/\{[\s\S]*\}/);
    if (!m) { console.warn('[ERA] Claude: no JSON found in response'); return null; }
    return JSON.parse(m[0]);
  } catch (e) {
    console.error('[ERA] Claude failed:', e.message);
    return null;
  }
}
