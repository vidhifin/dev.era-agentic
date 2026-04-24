/**
 * ERA Agentic — Background Service Worker v2.0
 *
 * All intelligence has moved to the ERA server (localhost:5050).
 * This file is now a thin proxy: receive ticker → call /synthesize → return payload.
 * Cache is kept here (15 min TTL) to avoid re-hitting the server on repeated views.
 */

const CACHE_TTL_MS = 15 * 60 * 1000;
const ERA_PORT     = 5050;
const cache        = {};

// ── Message listener ──────────────────────────────────────────────────────────
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === 'FETCH_STOCK_DATA') {
    handleFetch(msg.ticker).then(sendResponse).catch(err => sendResponse({ error: err.message }));
    return true; // keep channel open for async response
  }
  if (msg.type === 'CLEAR_CACHE') {
    delete cache[msg.ticker];
    sendResponse({ ok: true });
    return true;
  }
});

// ── Main fetch: call ERA server /synthesize ───────────────────────────────────
async function handleFetch(ticker) {
  const hit = cache[ticker];
  if (hit && Date.now() - hit.ts < CACHE_TTL_MS) return { data: hit.data };

  try {
    const resp = await fetch(`http://localhost:${ERA_PORT}/synthesize`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ ticker }),
      signal:  AbortSignal.timeout(30000),
    });

    if (!resp.ok) throw new Error(`ERA server returned HTTP ${resp.status}`);

    const payload = await resp.json();
    const asOf    = new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });

    const data = { ...payload, asOf };
    cache[ticker] = { data, ts: Date.now() };
    return { data };

  } catch (e) {
    console.error('[ERA] Server fetch failed:', e.message);
    throw new Error('ERA server not running — start it with: cd era-server && python main.py');
  }
}
