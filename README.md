# FX Rate Lookup Agent

A Claude AI agent that automatically fetches historical exchange rates for Bosch invoice charges and converts all foreign-currency amounts to USD, replacing the manual Oanda lookup process.

Part of the [Project Umbra](https://github.com/garyhe231/UmbraDashboard) freight automation suite.

---

## The Problem

Bosch invoices contain charges in multiple currencies (EUR, JPY, CNY, etc.) that must be converted to USD using the ECB rate on the shipment's pickup date. Operators look these up manually in Oanda one-by-one — entering the currency pair, selecting the date, copying the rate, and manually computing each charge conversion. This is the highest-risk manual step in the Bosch workflow: using the wrong date or a stale rate creates invoice disputes.

---

## What It Does

Five tools run in sequence:

| Step | Tool | Output |
|---|---|---|
| 1 | `load_manifest` | Shipments with pending FX lookups, currency pairs needed, pickup dates |
| 2 | `lookup_fx_rate` | Historical rate for a currency pair on a specific date (with in-memory caching) |
| 3 | `apply_fx_rates` | Applies the looked-up rate to all charges for a shipment, writes USD totals back to manifest |
| 4 | `save_results` | Persists completed shipments to `output/fx_resolved_shipments.json` |
| 5 | `export_fx_report` | Writes full per-charge CSV report with rates, sources, and USD amounts |

---

## Rate Source

Rates are fetched from **[frankfurter.app](https://frankfurter.app)** — a free, public ECB data mirror. This is the same underlying data source that Oanda uses.

Lookup priority for each pair + date:
1. Historical rate for the exact pickup date (`/YYYY-MM-DD?from=X&to=Y`)
2. Latest available rate as fallback (`/latest?from=X&to=Y`)
3. Deterministic mock rates for offline testing

---

## Weekend Handling

FX markets are closed on weekends. Pickup dates that fall on Saturday shift to the prior Friday; Sunday shifts to the prior Friday. This matches the ECB/Oanda convention.

---

## Caching

Rates are cached in-memory by `(base, quote, effective_date)`. If the same currency pair and date appears on multiple shipments in a batch, the API is called only once.

---

## Supported Currencies

EUR, JPY, CNY, MXN, CAD, INR, GBP, AUD, CHF → USD, plus any pair supported by the ECB/frankfurter.app.

---

## Output Files

```
output/
├── fx_rate_report.csv              # Per-charge breakdown with rates, sources, and USD amounts
└── fx_resolved_shipments.json      # Structured shipment data with all FX fields resolved
```

### `fx_rate_report.csv` columns
`flex_id`, `invoice_number`, `pickup_date`, `currency_pair`, `fx_rate`, `fx_source`, `charge_desc`, `amount_foreign`, `currency`, `amount_usd`

---

## Usage

### Requirements

```bash
pip3 install anthropic
```

No additional dependencies — uses Python's built-in `urllib` for HTTP requests. No API key needed for FX data.

### Run (generate mock data + run agent)

```bash
python3 run.py
```

### Other modes

```bash
python3 run.py --mock    # generate mock shipments with foreign charges only
python3 run.py --agent   # run agent only (data/manifest.json must exist)
```

---

## Mock Data

`mock_data.py` generates `data/manifest.json` with ~10 Bosch shipments, each with multiple charge lines in currencies including EUR, JPY, CNY, MXN, CAD, INR. FX rates start as `null` and are resolved by the agent.

---

## Project Structure

```
FXRateAgent/
├── agent.py        # Claude tool-use loop (Anthropic SDK / AWS Bedrock)
├── tools.py        # 5 tool implementations + frankfurter.app integration
├── mock_data.py    # Generates data/manifest.json with multi-currency charges
└── run.py          # Entry point with --mock / --agent flags
```

---

## Auth

Uses AWS Bedrock by default (no API key needed if AWS credentials are configured). Set `ANTHROPIC_API_KEY` to use the Anthropic API directly instead.

---

## Dashboard

This agent is integrated into the [Project Umbra Dashboard](https://github.com/garyhe231/UmbraDashboard). The dashboard reads `output/fx_rate_report.csv` and shows shipment count, charge line count, unique rates fetched, total USD converted, and a breakdown by currency pair.
