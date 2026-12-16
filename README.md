# SRK Market Terminal

**NSE trend & momentum screener** — by Dr. M. Rajkumar · ShazVerse Technologies

An SRK-family app that scans ~130 Indian indices, NSE large caps, F&O mid caps and global cues, and shows:

- **Daily screener** — EMA 20/50/200, RSI 14, MACD 12-26-9, Supertrend 10×3, ATR, volume vs 20-day average, 52-week range, and a 0–8 trend score (Bullish / Neutral / Bearish).
- **Setup tags** — MACD crossovers, EMA 20 reclaim/break, Supertrend flips, 52-week highs, volume surges, golden/death cross, RSI extremes.
- **Weekly / Monthly EMA 10 scanner** — fresh weekly crossovers, and the *Prime long* setup (weekly cross up while the monthly is already above its EMA 10).
- **Watchlist**, a detail sheet with a 90-day chart, and an **English / தமிழ்** toggle.

Readings are mechanical indicator values for study — not investment advice.

## How it works

```
GitHub Actions (weekdays 12:30 PM & 4:15 PM IST)
  → scanner.py downloads candles from Yahoo Finance
  → writes data/scan.json and commits it
  → deploys the app to GitHub Pages
Android APK / Windows app → read data/scan.json from this repo
```

No server and no paid API — everything runs on free GitHub Actions + GitHub Pages.

## Set-up (one time, ~5 minutes)

1. Create a **public** GitHub repo named `SRK-Market-Terminal` and upload all these files (keep the `.github` folder).
2. Repo **Settings → Pages → Source: GitHub Actions**.
3. Repo **Settings → Actions → General → Workflow permissions: Read and write**.
4. **Actions** tab → *Scan NSE & deploy app* → **Run workflow**. After ~2 minutes your app is live at
   `https://<your-username>.github.io/SRK-Market-Terminal/` with real data (the sample data is replaced).
5. **Actions** → *Build Android APK* → **Run workflow**. The APK appears under **Releases → apk-latest**.

### Install
- **Android (OnePlus)**: download `SRK-Market-Terminal.apk` from Releases and install it — or open the Pages link in Chrome → ⋮ → *Add to Home screen*.
- **Windows 11**: open the Pages link in Edge → ⋯ → *Apps → Install this site as an app*. It gets its own window and Start-menu icon.

## Customise
- **Stocks**: edit `symbols.json` (Yahoo symbols — `.NS` for NSE, `.BO` for BSE). Failed symbols are skipped and listed in Settings.
- **Schedule**: edit the `cron` lines in `.github/workflows/scan-and-deploy.yml` (times are UTC; IST = UTC + 5:30).
- **Scoring**: `analyse_daily()` in `scanner.py`.

## Run locally
```bash
pip install -r requirements.txt
python scanner.py          # live scan
python scanner.py --demo   # sample data, no internet needed
python -m http.server 8000 # open http://localhost:8000
```

## Credit
Inspired by the idea of Ittipat10/market-intelligence-terminal. SRK Market Terminal is an independent re-implementation for the Indian market — none of the original project's code is used.

© 2026 Dr. M. Rajkumar · ShazVerse Technologies
