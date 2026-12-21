# Portfolio Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the notebook and `tools/` scripts with a private FastAPI dashboard. The dashboard ingests Sarwa PDFs and manual entries, lets the owner review and correct them, and shows holdings, gains, costs and two VOO benchmarks.

**Architecture:** Plain files under one data folder are the only store. A pure-Python core (`src/portfolio/`) loads them, applies corrections, and calculates a `Snapshot` in memory. A FastAPI app renders that snapshot with Jinja, HTMX and uPlot, and writes corrections and manual rows back to CSV.

**Tech Stack:** Python 3.14, uv, FastAPI, Jinja2, uvicorn, pandas, pdfplumber, PyMuPDF, yfinance, pytest, httpx, ruff. HTMX 2 and uPlot are vendored as static files.

**Spec:** `docs/superpowers/specs/2026-12-21-portfolio-dashboard-design.md`

## Global Constraints

- Use `uv` for every Python command (`uv add`, `uv run pytest`). Never call `pip` or bare `python`.
- No npm, no frontend build step, and no CDN. The JS files live in `src/portfolio/web/static/vendor/`.
- No database. All state lives in files under `PORTFOLIO_DATA_DIR` (default `data/`).
- Personal data never goes into git. Tests use only `examples/` and the two made-up statements in `tests/fixtures/sarwa/` (built by `scripts/make_example_statement.py`). A test that needs local data is skipped when that data is absent.
- Write parser output once. Change `data/ledger/sarwa/<period>.json` only on an explicit re-parse.
- Report all values in USD. FX: AED to USD from the `AEDUSD=X` close. If that is missing, use the fixed rate 1/3.6725.
- Config defaults: `BENCHMARK="VOO"`, `TAX_RATE=0.30`, `FLAT_FEE=1.0`, `FEE_RATE=0.0025`, `FEE_FLAG_PCT=0.005`, `HOLDINGS_TOLERANCE=0.0001`.
- Each page renders in under 300 ms on the example data, after the first build.
- Comments explain why, not what. Write commit messages and docs in plain, short sentences.

## Review Focus

1. **A re-parse that changes a row.** Expected: the old correction shows as orphaned, it is not lost, and it is not applied to the wrong row. Test: Task 3 `test_reparse_orphans_changed_row`.
2. **A sell larger than the open lots** (bad parse or a missing buy). Expected: no crash. A flag "oversold" appears, and the position is clamped to 0. Test: Task 6 `test_oversell_flags_not_crash`.
3. **A withdrawal larger than the sale-cash and new-cash pools** in "same timing". Expected: the line sells VOO for the excess and does not go negative. Test: Task 8 `test_same_timing_withdrawal_exceeds_pools`.
4. **A symbol with no price on a date**, for example a weekend or a UAE holiday. Expected: the last close carries forward. Dividends and splits do not carry forward. Test: Task 5 `test_prices_ffill_close_not_events`.
5. **A malformed correction or manual-row form** (bad date, text in a number field). Expected: a 422 error with the field name, and nothing is written to disk. Test: Task 12 `test_bad_manual_row_rejected`.

---

## File Structure

```
src/portfolio/
  __init__.py
  config.py          Settings from env
  ingest/redact.py   PDF redaction (port of tools/0)
  ingest/sarwa.py    PDF -> per-period JSON (port of tools/1)
  ingest/rows.py     Sarwa JSON -> standard rows (port of tools/2)
  ledger.py          row IDs, manual rows, corrections, transaction map
  assets.py          asset metadata, prices, FX
  positions.py       FIFO lots, daily holdings, cash, value
  returns.py         XIRR, TWR, drawdown, volatility
  benchmark.py       same-cash and same-timing VOO lines
  costs.py           costs, efficiency, gap split
  checks.py          flags
  engine.py          build Snapshot, cache, invalidate
  web/app.py         routes
  web/templates/     base.html, overview.html, holdings.html, history.html,
                     costs.html, review.html, assets.html, partials/
  web/static/        app.css, charts.js, vendor/htmx.min.js, vendor/uPlot.*
scripts/migrate_legacy.py   one-off move of the old files into the new layout
examples/                   made-up data in the same layout as data/
tests/
Dockerfile, docker-compose.yml, README.md
```

The standard row (spec §8) has these columns: `id, Date, Type, Symbol, Quantity, Price, Amount, Trading Cost, Currency, Description, Exchange, Source, Account`. `Account` is `sarwa` or `intl` and is new. The derived columns are `action`, from the transaction map, and `origin`, which is `parsed`, `manual` or `added`.

---

### Task 1: Package skeleton, config, and the example data set

