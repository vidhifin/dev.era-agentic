# 🚀 Hosting the Equity Research Web App

## Option A — Run Locally (Simplest)

1. **Install dependencies** (one-time):
   ```bash
   pip install -r requirements.txt
   ```

2. **Launch the app**:
   ```bash
   streamlit run app.py
   ```
   Your browser opens automatically at **http://localhost:8501**

3. The app stays live as long as your terminal window is open.
   Press `Ctrl+C` to stop it.

---

## Option B — Free Hosting on Streamlit Cloud (Permanent URL)

Streamlit Community Cloud gives you a **free permanent URL** like:
```
https://your-name-equity-analyst.streamlit.app
```

### Step 1 — Push to GitHub

```bash
# One-time: create a new GitHub repo (via github.com or the CLI)
gh repo create equity-analyst --public

# From the equity_analyst folder:
cd /path/to/equity_analyst
git init
git add equity_analyst.py app.py requirements.txt HOW_TO_USE.md DEPLOY.md
git commit -m "Initial commit"
git remote add origin https://github.com/YOUR_USERNAME/equity-analyst.git
git push -u origin main
```

### Step 2 — Deploy on Streamlit Cloud

1. Go to **https://share.streamlit.io** and sign in with GitHub
2. Click **"New app"**
3. Fill in:
   - **Repository**: `YOUR_USERNAME/equity-analyst`
   - **Branch**: `main`
   - **Main file path**: `app.py`
4. Click **"Deploy"** — done in ~2 minutes

### Step 3 — Share your URL

Your app is now live at:
```
https://YOUR_USERNAME-equity-analyst-app-XXXX.streamlit.app
```
Share this link with anyone — no install needed, works on mobile too.

---

## Option C — Self-Hosted on a VPS / Cloud VM

### On any Ubuntu server (AWS EC2, DigitalOcean, etc.):

```bash
# Install
git clone https://github.com/YOUR_USERNAME/equity-analyst.git
cd equity-analyst
pip install -r requirements.txt

# Run with nohup so it survives after logout
nohup streamlit run app.py --server.port 8501 --server.headless true &

# Access at: http://YOUR_SERVER_IP:8501
# (Open port 8501 in your firewall/security group)
```

### With nginx reverse proxy (for https + custom domain):

```nginx
server {
    listen 80;
    server_name yourdomain.com;

    location / {
        proxy_pass http://localhost:8501;
        proxy_set_header Host $host;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
```

---

## Quick Comparison

| Option | URL | Cost | Setup Time |
|--------|-----|------|------------|
| Local (streamlit run) | localhost:8501 | Free | 1 min |
| Streamlit Cloud | *.streamlit.app | Free | 5 min |
| VPS (EC2/DigitalOcean) | your domain | ~$5/mo | 20 min |

**Recommendation:** Start with **Streamlit Cloud** — it's free, permanent, and requires zero server management.

---

## Updating the App

After making changes to `app.py` or `equity_analyst.py`:

```bash
git add -A
git commit -m "Update analysis"
git push
```

Streamlit Cloud auto-redeploys within ~30 seconds. No manual steps needed.

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `ModuleNotFoundError: streamlit` | Run `pip install -r requirements.txt` |
| App shows "demo data" | Normal — screener.in is only accessible from your machine, not cloud servers. The app uses realistic fallback data in hosted environments. |
| Port 8501 already in use | `streamlit run app.py --server.port 8502` |
| Streamlit Cloud: app sleeping | Click "Wake up" — free tier apps sleep after inactivity |
