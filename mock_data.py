"""
Generate mock Bosch shipment data requiring FX rate lookups.
Each shipment has a pickup_date and charges in EUR that need
to be converted to USD at the rate on that specific date.
"""

import json
import random
from pathlib import Path
from datetime import date, timedelta

DATA_DIR = Path("data")

CURRENCIES = [
    ("EUR", "USD"),   # Germany → US
    ("JPY", "USD"),   # Japan → US
    ("CNY", "USD"),   # China → US
    ("MXN", "USD"),   # Mexico → US
    ("CAD", "USD"),   # Canada → US
    ("INR", "USD"),   # India → US
]

CLIENTS = ["Bosch", "Bosch"]  # Bosch is the primary user, but agent is generic

CHARGE_TYPES = [
    "Ocean Freight",
    "Destination Cartage",
    "LCL Handling",
    "Drayage",
    "Origin Handling",
    "Documentation Fee",
    "Fuel Surcharge",
]


def _rand_date(offset_min=-30, offset_max=-1):
    d = date.today() + timedelta(days=random.randint(offset_min, offset_max))
    return d.strftime("%Y-%m-%d")


def _rand_flex_id():
    return f"FLX-{random.randint(10020000, 10029999)}"


def generate_shipments():
    shipments = []
    for i in range(10):
        base_currency, quote_currency = random.choice(CURRENCIES)
        pickup_date = _rand_date(-21, -2)
        n_charges = random.randint(2, 5)
        charges = []
        for ct in random.sample(CHARGE_TYPES, n_charges):
            amount_foreign = round(random.uniform(200, 3500), 2)
            charges.append({
                "description": ct,
                "amount_foreign": amount_foreign,
                "currency": base_currency,
                # amount_usd will be filled by the agent after FX lookup
                "amount_usd": None,
            })

        shipment = {
            "flex_id": _rand_flex_id(),
            "client": "Bosch",
            "invoice_number": f"BOSCH-INV-{random.randint(100000, 999999)}",
            "pickup_date": pickup_date,
            "invoice_date": _rand_date(-7, 0),
            "base_currency": base_currency,
            "quote_currency": quote_currency,
            "currency_pair": f"{base_currency}/{quote_currency}",
            "charges": charges,
            "total_foreign": round(sum(c["amount_foreign"] for c in charges), 2),
            "total_usd": None,   # to be filled by agent
            "fx_rate": None,     # to be filled by agent
            "fx_source": None,   # e.g. "Oanda" or "mock"
            "fx_lookup_date": pickup_date,
        }
        shipments.append(shipment)
    return shipments


def setup_mock_data():
    DATA_DIR.mkdir(exist_ok=True)
    shipments = generate_shipments()

    # Group by currency pair so we can see what pairs need lookups
    pairs = {}
    for s in shipments:
        pairs.setdefault(s["currency_pair"], []).append(s["flex_id"])

    manifest = {
        "client": "Bosch",
        "generated_at": date.today().strftime("%Y-%m-%d"),
        "shipment_count": len(shipments),
        "currency_pairs_needed": {k: len(v) for k, v in pairs.items()},
        "shipments": shipments,
    }

    path = DATA_DIR / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2))

    print(f"Generated {len(shipments)} shipments")
    print("Currency pairs needed:")
    for pair, count in manifest["currency_pairs_needed"].items():
        print(f"  {pair}: {count} shipments")
    return manifest


if __name__ == "__main__":
    setup_mock_data()
