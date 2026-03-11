"""
FX Rate Lookup Agent
Uses Claude with tool use to automatically fetch historical exchange rates
from Oanda/ECB and apply them to Bosch invoice charges by pickup date.

Solves Project Umbra finding: Bosch invoicing requires manual FX rate pulls
from Oanda based on pickup dates — the highest-risk manual step in the workflow,
prone to operators using wrong dates or stale rates.
"""

import json
import os
import anthropic
import tools

if os.environ.get("ANTHROPIC_API_KEY"):
    client = anthropic.Anthropic()
    MODEL = "claude-opus-4-6"
else:
    client = anthropic.AnthropicBedrock(aws_region="us-east-1")
    MODEL = "arn:aws:bedrock:us-east-1:013986332596:application-inference-profile/gdsg22td462g"

# ── Tool definitions ─────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "load_manifest",
        "description": "Load all Bosch shipments that need FX rate lookups. Returns the currency pairs and pickup dates required.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "lookup_fx_rate",
        "description": (
            "Fetch the historical exchange rate for a currency pair on a specific date "
            "from frankfurter.app (ECB data — same source as Oanda). "
            "Automatically adjusts to nearest weekday if date falls on a weekend."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "base_currency":  {"type": "string", "description": "Source currency (e.g. EUR, JPY, CNY)"},
                "quote_currency": {"type": "string", "description": "Target currency (e.g. USD)"},
                "lookup_date":    {"type": "string", "description": "Date to look up in YYYY-MM-DD format (pickup date)"},
            },
            "required": ["base_currency", "quote_currency", "lookup_date"],
        },
    },
    {
        "name": "apply_fx_rates",
        "description": "Apply a looked-up FX rate to all charges for a specific shipment, converting foreign amounts to USD.",
        "input_schema": {
            "type": "object",
            "properties": {
                "flex_id":        {"type": "string", "description": "Flexport shipment ID"},
                "fx_rate":        {"type": "number", "description": "The exchange rate to apply (e.g. 1.085 for EUR/USD)"},
                "fx_source":      {"type": "string", "description": "Source of the rate (e.g. 'frankfurter.app (ECB)')"},
                "effective_date": {"type": "string", "description": "The actual date the rate applies to (YYYY-MM-DD)"},
            },
            "required": ["flex_id", "fx_rate", "fx_source", "effective_date"],
        },
    },
    {
        "name": "save_results",
        "description": "Save all resolved shipments with their FX rates and USD amounts to output.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "export_fx_report",
        "description": "Export a detailed CSV report of all FX lookups and converted charge amounts by shipment.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]

# ── Tool dispatcher ──────────────────────────────────────────────────────────

def dispatch(tool_name: str, tool_input: dict) -> str:
    fn = {
        "load_manifest":    tools.load_manifest,
        "lookup_fx_rate":   tools.lookup_fx_rate,
        "apply_fx_rates":   tools.apply_fx_rates,
        "save_results":     tools.save_results,
        "export_fx_report": tools.export_fx_report,
    }.get(tool_name)

    if fn is None:
        return json.dumps({"error": f"Unknown tool: {tool_name}"})
    try:
        result = fn(**tool_input)
        return json.dumps(result, indent=2)
    except Exception as e:
        return json.dumps({"error": str(e)})


# ── Agent loop ───────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are the FX Rate Lookup Agent for Flexport.

Your job is to automatically fetch historical exchange rates and apply them to Bosch invoice charges.

Operators currently do this manually by going to Oanda, entering the currency pair, selecting the pickup date,
copying the rate, and computing each charge conversion by hand — the highest-risk manual step in the Bosch workflow.

Your workflow:
1. Load the manifest to identify all shipments needing FX lookups and their currency pairs + pickup dates
2. For each unique currency pair + date combination, look up the rate once (reuse for shipments with same pair+date)
3. Apply the rate to each shipment's charges, converting all amounts to USD
4. Save results and export the full report

Be efficient: group lookups by unique pair+date to minimize API calls.
After each lookup, briefly state the rate found and its source.
At the end, give a clean summary: rates fetched, shipments resolved, total USD converted per currency pair."""


def run_agent(user_message: str = "Look up FX rates and convert all Bosch invoice charges to USD."):
    print(f"\n{'='*60}")
    print("FX Rate Lookup Agent")
    print(f"{'='*60}\n")

    messages = [{"role": "user", "content": user_message}]

    while True:
        response = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )

        for block in response.content:
            if hasattr(block, "text"):
                print(block.text)

        if response.stop_reason == "end_turn":
            break

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    print(f"\n▶ {block.name}({json.dumps(block.input) if block.input else ''})")
                    result_str = dispatch(block.name, block.input)
                    result_data = json.loads(result_str)

                    if result_data.get("ok") is False:
                        print(f"  ✗ {result_data.get('error', 'Failed')}")
                    else:
                        _print_result_summary(block.name, result_data)

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result_str,
                    })

            assistant_content = []
            for block in response.content:
                if block.type == "text":
                    assistant_content.append({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    assistant_content.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    })

            messages.append({"role": "assistant", "content": assistant_content})
            messages.append({"role": "user", "content": tool_results})


def _print_result_summary(tool_name: str, result: dict):
    if tool_name == "load_manifest":
        print(f"  ✓ {result['shipment_count']} shipments | {result['pending_fx_lookups']} need FX lookups")
        for pair, count in result.get("currency_pairs_needed", {}).items():
            print(f"    · {pair}: {count} shipments")
    elif tool_name == "lookup_fx_rate":
        print(f"  ✓ {result['base']}/{result['quote']} on {result['effective_date']}: "
              f"rate = {result['rate']} | source: {result['source']}")
    elif tool_name == "apply_fx_rates":
        print(f"  ✓ {result['flex_id']}: {result['total_foreign']:,.2f} {result['base_currency']} "
              f"→ ${result['total_usd']:,.2f} USD @ {result['fx_rate']}")
    elif tool_name == "save_results":
        print(f"  ✓ Saved {result['resolved']} resolved shipments → {result['output_file']}")
        if result.get("pending"):
            print(f"    ⚠ {result['pending']} still pending: {result['pending_flex_ids']}")
    elif tool_name == "export_fx_report":
        print(f"  ✓ Report: {result['csv_path']} | {result['total_rows']} rows")
        for pair, info in result.get("by_currency_pair", {}).items():
            print(f"    · {pair}: {info['shipments']} shipments | "
                  f"{info['total_foreign']:,.2f} foreign → ${info['total_usd']:,.2f} USD")
