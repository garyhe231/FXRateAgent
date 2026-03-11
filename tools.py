"""
Tools for the FX Rate Lookup Agent.

Tool catalogue:
  load_manifest         - load shipments that need FX rate lookups
  lookup_fx_rate        - fetch historical FX rate for a currency pair on a specific date
  apply_fx_rates        - apply looked-up rates to all charges for a shipment
  save_results          - persist updated shipments with USD amounts
  export_fx_report      - write CSV report of all FX lookups and converted amounts
"""

import csv
import json
import time
import urllib.request
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

DATA_DIR   = Path("data")
OUTPUT_DIR = Path("output")

# Cache to avoid redundant lookups for the same pair+date
_FX_CACHE: dict = {}


# ── FX rate sources ──────────────────────────────────────────────────────────

def _fetch_from_frankfurter(base: str, quote: str, lookup_date: str) -> Optional[float]:
    """
    Fetch historical rate from frankfurter.app (free, no API key required).
    This is a public ECB data mirror — the same source operators use via Oanda.
    """
    url = f"https://api.frankfurter.app/{lookup_date}?from={base}&to={quote}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "FXRateAgent/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read())
            rate = data.get("rates", {}).get(quote)
            if rate:
                return round(float(rate), 6)
    except Exception:
        pass
    return None


def _fetch_latest_from_frankfurter(base: str, quote: str) -> Optional[float]:
    """Fetch the latest available rate as a fallback."""
    url = f"https://api.frankfurter.app/latest?from={base}&to={quote}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "FXRateAgent/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read())
            rate = data.get("rates", {}).get(quote)
            if rate:
                return round(float(rate), 6)
    except Exception:
        pass
    return None


def _mock_rate(base: str, quote: str) -> float:
    """
    Deterministic mock rates for offline testing.
    Based on approximate real-world rates.
    """
    mock_rates = {
        ("EUR", "USD"): 1.0850,
        ("JPY", "USD"): 0.006623,
        ("CNY", "USD"): 0.13780,
        ("MXN", "USD"): 0.04912,
        ("CAD", "USD"): 0.73450,
        ("INR", "USD"): 0.01195,
        ("GBP", "USD"): 1.2640,
        ("AUD", "USD"): 0.6320,
        ("CHF", "USD"): 1.1240,
    }
    key = (base.upper(), quote.upper())
    if key in mock_rates:
        return mock_rates[key]
    # Try reverse
    rev = (quote.upper(), base.upper())
    if rev in mock_rates:
        return round(1.0 / mock_rates[rev], 6)
    return 1.0


# ── helpers ──────────────────────────────────────────────────────────────────

def _load_manifest_data() -> dict:
    path = DATA_DIR / "manifest.json"
    if not path.exists():
        raise FileNotFoundError("data/manifest.json not found — run mock_data.py first")
    return json.loads(path.read_text())


def _save_manifest_data(manifest: dict):
    path = DATA_DIR / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2))


def _nearest_weekday(date_str: str) -> str:
    """Return nearest weekday (Mon–Fri) — FX markets are closed on weekends."""
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    if d.weekday() == 5:   # Saturday → Friday
        d -= timedelta(days=1)
    elif d.weekday() == 6: # Sunday → Friday
        d -= timedelta(days=2)
    return d.strftime("%Y-%m-%d")


# ── tools ────────────────────────────────────────────────────────────────────

def load_manifest() -> dict:
    """Load manifest and return summary of shipments needing FX lookups."""
    manifest = _load_manifest_data()
    pending = [s for s in manifest["shipments"] if s["fx_rate"] is None]
    done    = [s for s in manifest["shipments"] if s["fx_rate"] is not None]
    return {
        "ok": True,
        "shipment_count": manifest["shipment_count"],
        "pending_fx_lookups": len(pending),
        "already_resolved": len(done),
        "currency_pairs_needed": manifest.get("currency_pairs_needed", {}),
        "shipments": [
            {
                "flex_id": s["flex_id"],
                "currency_pair": s["currency_pair"],
                "fx_lookup_date": s["fx_lookup_date"],
                "total_foreign": s["total_foreign"],
                "fx_rate": s["fx_rate"],
            }
            for s in pending
        ],
    }


