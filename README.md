# Vector for NonKYC

Vector runs a local **paper trading** dashboard with public NonKYC spot data. No exchange key is needed. It has no private order transport and cannot place live orders. The virtual cash, fills and profit reserve exist only in the local database.

## Start on Windows

1. Double-click **Start Vector.cmd**. Keep its console open. The bundled UI needs no Node installation. A fresh copy needs Python 3.11 on PATH and internet access for the initial dependency install. This workspace already includes a virtual environment.
2. Your browser opens [the local dashboard](http://127.0.0.1:8876). Enter the randomly generated sign-in code printed in the console. A new launch invalidates earlier sessions.
3. In Settings, check the paper budget (default 40 USDT), fee estimate (default 0.2% per fill) and reinvestment (0%). Set your budget before the first fill. Settings changes require a paused bot with no open positions and reset validation progress.
4. Use Watchlist to add active USDT pairs. BTC/USDT is previewed automatically but only becomes eligible if you add it. A missing, stale, paused or invalid tracked market blocks new entries. Remove unavailable pairs from the list. Existing positions remain exit-only.
5. In Research, select a pair and run a historical replay. Press Start bot for forward paper trading. The engine can skip every trade. See Watchlist for scores and reasons. The Activity page exports the latest 250 fills. Older events are in SQLite.
6. Pause stops entries and allows exit management. Emergency Stop cancels paper entries, stops strategies and preserves existing stop levels. Reset leaves the engine paused. Closing a tab leaves the service running. Press Ctrl+C in the console to shut it down. A running paper session resumes on relaunch after fresh data arrives. While offline, the simulator cannot fill stops or send alerts.

## Paper limit orders

At the first upgrade to the grid engine, existing pairs including BELLS/USDT are armed too. New pairs join the automatic grid by default. Adding a pair while paused queues the request for the next start. No exchange orders are sent.

The engine checks the whole watchlist on each tick. It ranks eligible signal entries by score. Free slots can also take automatic ladders without a qualifying directional signal. Each pair holds one of three slots, including all its pending buys and any open position. Once three pairs occupy slots, new pairs wait. A stale tracked market suspends new entries across the watchlist. Removing a pair cancels its buys and leaves any holdings exit-only.

The grid tries four prices below the midpoint at 1, 3, 6 and 10 times a volatility step of 0.5% to 1.8%. It sizes the entire group against one 20% allocation and one 0.5% planned loss budget. If necessary it tries fewer levels, with at least two. Open paper orders shows the amount reserved, limits, distance to market, stops and expiration. The chart labels each limit B1, B2 and so on.

The simulator requires an observed ask at or below the limit. It fills at most one rung per book sequence and drops any unfilled part of a partially executed rung. Fills update a single weighted entry. Additional fills create staggered profit exits where minimums permit. The first exit cancels remaining buys. Stops and sharp declines can also cancel orders. Unfilled automatic ladders refresh after 30 minutes or a 2.5% upward move. After the first strategy candle closes, a qualifying signal can replace an untouched ladder for that pair.

Watchlist lets you replace unfilled buys with **Buy now**, **Set limit buy** or **Auto-place buys**. Manual amounts are ceilings including fees. A manual limit expires after 24 hours. Manual orders disable that pair’s automatic grid. **Cancel buys** disables its grid and clears outstanding buys. Future strategy signals remain eligible. Pause, Emergency Stop and daily lock cancel buys. Active grids can re-arm on resume. Resting orders survive normal restarts.

Settings offers Balanced (65 points, 5 minutes), Active (55, 5 minutes) and Conservative (75, 15 minutes). The automatic grid checkbox applies to future additions. Turn off individual grids on Watchlist. Profile thresholds apply to directional signals, not limit ladders. Historical Research compares signals only. Use recorded book replay or forward paper trading to assess grid behavior.

## Candle analysis

Restart the service once after updating. A new validation run starts because the entry rules changed. Previous validation details are archived in the paper state. Cash, trade history, positions, locks and the watchlist are retained. Five-minute recordings have separate .5m filenames.

Overview starts on your first watchlist pair. It shows the latest confirmed book timestamp, entry decision and countdown to the next 5-minute close. The bot waits for the exchange to publish the closed bar. It needs 168 consecutive bars to calculate the hourly trend. Activity logs one summary per newly analyzed candle while running. Scores and order checks can change between summaries as the spread changes.

Quiet books request a fresh snapshot after about 12 seconds. Entries stop immediately when a book is stale, missing or invalid. The 20-second delay before logging a sustained outage only affects alerts. Successful snapshots can have the same sequence when the market is unchanged.

## What a result means

Six setups cover momentum, breakouts, mean reversion, trend pullbacks, RSI dips and Bollinger Band rebounds. The weighted scores and profile cutoffs are heuristic and have not been independently validated. Evaluate unseen data before drawing conclusions. Increment VERSION in engine.py when changing strategy rules to invalidate previous progress.

The Research screen compares each strategy with the adaptive selector on up to 4,500 five-minute candles for one pair. Entries use the following open, an assumed 0.2% friction per side plus configured fees, and a size cap based on previous volume. It prioritizes stops on ambiguous bars and liquidates open positions at the last close. It estimates returns, win rate, close-based drawdown and a gross buy-and-hold comparison. This is a signal comparison, not a portfolio simulation. It cannot reconstruct a historic order queue or apply multi-pair exposure and daily pauses. Gaps and changing market rules can bias results.

In an earlier **15-minute** BTC/USDT replay of 1,499 closed candles (last candle opened 2026-12-29 04:00 UTC), the adaptive rule lost about 4.08% across 27 simulated trades, with 4.41% drawdown. Holding gained about 4.02%. This short sample does not support a claim of profitability.

### Held-out check, December 2026

About 15.6 days of saved 5-minute candles (13 to 29 December) for four pairs, Balanced profile, 40 USDT, 0.2% fee and 0.2% friction per side. Figures are the adaptive rule's return on the whole budget. Each pair is replayed alone.

| Pair | First 60% | Last 40% | Holding, last 40%, full budget | Holding, last 40%, 20% of budget |
|---|---|---|---|---|
| SOL/USDT | -2.05% | -4.31% | -2.0% | -0.4% |
| XRP/USDT | -2.06% | -1.29% | -1.7% | -0.3% |
| XBT/USDT | +7.21% | -6.89% | -34.4% | -6.9% |
| BELLS/USDT | -0.20% | -0.27% | +33.2% | +6.6% |

XBT/USDT on NonKYC is Bitcoin Blake2B, not Bitcoin. Its large rally produced all of the early profit.

A round trip costs about 0.8% of the position. Average price movement per trade before costs was +0.3% to +0.5% on SOL and XRP in the first part, and zero or negative on every pair in the last part. There was no edge to cover the costs.

A rule requiring net reward of at least net risk was selected from 72 variants on the first part by a rule fixed in advance (+8.38% summed over the pairs, against +2.90%). On the last part it lost 4.91% against 12.76%, but only by making 15 trades instead of 62. Its average trade was worse, so it was not adopted. That last part has now been used. Test the next idea on new data.

`evaluate.py` repeats this split. `--fetch` first downloads longer history from the public API into the data folder.

```powershell
.\.venv\Scripts\python.exe evaluate.py SOL_USDT XRP_USDT --fetch 180
```

Forward paper trading uses a public order book. It reserves entries for the next engine tick, caps entry fills at the available best ask, cancels the remainder and walks visible bids for exits. It applies 0.1% extra friction each way plus the configured fee in quote currency. It cannot model all latency, competing orders, impact, price gaps or outages. It rounds sizes to market precision, rejects trades below minimums and reports unsellable remainders. No outside holdings are imported.

Up to three positions count toward the cap, including pending entries and exit-only holdings. Each entry is capped at 20% of the active budget and aims to risk at most 0.5% including costs. Losses can exceed this. A 2% daily equity decline including fees and unrealized changes suspends entries for at least 24 hours, using UTC days. A healthy feed and reconciled paper balances are required to resume. Emergency Stop overrides cooldown recovery. Realized gains restore earlier losses first. Excess profit goes to the reserve unless reinvestment is enabled. The equity metric excludes reserves.

## Validation and live lock

Standard validation tracks 336 cumulative connected hours and 50 full paper position closures. Data outages, downtime and pauses do not earn time. A waiver records an explicit choice to bypass either or both remaining targets. It neither changes the counters nor activates live trading. Tests and isolated demo data do not count toward your validation.

The [public market rules](https://api.nonkyc.io/api/v2/market/info?symbol=BTC_USDT) may advertise trigger orders. The [REST specification](https://api.nonkyc.io/openapi.json) and [WebSocket specification](https://api.nonkyc.io/wsapi.json) did not establish how to place, verify and preserve protective stops for each partial fill through disconnects. The live lock is permanent in this build. A future adapter must independently verify hosted protection, order reconciliation by client ID, cancellation races, stop replacement and concurrent profit exits in an authorized environment. It must require completed backtesting, valid safety checks, and separate manual activation. Do not enter exchange API keys into this build.

## Notification setup

Dashboard events are always available. To use Windows notifications, enable them in Settings while signed in to Windows. For Discord or email, run the following locally from the app folder once per channel, then enable the configured channel in Settings.

```powershell
.\.venv\Scripts\python.exe notifications.py
```

The prompts store a Discord webhook or SMTP account in Windows Credential Manager. Email uses implicit TLS on port 465. Use an app password where required. Never put credentials in the project. Enabling delivery permits future bot events to go to that destination. Alerts may include pair names and strategy names. Delivery retries twice before recording a local error. No third-party notification has been sent in testing.

## Data, backup and testing

Stop the service before copying the entire data folder. Keep the backup private. Restore the folder with the engine stopped. Never run two copies against the same account. For a future VPS, move the ledger and settings after stopping the old instance, provision secrets separately and keep access private. The current service binds to loopback. VPS operation has not been tested.

Order book recordings rotate per symbol at about 8 MB with one previous segment. The optional depth replay uses recorded top-ten snapshots and the overlapping closed-candle history in a disposable ledger. It samples about every 15 seconds and can miss price movements. The first fresh snapshot starts recording.

```powershell
.\.venv\Scripts\python.exe replay_books.py BTC_USDT --capital 40 --fee 0.2
.\.venv\Scripts\python.exe -m pytest -q
# Include the public network smoke test
$env:VECTOR_CHECK_PUBLIC = "1"
.\.venv\Scripts\python.exe -m pytest -q
# Rebuild the bundled dashboard after editing TypeScript (Node 22.12+)
Set-Location web
npm.cmd ci
npm.cmd run build
```

The local engine uses FastAPI, SQLite and a single Windows process lock. app.py owns authentication and scheduling, engine.py owns the paper ledger, market.py handles public data, strategy.py contains signals and candle replay, and notifications.py handles delivery. The dashboard sources and self-hosted production bundle are in web.
