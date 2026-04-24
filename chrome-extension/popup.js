const ERA_PORT = 5050;

// ── Init ──────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  loadSavedKey();
  loadToggle();
  checkERA();

  // Wire all button handlers here — inline onclick is blocked by MV3 CSP
  document.getElementById('checkBtn')?.addEventListener('click', checkERA);
  document.getElementById('toggleKeyBtn')?.addEventListener('click', toggleKeyVisibility);
  document.getElementById('saveKeyBtn')?.addEventListener('click', saveKey);
  document.getElementById('enableToggle')?.addEventListener('change', saveToggle);
});

// ── ERA Server Status + Holdings ──────────────────────────────────────────────
async function checkERA() {
  const dot  = document.getElementById('eraStatusDot');
  const text = document.getElementById('eraStatusText');
  dot.className = 'dot yellow';
  text.textContent = 'Checking…';

  try {
    const resp = await fetch(`http://localhost:${ERA_PORT}/api/portfolio/status`, {
      signal: AbortSignal.timeout(2500),
    });
    const data = await resp.json();

    if (data.connected) {
      dot.className  = 'dot green';
      text.textContent = `Connected · ${data.user_name || 'Zerodha'}`;
      loadHoldings();
    } else {
      dot.className  = 'dot red';
      text.textContent = data.reason === 'no_api_key'
        ? 'Not configured (no KITE_API_KEY)'
        : 'Zerodha not connected';
    }
  } catch (e) {
    dot.className  = 'dot red';
    text.textContent = 'ERA server not running';
  }
}

async function loadHoldings() {
  try {
    const resp = await fetch(`http://localhost:${ERA_PORT}/api/portfolio/holdings`, {
      signal: AbortSignal.timeout(5000),
    });
    const data = await resp.json();
    const holdings = data.holdings || [];

    if (!holdings.length) return;

    const section = document.getElementById('holdingsSection');
    const list    = document.getElementById('holdingsList');
    section.style.display = 'block';

    if (!holdings.length) {
      list.innerHTML = '<div class="no-holdings">No holdings found</div>';
      return;
    }

    list.innerHTML = holdings.map(h => {
      const color = h.day_change_pct >= 0 ? '#22c55e' : '#ef4444';
      const arrow = h.day_change_pct >= 0 ? '▲' : '▼';
      return `
        <div class="holding-row">
          <span class="h-ticker">${h.symbol}</span>
          <span class="h-name">${h.name}</span>
          <span class="h-pnl" style="color:${color}">${arrow}${Math.abs(h.day_change_pct).toFixed(1)}%</span>
        </div>`;
    }).join('');
  } catch (e) {
    // silently skip
  }
}

// ── API Key ───────────────────────────────────────────────────────────────────
function loadSavedKey() {
  chrome.storage.sync.get(['claudeKey'], ({ claudeKey }) => {
    if (claudeKey) {
      document.getElementById('apiKeyInput').value = claudeKey;
    }
  });
}

function saveKey() {
  const key = document.getElementById('apiKeyInput').value.trim();
  if (!key) return;
  chrome.storage.sync.set({ claudeKey: key }, () => {
    const saved = document.getElementById('keySaved');
    saved.style.display = 'block';
    setTimeout(() => { saved.style.display = 'none'; }, 2000);
  });
}

function toggleKeyVisibility() {
  const inp = document.getElementById('apiKeyInput');
  inp.type = inp.type === 'password' ? 'text' : 'password';
}

// ── Enable toggle ─────────────────────────────────────────────────────────────
function loadToggle() {
  chrome.storage.sync.get(['enabled'], ({ enabled }) => {
    document.getElementById('enableToggle').checked = enabled !== false;
  });
}

function saveToggle() {
  const enabled = document.getElementById('enableToggle').checked;
  chrome.storage.sync.set({ enabled });
}
