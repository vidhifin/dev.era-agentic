# GitHub Push Instructions

The git repo is already initialised with the initial commit.
Run these commands in your Terminal from the ERA folder:

```bash
cd ~/Desktop/ERA

# Step 1 — Install gh CLI if not already (one-time)
brew install gh

# Step 2 — Authenticate with GitHub
gh auth login
# Choose: GitHub.com → HTTPS → Login with browser

# Step 3 — Create a new repo and push (choose one)

# Option A: New PRIVATE repo named "era-market"
gh repo create era-market --private --source=. --push

# Option B: New PUBLIC repo
gh repo create era-market --public --source=. --push

# Step 4 — Verify
gh repo view --web
```

## Install the daily cron job (also run once)

```bash
cd ~/Desktop/ERA
bash install_cron.sh
```

This registers the launchd job that runs `python3 india_market.py --update`
every day at 9:00 PM IST. Logs go to `~/Desktop/ERA/update_daily.log`.

To check it's running:
```bash
launchctl list | grep era
```

To run it manually right now:
```bash
bash ~/Desktop/ERA/update_daily.sh
```
