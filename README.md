# FX Rate Lookup Agent

A Claude-powered agent that automatically fetches historical exchange rates and applies them to Bosch invoice charges, eliminating the highest-risk manual step in the Bosch invoicing workflow.

## Problem (Project Umbra)

For every Bosch shipment with foreign-currency charges, operators must:
1. Go to Oanda manually
2. Enter the currency pair
3. Select the pickup date
4. Copy the rate
5. Manually compute each charge conversion

This is the highest-risk manual step — using the wrong date or a stale rate creates invoice disputes.

## What it does

1. **Load manifest** — identifies all shipments needing FX lookups, grouped by currency pair + date
2. **Fetch rates** — pulls historical rates from frankfurter.app (ECB data, same source as Oanda) for each unique pair+date combination — minimizing API calls
3. **Weekend adjustment** — automatically shifts weekend pickup dates to the nearest prior weekday (ECB doesn't publish on weekends)
4. **Apply rates** — converts all foreign-currency charges to USD for every shipment
5. **Export report** — writes a full charge-level CSV and a resolved JSON file

## Currencies supported

EUR, JPY, CNY, MXN, CAD, INR, GBP, AUD, CHF → USD (and any pair supported by ECB/frankfurter.app)

## Requirements

```
pip install anthropic
```

No API key needed for FX data — uses the free frankfurter.app ECB data mirror.
AWS credentials with Bedrock access, or set `ANTHROPIC_API_KEY`.

## Usage

```bash
# Generate mock data + run agent
python3 run.py

# Generate mock data only
python3 run.py --mock

# Run agent only (data must exist)
python3 run.py --agent
```

## Output

- `output/fx_resolved_shipments.json` — all shipments with applied rates and USD amounts
- `output/fx_rate_report.csv` — charge-level detail: foreign amount, rate, source, USD amount

## Project structure

```
agent.py      — Claude tool-use agent loop
tools.py      — load_manifest, lookup_fx_rate, apply_fx_rates, save_results, export_fx_report
mock_data.py  — generates 10 fake Bosch shipments across 6 currency pairs
run.py        — entry point
```
