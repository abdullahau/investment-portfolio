# Portfolio dashboard: design

Date: 2026-12-21. Status: draft for approval.

## 1. Intent

The owner holds stocks and ETFs in two brokerage accounts:

- Sarwa Trade: US market, in USD. The owner gets a monthly PDF statement. A small crypto position is entered by hand.
- Intl Securities: UAE market (ADX, DFM), in AED. All entries are typed by hand.

Today a chain of scripts in `tools/` turns the PDFs into CSV logs, and a Jupyter notebook shows the results. The notebook is slow to use, and the data cannot be checked or corrected in one place.

The owner wants a private web dashboard that answers three questions:

1. What do I hold now, and what is it worth?
2. How much have I gained in total (realized, unrealized and income)?
3. Did my choices beat putting the same money into VOO?

The app must also give a clean path from a new statement to trusted numbers: ingest, review, correct, then show.

Later, the owner wants to add real estate. This design does not build that, but the data model must not block it.

## 2. Goals

- Pages: Overview, Holdings, History, Costs, Review, Assets (section 7).
- Repeatable ingestion of Sarwa PDFs from `data/statements/sarwa/`.
- A Review page that shows parsed rows, flags problems, and stores corrections.
- Corrections are kept apart from the parser output. A new parse never loses a correction.
- A form to enter manual transactions (UAE account, crypto, anything else).
- Two VOO benchmark lines that use the same costs, taxes and cash pattern as the owner (section 6).
- Measures of return, cost and efficiency (section 5).
- Anyone can clone the repo and run the app on the included example data. No personal data is in git.

## 3. Non-goals

- Real estate pages or calculations (the asset model allows them later).
- More than one user, or accounts and logins inside the app.
- Tax reports.
- Prices during the trading day. Daily closes are enough.
- Automatic download of statements from Sarwa.
- Changes to the Quarto article `notebooks/stock-v-real-estate.qmd`.

## 4. Anti-goals

The build fails, even if it runs, if any of these is true:

- The app shows holdings that differ from the statement and does not flag the difference.
- A re-parse removes or silently changes a correction.
- Personal data (statements, ledger, corrections, holdings) gets into git.
- The frontend needs npm or a build step.
- One page takes more than about 300 ms to render on this server.

## 5. Measures

### Return

- Money-weighted return (XIRR) over the whole period, and for each calendar year.
- Time-weighted return (TWR) from daily values. Each external deposit or withdrawal starts a new sub-period.
- The same two numbers for each benchmark line.
- For each lot: the gain of the lot, and the gain the same money would have made in VOO from the same buy date.

### Gain

- Realized gain, by FIFO lots.
- Unrealized gain on open lots.
- Income: net dividends and interest.
- Total gain = realized + unrealized + income. Show it for each holding and for the portfolio.

### Gap to VOO

Split the difference between the portfolio and the "same cash" line into these parts:

- Stock choice: the portfolio against the "same timing" line.
- Idle cash: the "same timing" line against the "same cash" line.
- Costs: the fees and taxes paid above those that the benchmark paid.

Currency has little effect, because the AED has a fixed rate to the USD. Show it as one number. Do not split it out further.

### Cost

- Commissions, from the statement column.
- Tax withheld on dividends.
- An estimate of ETF expense ratios. Use the yearly ratio from asset metadata, times the average holding value.
- Optional AED to USD spread on transfers, entered by hand.
- Show each cost in USD, and the total as a percent of the average invested capital per year.

### Efficiency

- The fee as a percent of trade size, for each trade. Flag a trade when this is above a limit in config (default 0.5%).
- Idle cash: the average share of the portfolio that is not invested, and the return it cost against VOO.
- Turnover per year.
- Concentration: the weight of the top five holdings, and weights by sector and country.
- Risk: yearly volatility and the largest drop from a peak, for the portfolio and for VOO.

## 6. Benchmarks

Both lines hold only VOO. Both use the same rules for costs and taxes:

- Trade fee: the Sarwa schedule in config (today, $1 or 0.25% of the trade, whichever is larger). Check the schedule against the Commission column of the statements.
- Dividend tax: 30% withheld (config `TAX_RATE`).
- AED flows: convert to USD at the AEDUSD close of that day.
- VOO dividends, after tax, stay in the benchmark as cash. This cash pays for withdrawals before any VOO is sold. This is the rule in the current `Benchmark` class.

### Line 1: same cash

