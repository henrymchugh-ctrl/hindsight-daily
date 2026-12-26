**Paused (Dec 25, 2026).** The game now builds its own Daily from the history it already has. This robot only comes back if Hindsight gets a data plan licensed for public display.

# Hindsight Daily robot
Every weekday morning GitHub runs `make_daily.py`. It finds the last session's biggest US stock movers (over $2B market cap, at least 3% move) that had real headlines, grabs their 5-minute candles, hides the company name in the headlines, and saves `daily.json`. The game loads it from `https://raw.githubusercontent.com/<you>/hindsight-daily/main/daily.json`.

Setup (once): add the repo secret `FINNHUB_KEY` (Settings → Secrets and variables → Actions). To run it now: Actions → Make today's Daily → Run workflow.
Data: candles from Yahoo Finance's public chart endpoint, headlines from Finnhub (free plan, 60 calls/min).