**Files:**
- Modify: `pyproject.toml`: add deps `fastapi`, `uvicorn[standard]`, `python-multipart`. Add dev deps `pytest`, `httpx`, `ruff`. Add `[tool.uv] package = true` and `[build-system]` (hatchling), with the package in `src/portfolio`.
- Create: `src/portfolio/__init__.py`, `src/portfolio/config.py`
- Create: `examples/` (layout from spec §9)
- Test: `tests/test_config.py`, `tests/conftest.py`

**Interfaces:**
- Produces: `Settings` (frozen dataclass), with the fields `data_dir: Path, benchmark: str, tax_rate: float, flat_fee: float, fee_rate: float, fee_flag_pct: float, holdings_tolerance: float, aed_usd_fixed: float = 1/3.6725`. Also `load_settings(env: Mapping[str,str] = os.environ) -> Settings`. The env names are `PORTFOLIO_DATA_DIR`, `PORTFOLIO_BENCHMARK` and so on, with the defaults from Global Constraints.
- Produces: the pytest fixture `example_settings` (in conftest). It copies `examples/` to `tmp_path` and returns `Settings` that point at the copy.

`examples/` holds the following, and no personal values:
- `ledger/manual.csv`:
  - Account `sarwa`: deposit 1500 USD on 2024-01-02. Buy 2 VOO at 400 (fee 2.00) on 2024-01-03. Buy 10 ACME at 20 (fee 1.00) on 2024-01-03. Sell 5 ACME at 30 (fee 1.00) on 2024-06-03. Dividend VOO 3.00 on 2024-03-28. Withdraw 100 on 2024-09-02.
  - Account `intl`: deposit 1000 AED on 2024-02-01. Buy 10 GULF at 5 AED (fee 0.10) on 2024-02-02.
- `ledger/corrections.csv`: header only.
- `ledger/transaction_map.json`: a copy of `data/transaction-log/transaction_map.json`, plus `"Dividends": income`, `"Div. Adj(NRA Withheld)": income`, `"Journal Entry(Cash)": ignore` and `"ReOrg CA": corporate_action`.
- `assets/assets.json`: VOO (listed, USD), ACME (manual, USD), GULF (manual, AED, ADX).
- `assets/prices/{VOO,ACME,GULF,AEDUSD=X}.csv`: daily business-day closes from 2024-01-02 to 2024-12-31. Use simple linear series, for example VOO 400 to 480 and ACME 20 to 26. Add a `Dividends` column (VOO 1.50 on 2024-03-28) and a `Splits` column.

VOO is `listed` here but has a manual price file. The price store (Task 5) prefers a manual file when one exists, so tests never touch the network.