- Buy VOO on each deposit date, with the deposit amount.
- Sell VOO on each withdrawal date, for the withdrawal amount.
- This line answers: would plain VOO have done better overall?

### Line 2: same timing

Some sells only move money between holdings, and some sells pay for a withdrawal. Only money that enters or leaves the market counts. The line keeps two cash pools:

- New cash: deposits not yet invested.
- Sale cash: proceeds from sells, not yet used.

Rules for each event, in date order:

1. Deposit: add to new cash. Do not buy VOO.
2. Sell: add the proceeds to sale cash. Do not sell VOO.
3. Buy: pay from sale cash first. That part is a move between holdings, so do not buy VOO. Pay the rest from new cash, and buy VOO for that rest.
4. Withdrawal: pay from sale cash first, and sell VOO for that part, because that money leaves the market. Pay the rest from new cash. That money was never invested, so do not sell VOO.
5. Income received on holdings: add it to sale cash.

This line follows when the owner really put new money to work and when money really left. It answers: did my picks beat VOO when held over the same periods?

Both pools are internal to the calculation. Show them on the History page as an aid to debugging only.

## 7. Pages

All pages show values in USD.

- **Overview.** Values: total value, net deposits, total gain, and XIRR for the portfolio and both VOO lines. One chart: the portfolio value and both VOO lines over time. A list of open flags from the Review page.
- **Holdings.** One row per open position: account, quantity, cost, value, unrealized gain, income, total gain, weight, and the VOO comparison for the same money. Click a row to see its lots and transactions.
- **History.** Value over time with deposits marked, the yearly returns table, and the drawdown chart.
- **Costs.** Costs by type and by year, the table of trade fees with flags, idle cash, and turnover.
- **Review.** See section 8.
- **Assets.** One row per asset: symbol, name, kind, currency, exchange, price source, sector, country, expense ratio. Edit any field. Add manual prices by form or by CSV upload.

## 8. Ingestion and review

### Flow

1. The owner puts a PDF into `data/statements/sarwa/`, or uploads it on the Review page.
2. "Parse new" parses each PDF that has no output yet. The output goes to `data/ledger/sarwa/<period>.json`. The parser never changes this file after it writes it. To parse again, the owner presses "Re-parse", and the parser replaces the whole file.
3. The app builds the ledger: parsed rows, then manual rows, then corrections.
4. The Review page lists the flags. The owner accepts, edits or ignores each flagged row.

### Row identity

Each parsed row gets a stable ID: a hash of the source, the statement period, the table name and the row's original fields. A correction points to a row by this ID.

If a re-parse changes a row, its ID changes too. The old correction then has no row to point to. The Review page shows such corrections as "orphaned", so the owner can attach them again or delete them.

### Corrections

The app stores corrections in `data/ledger/corrections.csv`, one per line:

- `id`: the row ID.
- `action`: `edit`, `ignore` or `add`.
- `field`: the field to change, for `edit` only.
- `value`: the new value.
- `note`: free text.
- `created`: the date of the change.

An `add` line holds a whole new row in JSON.

### Manual transactions

The app stores manual entries in `data/ledger/manual.csv`, in the standard columns:

`Date, Type, Symbol, Quantity, Price, Amount, Trading Cost, Currency, Description, Exchange, Source`

The UAE account and crypto rows go here. Move the current rows from `IntlSecurities_transactions.csv`, `crypto_transactions.csv` and `interim_transactions.csv` into this file once.

### Transaction types

Keep `transaction_map.json`. It maps each raw type to one action: `trade`, `cash_flow`, `income`, `corporate_action` or `ignore`. An unknown type is a flag.

### Flags

- An unknown transaction type.
- A symbol with no price data.
- A row that appears to be a duplicate.
- A holdings mismatch. Each Sarwa statement has a Holdings table. Compare its quantities at period end with the quantities that the ledger gives. A difference above 0.0001 shares is a flag.
- A fee above the efficiency limit (for information only).
- An orphaned correction.

## 9. Data layout

```
data/
  statements/
    sarwa/            PDFs for ingestion (git ignores this folder)
    redacted/         redacted copies (local only)
  ledger/             git ignores this folder
    sarwa/<period>.json   parser output, never edited
    manual.csv
    corrections.csv
    transaction_map.json
  assets/             git ignores this folder
    assets.json       asset metadata and the owner's overrides
    prices/<symbol>.csv   manual prices, for example UAE stocks
  cache/              git ignores this folder; delete it at any time
    prices/<symbol>.csv   yfinance closes, dividends, splits
examples/             tracked; a small made-up data set with the same layout
```