def lookup_fx_rate(base_currency: str, quote_currency: str, lookup_date: str) -> dict:
    """
    Look up the historical FX rate for a currency pair on a given date.
    Tries frankfurter.app (ECB data, same source as Oanda) first.
    Falls back to latest rate, then to mock rates for offline testing.
    """
    base  = base_currency.upper()
    quote = quote_currency.upper()

    if base == quote:
        return {"ok": True, "base": base, "quote": quote,
                "date": lookup_date, "rate": 1.0, "source": "identity"}

    # Adjust to nearest weekday
    effective_date = _nearest_weekday(lookup_date)

    cache_key = (base, quote, effective_date)
    if cache_key in _FX_CACHE:
        cached = _FX_CACHE[cache_key]
        return {**cached, "source": cached["source"] + " (cached)"}

    # Try historical rate from frankfurter.app
    rate = _fetch_from_frankfurter(base, quote, effective_date)
    source = "frankfurter.app (ECB)"

    # Fallback: latest rate
    if rate is None:
        rate = _fetch_latest_from_frankfurter(base, quote)
        source = "frankfurter.app/latest (ECB)"

    # Fallback: mock
    if rate is None:
        rate = _mock_rate(base, quote)
        source = "mock (offline fallback)"

    result = {
        "ok": True,
        "base": base,
        "quote": quote,
        "requested_date": lookup_date,
        "effective_date": effective_date,
        "rate": rate,
        "source": source,
        "note": f"1 {base} = {rate} {quote}",
    }
    _FX_CACHE[cache_key] = result
    return result


def apply_fx_rates(flex_id: str, fx_rate: float, fx_source: str, effective_date: str) -> dict:
    """
    Apply a looked-up FX rate to all foreign-currency charges for a shipment.
    Updates the manifest in place with USD amounts.
    """
    manifest = _load_manifest_data()
    shipment = next((s for s in manifest["shipments"] if s["flex_id"] == flex_id), None)
    if not shipment:
        return {"ok": False, "error": f"Shipment not found: {flex_id}"}

    base  = shipment["base_currency"]
    quote = shipment["quote_currency"]

    converted_charges = []
    total_usd = 0.0
    for charge in shipment["charges"]:
        amount_usd = round(charge["amount_foreign"] * fx_rate, 2)
        converted_charges.append({
            **charge,
            "amount_usd": amount_usd,
        })
        total_usd += amount_usd

    shipment["charges"]        = converted_charges
    shipment["total_usd"]      = round(total_usd, 2)
    shipment["fx_rate"]        = fx_rate
    shipment["fx_source"]      = fx_source
    shipment["fx_lookup_date"] = effective_date

    _save_manifest_data(manifest)

    return {
        "ok": True,
        "flex_id": flex_id,
        "base_currency": base,
        "quote_currency": quote,
        "fx_rate": fx_rate,
        "fx_source": fx_source,
        "total_foreign": shipment["total_foreign"],
        "total_usd": round(total_usd, 2),
        "charges_converted": len(converted_charges),
    }


def save_results() -> dict:
    """Persist final state and return a summary of all completed FX lookups."""
    manifest = _load_manifest_data()
    done    = [s for s in manifest["shipments"] if s["fx_rate"] is not None]
    pending = [s for s in manifest["shipments"] if s["fx_rate"] is None]

    OUTPUT_DIR.mkdir(exist_ok=True)
    out_path = OUTPUT_DIR / "fx_resolved_shipments.json"
    out_path.write_text(json.dumps(done, indent=2))

    return {
        "ok": True,
        "resolved": len(done),
        "pending": len(pending),
        "output_file": str(out_path),
        "pending_flex_ids": [s["flex_id"] for s in pending],
    }


def export_fx_report() -> dict:
    """Export a full CSV report of FX lookups and converted charge amounts."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    manifest = _load_manifest_data()

    rows = []
    for s in manifest["shipments"]:
        for charge in s["charges"]:
            rows.append({
                "flex_id":         s["flex_id"],
                "invoice_number":  s["invoice_number"],
                "pickup_date":     s["pickup_date"],
                "currency_pair":   s["currency_pair"],
                "fx_rate":         s.get("fx_rate", ""),
                "fx_source":       s.get("fx_source", ""),
                "charge_desc":     charge["description"],
                "amount_foreign":  charge["amount_foreign"],
                "currency":        charge["currency"],
                "amount_usd":      charge.get("amount_usd", ""),
            })

    csv_path = OUTPUT_DIR / "fx_rate_report.csv"
    fieldnames = ["flex_id", "invoice_number", "pickup_date", "currency_pair",
                  "fx_rate", "fx_source", "charge_desc",
                  "amount_foreign", "currency", "amount_usd"]
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    # Summary by currency pair
    pair_totals = {}
    for s in manifest["shipments"]:
        if s["fx_rate"] is None:
            continue
        pair = s["currency_pair"]
        pair_totals.setdefault(pair, {"count": 0, "total_foreign": 0.0, "total_usd": 0.0})
        pair_totals[pair]["count"] += 1
        pair_totals[pair]["total_foreign"] += s["total_foreign"]
        pair_totals[pair]["total_usd"] += s.get("total_usd") or 0.0

    return {
        "ok": True,
        "csv_path": str(csv_path),
        "total_rows": len(rows),
        "by_currency_pair": {
            k: {
                "shipments": v["count"],
                "total_foreign": round(v["total_foreign"], 2),
                "total_usd": round(v["total_usd"], 2),
            }
            for k, v in pair_totals.items()
        },
    }