- [ ] **Step 1:** Write `tests/test_config.py::test_defaults` (asserting `tax_rate == 0.30`, `fee_rate == 0.0025`, `data_dir == Path("data")`) and `::test_env_override` (with `PORTFOLIO_DATA_DIR=/x` giving `data_dir == Path("/x")`).
- [ ] **Step 2:** Run `uv run pytest tests/test_config.py -v`. Expected: FAIL (import error).
- [ ] **Step 3:** Implement `config.py`. Update `pyproject.toml`, then run `uv sync --group dev`.
- [ ] **Step 4:** Create `examples/` as above. Run `uv run pytest tests/test_config.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `git add pyproject.toml uv.lock src/portfolio examples tests && git commit -m "Add package skeleton, settings and example data"`.

### Task 2: Sarwa parser and redaction

**Files:**
- Create: `src/portfolio/ingest/__init__.py`, `ingest/sarwa.py`, `ingest/redact.py`, `ingest/rows.py`
- Test: `tests/test_ingest.py`

**Interfaces:**
- Produces: `parse_statement(pdf: Path) -> tuple[str, dict[str, list[dict]]]`. It returns the period (`"2023-February"`) and the tables (the keys are among `Holdings, Income, Fees, Transaction, Deposit & Withdrawals`). Port the logic from `tools/1-statement-to-json.py:12-104` with no change in behavior.
- Produces: `parse_new(statements_dir: Path, out_dir: Path, force: bool = False) -> list[str]`. It writes `out_dir/<period>.json` for each PDF whose output does not exist yet, or for every PDF when `force=True`. It returns the periods it wrote, and skips a PDF that has no period (logs a warning).
- Produces: `to_rows(period: str, tables: dict) -> list[dict]`. It returns standard rows without `id`, with `Account="sarwa"`, `Currency="USD"`, `Exchange="US Market"` and `Source="Sarwa Trade"`. It also returns `_table` and `_raw` (the original record) for ID hashing. Port the mappings and the clean-up rules from `tools/2-create-transaction-log.py:19-140`: drop the rows "Deposit to Alpaca Crypto" and symbol `219RGT073`, and derive a missing price as `|Amount|/|Quantity|`.
- Produces: `holdings_at(tables: dict) -> dict[str, float]` (symbol to quantity, from the `Holdings` table).
- Produces: `redact(src: Path, dst: Path, texts: list[str]) -> None`. Port from `tools/0-clean-statements.py`: blank the texts on page 1 and drop the last two pages.

- [ ] **Step 1:** Write `test_parse_example_statements`. For `tests/fixtures/sarwa/February2023.pdf`, the period is `"2023-February"` and `"Transaction"` is in the tables. For `tests/fixtures/sarwa/September2025.pdf`, the period is `"2025-September"` and `"Holdings"` is in the tables and not empty.
- [ ] **Step 2:** Write `test_parse_new_skips_existing`. Copy one PDF into `tmp/in`. The first call returns 1 period. The second call returns `[]`. With `force=True` it returns 1 again.
- [ ] **Step 3:** Write `test_rows_match_legacy_log`. Mark it `skipif(not Path("data/transaction-log/us_mkt_transactions.csv").exists())`. Build `to_rows` for all periods in `tools/raw-data/sarwa_trade.json`. Compare it with the legacy CSV, filtered to `Source == "Sarwa Trade"`: on `(Date, Type, Symbol, round(Quantity,6), round(Amount,2))` the multisets are equal.
- [ ] **Step 4:** Write `test_redact_removes_text`. Make a 3-page PDF with fitz, with "SECRET NAME" on page 1. After `redact`, page 1 text does not contain it, and the page count is 1.
- [ ] **Step 5:** Run `uv run pytest tests/test_ingest.py -v`. Expected: FAIL.
- [ ] **Step 6:** Implement the four functions.
- [ ] **Step 7:** Run `uv run pytest tests/test_ingest.py -v`. Expected: PASS. The legacy test runs on the server and passes.
- [ ] **Step 8:** Commit: `"Port Sarwa parser, row mapping and redaction into the package"`.

### Task 3: Ledger: row IDs, manual rows, corrections

**Files:**
- Create: `src/portfolio/ledger.py`
- Test: `tests/test_ledger.py`

**Interfaces:**
- Consumes: `Settings`, `to_rows`.
- Produces: `row_id(source: str, period: str, table: str, raw: dict) -> str`. This is the first 12 hex digits of the sha1 of `json.dumps([source, period, table, raw], sort_keys=True, default=str)`. Manual rows use `period="manual"`, `table="manual"`, and the row's own fields as `raw`, plus the line number. This keeps two identical manual rows distinct.
- Produces: `Correction(id, action: Literal["edit","ignore","add"], field: str, value: str, note: str, created: date)`.
- Produces: `Ledger(rows: pd.DataFrame, orphans: list[Correction], unknown_types: set[str])`. The rows are sorted by `Date` and then `id`, with the columns from File Structure.
- Produces: `load_ledger(s: Settings) -> Ledger`. It reads every `ledger/sarwa/*.json` through `to_rows`, plus `manual.csv`. It assigns IDs, applies the corrections in file order, and maps `action` from `transaction_map.json`. An unmapped type gets `action="unknown"`.
- Produces: `add_correction(s: Settings, c: Correction) -> None` and `add_manual_row(s: Settings, row: dict) -> str` (returns the id). Both validate first and then append. They raise `ValueError(field_name)` on bad input.
- Produces: `delete_correction(s: Settings, index: int) -> None`.

- [ ] **Step 1:** Write `test_row_id_stable` (the same input gives the same ID, and a change to one raw field changes the ID).
- [ ] **Step 2:** Write `test_edit_ignore_add`. On the example data, `edit` the ACME sell price to 31, `ignore` the dividend, and `add` a 50 USD deposit. Check that the loaded rows show the change, the dividend is gone, and there is a new row with `origin == "added"`.
- [ ] **Step 3:** Write `test_reparse_orphans_changed_row`. Write a fake `ledger/sarwa/2024-January.json` with one Transaction, and add an `edit` correction to its ID. Then rewrite the JSON with a different Quantity. Expect `len(ledger.orphans) == 1`, and the new row has no edit applied.
- [ ] **Step 4:** Write `test_unknown_type_flagged`. A manual row of type `"Mystery"` gives `"Mystery" in ledger.unknown_types`.
- [ ] **Step 5:** Run `uv run pytest tests/test_ledger.py -v`. Expected: FAIL. Implement. Expected: PASS.
- [ ] **Step 6:** Commit: `"Add ledger with stable row IDs and corrections"`.

### Task 4: Legacy migration script

**Files:**
- Create: `scripts/migrate_legacy.py`
- Test: run it by hand on the server (it reads local personal data)

**Interfaces:**
- Consumes: `parse_new`, `Settings`.
- Behavior, as a `main(data_dir: Path) -> None` that can run twice with no harm:
  1. Run `parse_new(data/statements/sarwa, data/ledger/sarwa)`.
  2. Write `data/ledger/manual.csv` from `tools/raw-data/IntlSecurities_transactions.csv` (Account `intl`), `crypto_transactions.csv` (Account `sarwa`) and `interim_transactions.csv` (Account `sarwa`). Skip the interim rows whose `(Date, Type, Symbol, Amount)` already appear in the parsed rows.
  3. Copy `data/transaction-log/transaction_map.json` to `data/ledger/`. Add the types listed in Task 1.
  4. Build `data/assets/assets.json` from `data/cache/metadata/metadata.json` and `data/manual-source/metadata/metadata.json`. Set `kind` to `manual` for the symbols in `manual-source`, and to `listed` for the rest.
  5. Copy `data/manual-source/prices/*.csv` to `data/assets/prices/`, and `data/cache/prices/*.csv` to the new `data/cache/prices/` (the same path, so this is a no-op).

- [ ] **Step 1:** Implement the script.
- [ ] **Step 2:** Run `uv run scripts/migrate_legacy.py`. Expected: it prints 32 periods parsed, and the counts of manual rows and assets.
- [ ] **Step 3:** Run `uv run python -c "from portfolio.config import load_settings; from portfolio.ledger import load_ledger; l=load_ledger(load_settings()); print(len(l.rows), l.unknown_types)"`. Expected: about 650 rows, and `set()`. If there are unknown types, add them to the map.
- [ ] **Step 4:** Run it a second time. Expected: the same counts, and `git status` shows no data files.
- [ ] **Step 5:** Commit the script: `"Add one-off migration from the legacy layout"`.

### Task 5: Assets, prices and FX

**Files:**
- Create: `src/portfolio/assets.py`
- Test: `tests/test_assets.py`

**Interfaces:**
- Produces: `Asset(symbol, name, kind: Literal["listed","manual","property"], currency, exchange, sector, country, expense_ratio: float | None)`.
- Produces: `load_assets(s) -> dict[str, Asset]` and `save_asset(s, a: Asset) -> None`.
- Produces: `price_history(s, symbol: str, start: date, end: date) -> pd.DataFrame`. The index holds the calendar days. The columns are `Close` (forward-filled), `Dividends` (0 where missing) and `Splits` (0 where missing). It uses `assets/prices/<symbol>.csv` when present, and otherwise `cache/prices/<symbol>.csv`.
- Produces: `refresh_prices(s, symbols: list[str]) -> list[str]`. It calls yfinance for the listed symbols that have no manual file, updates the cache, and returns the failures.
- Produces: `fx_to_usd(s, currency: str, index: pd.DatetimeIndex) -> pd.Series`. It returns 1.0 for USD. For AED it uses `AEDUSD=X`, and the fixed rate where data is missing.
- Produces: `add_manual_prices(s, symbol: str, csv_bytes: bytes) -> int` (the number of rows merged).

- [ ] **Step 1:** Write `test_prices_ffill_close_not_events`. On a Saturday, `Close` equals Friday's close. The VOO dividend appears only on 2024-03-28.
- [ ] **Step 2:** Write `test_fx_aed_fallback`. Delete `AEDUSD=X.csv`. `fx_to_usd("AED", …)` is all `1/3.6725`.
- [ ] **Step 3:** Write `test_manual_file_wins`. When a cache file for VOO has different closes, the manual file values still come back.
- [ ] **Step 4:** Run, implement, run. Expected: PASS. Commit: `"Add assets, price store and FX"`.

### Task 6: Positions: FIFO lots, holdings, cash, value

**Files:**
- Create: `src/portfolio/positions.py`
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: `Ledger.rows`, `price_history`, `fx_to_usd`.
- Produces: `Lot(symbol, account, open_date, qty, cost_usd, close_date: date | None, proceeds_usd: float | None)`. Realized gain = `proceeds_usd - cost_usd` (fees included on both sides).
- Produces: `build_lots(rows: pd.DataFrame, fx) -> tuple[list[Lot], list[str]]`. It returns the lots, plus warnings such as `"oversold ACME 2024-06-03"`. Split rows (`action == "corporate_action"`, `Type == "Stock Split"`) scale the quantity of open lots and keep their cost. They do not open a new lot.
- Produces: `Positions(holdings: pd.DataFrame  # day x symbol qty; cash: pd.DataFrame  # day x account, USD; value: pd.Series  # total USD incl. cash; by_symbol_value: pd.DataFrame; external_flows: pd.Series  # +deposit/-withdrawal USD by day; income: pd.Series  # net USD by day)`.
- Produces: `build_positions(s, rows, lots, assets) -> Positions`. Price splits are handled by using split-adjusted closes. Bring the quantities to the same basis by applying future splits backward (spec §15).

- [ ] **Step 1:** Write `test_fifo_realized_example`. On the example data, the ACME sell of 5 realizes `(5*30 - 1.00) - (5*20 + 0.50)`. The open fee share is `1.00 * 5/10`, so the result is 48.50.
- [ ] **Step 2:** Write `test_cash_counts_in_value`. On 2024-01-02 the value is 1500.00, from cash only.
- [ ] **Step 3:** Write `test_split_not_double_counted`. Add a 2:1 split row for ACME, with a price file that is already adjusted for the split. The value just before and just after the split stays the same.
- [ ] **Step 4:** Write `test_oversell_flags_not_crash`. Change the sell to 15 shares through a correction. Expect a warning that contains "oversold", and the ACME quantity becomes 0.
- [ ] **Step 5:** Run, implement, run. Expected: PASS. Commit: `"Add FIFO lots, holdings, cash and value"`.

### Task 7: Returns

**Files:**
- Create: `src/portfolio/returns.py`
- Test: `tests/test_returns.py`

**Interfaces:**
- Produces: `xirr(flows: pd.Series) -> float`. The flows are signed, indexed by date, and the investor's view is used: a deposit is negative, and the end value is positive. Use the Newton method with a bisection fallback. Do not add pyxirr.
- Produces: `twr(value: pd.Series, flows: pd.Series) -> float`. It uses daily sub-periods: `r_t = (V_t - F_t) / V_{t-1} - 1`, where `F_t` is the external flow on day t.
- Produces: `yearly(value, flows) -> pd.DataFrame` (the columns are `twr` and `xirr`, one row per calendar year).
- Produces: `max_drawdown(value) -> float` and `volatility(value, flows) -> float` (yearly, √252).

- [ ] **Step 1:** Write the tests. `xirr({2023-01-01: -1000, 2024-01-01: 1100}) ≈ 0.10` (to 1e-4). A TWR with a mid-period deposit and no price move gives `0.0`. The drawdown of `[100,120,90,130]` is `-0.25`.
- [ ] **Step 2:** Run, implement, run. Expected: PASS. Commit: `"Add XIRR, TWR, drawdown and volatility"`.

### Task 8: Benchmarks

**Files:**
- Create: `src/portfolio/benchmark.py`
- Test: `tests/test_benchmark.py`

**Interfaces:**
- Consumes: `Settings`, `Ledger.rows` (with USD amounts from `positions`), and the VOO `price_history`.
- Produces: `fee(s, amount: float) -> float`, which is `max(s.flat_fee, s.fee_rate * amount)`.
- Produces: `BenchLine(value: pd.Series, shares: pd.Series, cash: pd.Series, fees: float, tax: float, pools: pd.DataFrame | None)`.
- Produces: `same_cash(s, events, voo) -> BenchLine` and `same_timing(s, events, voo) -> BenchLine`. `events` is a DataFrame with the columns `Date, kind ∈ {deposit, withdrawal, buy, sell, income}, usd`.
- Rules (spec §6), applied to both lines:
  - Dividends are paid as `shares * dividend * (1 - tax_rate)` into the benchmark cash.
  - A withdrawal is paid from that cash first, and then VOO is sold for `cash_needed` (gross so that net of fee covers it).
  - Fractional shares are allowed.
- Rules for `same_timing` only: the pools `new_cash` and `sale_cash` follow spec §6, steps 1 to 5. If a withdrawal is larger than both pools, sell VOO for the rest as well.

- [ ] **Step 1:** Write `test_fee_schedule`: `fee(100) == 1.0` and `fee(1000) == 2.5`.
- [ ] **Step 2:** Write `test_same_cash_buys_on_deposit`. One 1000 deposit at VOO 400 gives `(1000 - 2.5)/400` shares on that day.
- [ ] **Step 3:** Write `test_same_timing_reallocation_no_trade`. Deposit 1000, buy 800, sell 300, buy 300. VOO is bought once, for 800, and never sold.
- [ ] **Step 4:** Write `test_same_timing_withdrawal_from_sale_cash_sells_voo`. Deposit 1000, buy 1000, sell 200, withdraw 200. VOO is sold for about 200.
- [ ] **Step 5:** Write `test_same_timing_idle_withdrawal_no_sell`. Deposit 1000, buy 600, withdraw 400. VOO is never sold.
- [ ] **Step 6:** Write `test_same_timing_withdrawal_exceeds_pools`. Deposit 1000, buy 1000, withdraw 500. VOO is sold for about 500, and the shares stay at or above 0.
- [ ] **Step 7:** Run, implement, run. Expected: PASS. Commit: `"Add same-cash and same-timing VOO benchmarks"`.

### Task 9: Costs, efficiency, gap split, and checks

**Files:**
- Create: `src/portfolio/costs.py`, `src/portfolio/checks.py`
- Test: `tests/test_costs.py`, `tests/test_checks.py`

**Interfaces:**
- Produces: `CostReport(by_type: pd.DataFrame  # year x {commission, dividend_tax, expense_ratio_est, fx_spread}; pct_of_capital: float; trade_fees: pd.DataFrame  # id, date, symbol, size_usd, fee_usd, fee_pct, flagged; idle_cash_pct: float; idle_cash_cost: float; turnover: pd.Series  # by year; top5_weight: float; by_sector: pd.Series; by_country: pd.Series)`.
- Produces: `cost_report(s, rows, positions, assets) -> CostReport`. Estimate dividend tax as `net / (1 - tax_rate) * tax_rate` for income rows. The `fx_spread` value comes from manual rows of `Type == "FX Spread"`.
- Produces: `gap_split(portfolio_value, same_cash, same_timing, cost_report) -> dict[str, float]`. The keys are `stock_choice`, `idle_cash`, `costs`, `fx` and `total` (spec §5). The parts must add up to `total` within $0.01. Put the rest into `fx`.
- Produces: `Flag(kind: Literal["unknown_type","no_price","duplicate","holdings_mismatch","high_fee","orphan","oversold"], row_id: str | None, message: str)`.
- Produces: `run_checks(s, ledger, positions_warnings, statements: dict[str, dict], prices_missing: list[str], cost_report) -> list[Flag]`. Here `statements` maps each period to its tables.
  - `holdings_mismatch`: compare `holdings_at(tables)` at the last day of the period with the ledger holdings for account `sarwa`, with `|diff| > holdings_tolerance`.
  - `duplicate`: two rows with the same `(Date, Type, Symbol, Quantity, Amount, Account)` from different sources.

- [ ] **Step 1:** Write `test_fee_flag_threshold`. On the example data, the ACME buy fee of 1.00 on 200.00 (0.5%) is not flagged, because the limit is "above". A changed fee of 1.01 is flagged.
- [ ] **Step 2:** Write `test_gap_parts_sum_to_total`.
- [ ] **Step 3:** Write `test_holdings_mismatch`. A fake statement with Holdings ACME 6 against a ledger with 5 raises one flag. With ACME 5.00005 it raises none.
- [ ] **Step 4:** Write `test_duplicate_detected`. Add the same deposit as a manual row and as an `add` correction. Expect one `duplicate` flag.
- [ ] **Step 5:** Run, implement, run. Expected: PASS. Commit: `"Add cost, efficiency and data checks"`.

### Task 10: Engine and snapshot cache

**Files:**
- Create: `src/portfolio/engine.py`
- Test: `tests/test_engine.py`

**Interfaces:**
- Produces: `Snapshot(built_at, ledger, assets, lots, positions, returns: dict, same_cash: BenchLine, same_timing: BenchLine, costs: CostReport, gap: dict, flags: list[Flag], holdings_table: pd.DataFrame)`. The `holdings_table` has one row per open position, with the columns from spec §7 Holdings, plus `voo_value_same_money`.
- Produces: `get_snapshot(s) -> Snapshot`. It is cached per `data_dir`, and rebuilt when `invalidate(s)` is called or when the max mtime of the files under the data folder changes.
- Produces: `invalidate(s) -> None`.
- Produces: `to_events(rows, fx) -> pd.DataFrame` (the input of Task 8). Map `cash_flow` rows to `deposit` (Amount > 0) or `withdrawal`. Map `trade` rows to `buy` (Quantity > 0) or `sell`, including `Merger/Acquisition` proceeds (spec §15). Map `income` rows to `income`. Leave out `ignore` and `corporate_action` rows. `usd` is always positive.
- Test: `test_to_events_merger_is_sell`. A Merger/Acquisition row with negative quantity and a positive Amount becomes one `sell` event.

- [ ] **Step 1:** Write `test_snapshot_examples`. It has 3 open positions and no flags, and `returns["xirr"]` is finite.
- [ ] **Step 2:** Write `test_cache_and_invalidate`. Two calls return the same object. After `add_manual_row`, a new object comes back.
- [ ] **Step 3:** Run, implement, run. Expected: PASS. Commit: `"Add engine with cached snapshot"`.

### Task 11: Web app: layout and the read-only pages

**Files:**
- Create: `src/portfolio/web/app.py`, `web/templates/{base,overview,holdings,history,costs}.html`, `web/static/app.css`, `web/static/charts.js`, `web/static/vendor/{htmx.min.js,uPlot.iife.min.js,uPlot.min.css}`
- Test: `tests/test_web.py`

**Interfaces:**
- Produces: `create_app(s: Settings | None = None) -> FastAPI` and the module-level `app` for uvicorn.
- Routes: `GET /` (Overview), `GET /holdings`, `GET /holdings/{symbol}` (lots and rows), `GET /history`, `GET /costs`, `GET /api/series/{name}` (JSON for uPlot; `name ∈ {value, drawdown}`), and `POST /prices/refresh`.
- Style: follow textcast. Use CSS variables `--serif`, `--sans` and `--mono`, light and dark modes through `prefers-color-scheme`, and one column with a max width of about 72rem. Use tabular numbers, and show negative numbers in parentheses.
- Download HTMX 2.x and uPlot 1.6.x once, with `curl` from their release pages, and commit them. Record the versions in a comment at the top of `charts.js`.

- [ ] **Step 1:** Write `test_pages_render`. Each GET returns 200, and `/` contains "Total value" and "VOO".
- [ ] **Step 2:** Write `test_render_fast`. After one warm-up call, each page takes under 0.3 s with `TestClient`.
- [ ] **Step 3:** Run, implement, run. Expected: PASS.
- [ ] **Step 4:** Run `uv run uvicorn portfolio.web.app:app --port 8010` with `PORTFOLIO_DATA_DIR=examples`. Open each page, check the charts by eye in light and dark mode, and stop the server.
- [ ] **Step 5:** Commit: `"Add web app with overview, holdings, history and costs"`.

### Task 12: Review page: ingest, flags, corrections, manual rows

**Files:**
- Create: `web/templates/review.html`, `web/templates/partials/{flag_row,row_edit,manual_form}.html`
- Modify: `src/portfolio/web/app.py`
- Test: `tests/test_review.py`

**Interfaces:**
- Routes:
  - `GET /review`: the flags, the orphans, the corrections list, the manual form, and the rows table, filterable by period.
  - `POST /review/upload`: a multipart PDF. Save it to `statements/sarwa/`, then run `parse_new`.
  - `POST /review/parse` (form `force: bool`).
  - `POST /review/corrections` (form fields of `Correction`).
  - `POST /review/corrections/{index}/delete`.
  - `POST /review/manual` (form fields of the standard row).
  - Each `POST` calls `invalidate` and returns the HTMX partial.
- Validation errors return 422 with the field name, and write nothing.

- [ ] **Step 1:** Write `test_upload_and_parse`. Upload `tests/fixtures/sarwa/February2023.pdf`. Expect `ledger/sarwa/2023-February.json` to exist and the response to list that period.
- [ ] **Step 2:** Write `test_edit_via_form`. POST an `edit` for the ACME sell price. Then `GET /holdings/ACME` shows the new price.
- [ ] **Step 3:** Write `test_bad_manual_row_rejected`. POST Date "2024-13-40" and Quantity "abc". Expect 422 with "Date" in the body, and `manual.csv` unchanged, byte for byte.
- [ ] **Step 4:** Run, implement, run. Expected: PASS. Commit: `"Add review page with ingest, corrections and manual rows"`.

### Task 13: Assets page and the daily price refresh

**Files:**
- Create: `web/templates/assets.html`
- Modify: `src/portfolio/web/app.py`
- Test: `tests/test_assets_page.py`

**Interfaces:**
- Routes: `GET /assets`, `POST /assets/{symbol}` (edit the fields), and `POST /assets/{symbol}/prices` (a CSV upload with the columns `Date, Close[, Dividends, Splits]`).
- Daily refresh: on startup, a lifespan task runs `refresh_prices` once and then every 24 h. Use `asyncio.to_thread`, and log failures. Make it optional with `PORTFOLIO_REFRESH=0`, and turn it off in tests.

- [ ] **Step 1:** Write `test_edit_asset_sector`. A POST of sector "Tech" for ACME is saved to `assets.json` and shows on `/assets`.
- [ ] **Step 2:** Write `test_upload_manual_prices`. Upload 3 rows for GULF. The count is merged, and the snapshot value changes.
- [ ] **Step 3:** Run, implement, run. Expected: PASS. Commit: `"Add assets page and daily price refresh"`.

### Task 14: Deploy, docs, and removal of the old code

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `.dockerignore`
- Modify: `README.md` (rewrite), `.gitignore`
- Delete: `config.py`, `src/{benchmark,config,data_ingestion,market_data,portfolio,symbols,transaction_processor,__init__}.py`, `tools/0-*.py … tools/4-*.py`, `tools/2a-*.py`, `tools/quarto_sync.py` (only if no Quarto file uses it; check with `grep -rn quarto_sync`), `To-Dos.md`, `data/__init__.py`, `tools/raw-data/__init__.py`
- Modify outside this repo: `/home/ubuntu/Developer/home/deploy/Caddyfile` and `deploy/docker-compose.yml`. Ask the owner before you change these files.

**Interfaces:**
- Container: the image is `python:3.14-slim` with uv. It runs `uv run uvicorn portfolio.web.app:app --host 0.0.0.0 --port 8000`, as the user `${PORTFOLIO_UID}:${PORTFOLIO_GID}`. `./data` is bind-mounted at `/app/data`. The container joins the external network that Caddy uses (find its name in `home/deploy/docker-compose.yml`). The container name is `portfolio-app`. No port is published on the host.
- Caddy, tailnet only: add a site block for the server's Tailscale name (`oracle.<tailnet>.ts.net`; get the exact name with `tailscale status --json | jq -r .Self.DNSName`). Caddy gets the certificate from tailscaled, so mount `/var/run/tailscale/tailscaled.sock` into the Caddy container. Add `@outside not remote_ip 100.64.0.0/10` with `respond @outside 403` as a second guard, and `reverse_proxy portfolio-app:8000`.
- README: what the app is, how to run it on `examples/` (`PORTFOLIO_DATA_DIR=examples uv run uvicorn …`), the data layout, how to add a statement, and how to run it in Docker. Show no personal values.

- [ ] **Step 1:** Delete the old files. Run `uv run pytest` and `uv run ruff check src tests`. Expected: all pass, and no imports of the deleted modules remain.
- [ ] **Step 2:** Run `docker compose up -d --build`, then `docker compose exec portfolio-app curl -s localhost:8000/ | grep -c "Total value"`. Expected: `1`.
- [ ] **Step 3:** Show the owner the Caddy diff. After approval, apply it, run `docker compose restart caddy` in `home/deploy`, and fetch the page from a tailnet device: 200. From outside the tailnet, the name does not resolve or the request returns 403.
- [ ] **Step 4:** In the README, add a section "Later: a custom domain (portfolio.abdullah.run)". Write it as instructions only, and do not apply them now:
  1. Add a DNS A record `portfolio.abdullah.run → 100.107.165.88`, the server's tailnet IP. Only tailnet devices can reach that address, so the name stays private.
  2. Let's Encrypt cannot reach a tailnet IP, so the HTTP challenge fails. Use the DNS challenge instead: build Caddy with the DNS plugin for the domain's DNS provider (`xcaddy build --with github.com/caddy-dns/<provider>`), and give it an API token through the environment.
  3. Add a site block `portfolio.abdullah.run { tls { dns <provider> {env.DNS_API_TOKEN} } @outside not remote_ip 100.64.0.0/10; respond @outside 403; reverse_proxy portfolio-app:8000 }`.
  4. Keep the `ts.net` block until the new name works from each device, then remove the old block.
- [ ] **Step 5:** Commit: `"Add Docker deploy, rewrite README, remove legacy code"`.

---

## Spec coverage check

| Spec section | Task |
|---|---|
| §2 pages | 11, 12, 13 |
| §2 ingestion, §8 flow and row identity | 2, 3, 12 |
| §2 corrections apart from parser output | 3 |
| §2 manual form | 3, 12 |
| §5 return measures | 7, 10 |
| §5 gain measures | 6, 10 |
| §5 gap to VOO | 9 |
| §5 cost and efficiency | 9 |
| §6 benchmarks | 8 |
| §8 flags | 9 |
| §9 data layout, examples | 1, 4 |
| §10 architecture | 1 to 11 |
| §11 deployment | 14 |
| §12 repo hygiene | done before this plan; README and old code in 14 |
| §13 tests | each task |
| §15 calls (cash, merger, splits, UAE) | 6, 8 |