Set the data folder with one variable, `PORTFOLIO_DATA_DIR`. The default is `data/`. The included `examples/` folder lets anyone run the app with no personal data.

Asset kinds: `listed` (price from a provider), `manual` (prices from the owner), and later `property` (valuations from the owner, plus rent and costs). Each asset has a currency. Each value goes through one FX step into USD.

## 10. Architecture

- Python 3.14. Use `uv` for everything.
- FastAPI with Jinja templates. HTMX for forms and partial updates. uPlot for charts. Put the HTMX and uPlot files in `static/vendor/`, with no CDN and no npm.
- Use pandas for the calculations. Use pdfplumber in the parser.
- Use no database. The data is small (about 700 rows). The app reads all files into memory and calculates everything when it starts, and again after any change. Keep the results in memory until the next change.
- Prices: yfinance, cached in `data/cache/prices/`. Refresh them once a day with a task inside the app. The Overview page also has a refresh button.

Code layout:

```
src/portfolio/
  config.py        the only config file; reads environment variables
  ingest/sarwa.py  PDF to JSON parser (from tools/1-statement-to-json.py)
  ingest/redact.py redaction (from tools/0-clean-statements.py)
  ledger.py        load, apply corrections, assign row IDs, build flags
  assets.py        metadata, provider prices and manual prices, FX
  positions.py     FIFO lots, daily holdings, daily value
  returns.py       XIRR, TWR, drawdown, volatility
  benchmark.py     the two VOO lines
  costs.py         cost and efficiency measures
  web/app.py       FastAPI routes
  web/templates/
  web/static/
tests/
```

Move the logic of the current `src/*.py` into these modules. Then delete the old files, the root `config.py`, and `tools/` steps 0 to 4.

## 11. Deployment

- A `Dockerfile` and a `docker-compose.yml`, the same pattern as textcast.
- Mount `data/` into the container.
- Caddy (in `home/deploy`) serves the app on its own subdomain. Allow only Tailscale addresses (100.64.0.0/10), so the app needs no login.
- The README tells a new user how to run the app on the example data, locally and in Docker.

## 12. Repo hygiene

- Stop tracking the personal data: `data/transaction-log/`, `tools/raw-data/` (JSON and CSV), `data/manual-source/`, `data/cache/`.
- Rewrite git history to remove these files. This needs a second force push.
- Rewrite the README for the new app and for `uv`. Fold `To-Dos.md` into this design, and then delete it.

## 13. Tests

- Use pytest with the `examples/` data.
- Write tests with known answers for FIFO lots, XIRR, TWR, both benchmark lines (with hand-checked cash pool cases), the application of corrections, and orphan detection.
- Write a parser test against the two made-up statements in `tests/fixtures/sarwa/`. `scripts/make_example_statement.py` builds them from real statements: it keeps the layout and replaces every value.

## 14. Approaches considered

- **A. FastAPI web app (chosen).** It is the same stack as textcast, it supports a real correction screen, and the pages are fast.
- **B. A marimo app.** It is the fastest to build. But the look is harder to control, and pages load slower. The owner wants a clean, fast tool that is easy to maintain.
- **C. A static site, like home.** It is the simplest to run, but it cannot correct data in the browser. This fails a goal.
- **Streamlit:** dropped. It runs the whole page again on every click, which is too heavy.

## 15. Calls made during design (check these)

- **Cash is part of the portfolio value.** The app calculates the cash in each account from the ledger. If it did not, idle deposits would look like losses. Compare the result with the cash line of each statement, and flag a difference.
- **Merger proceeds count as a sell.** The cash goes to sale cash in the "same timing" line, and the gain is realized.
- **Splits.** The ledger quantities are the truth. Use provider prices that are adjusted for splits, and adjust the ledger quantities to the same basis. This prevents a split from being counted twice.
- **The UAE account uses the same VOO benchmark.** Convert AED flows to USD and handle them as section 6 describes. Do not add a UAE index.

## 16. Left to the builder

- The visual style. Follow textcast: CSS variables for serif, sans and mono fonts, light and dark modes, and a calm, plain layout.
- The exact HTMX patterns and the route names.
- How to detect duplicate rows.
- How to show each lot's VOO comparison when the lot is partly sold.
- The order of work, which goes in the implementation plan.
