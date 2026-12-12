#!/usr/bin/env python3
"""Auditable annual DCF, NAV and owner-earnings arithmetic; no market data."""

import argparse
import json
import math
import sys


class ModelError(ValueError):
    """An input is malformed, unsupported or financially inconsistent."""


COMMON = {"method", "currency", "unit", "shares", "quote_price"}
CLAIMS = {"debt", "preferred", "noncontrolling", "other_claims"}
BRIDGE = CLAIMS | {"excess_cash"}
METHODS = {"dcf_equity", "dcf_firm", "nav"}


def _keys(data, required, optional=()):
    if not isinstance(data, dict) or not all(isinstance(k, str) for k in data):
        raise ModelError("Expected an object with string keys")
    missing, extra = required - data.keys(), data.keys() - required - set(optional)
    if missing:
        raise ModelError("Missing fields: " + ", ".join(sorted(missing)))
    if extra:
        raise ModelError("Unsupported fields: " + ", ".join(sorted(extra)))


def _number(value, name, minimum=None, positive=False):
    if type(value) not in (int, float):
        raise ModelError(f"{name} must be a finite number, not a boolean/string")
    try:
        value = float(value)
    except OverflowError as exc:
        raise ModelError(f"{name} is outside the supported numeric range") from exc
    if not math.isfinite(value):
        raise ModelError(f"{name} must be finite")
    if positive and value <= 0:
        raise ModelError(f"{name} must be greater than zero")
    if minimum is not None and value < minimum:
        raise ModelError(f"{name} must be at least {minimum}")
    return value


def _metadata(data):
    for key in ("currency", "unit"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ModelError(f"{key} must be a nonempty string")


def _checked(value):
    """Never emit non-finite JSON after otherwise valid inputs overflow."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ModelError("Calculation overflowed; rescale inputs or revise assumptions")
    if isinstance(value, dict):
        for item in value.values():
            _checked(item)
    if isinstance(value, list):
        for item in value:
            _checked(item)
    return value


def _dcf(model):
    flows = model["cash_flows"]
    if not isinstance(flows, list) or not 1 <= len(flows) <= 100:
        raise ModelError("cash_flows must contain 1 to 100 annual amounts")
    flows = [_number(v, f"cash_flows[{i}]") for i, v in enumerate(flows)]
    rate = _number(model["discount_rate"], "discount_rate")
    growth = _number(model["terminal_growth"], "terminal_growth")
    if not -1 < rate <= 1 or not -1 < growth < rate:
        raise ModelError("Use decimal annual rates: -1 < growth < discount_rate <= 1")
    terminal_base = _number(model.get("terminal_cash_flow", flows[-1]),
                            "terminal_cash_flow")
    if terminal_base <= 0:
        raise ModelError("A growing perpetuity needs positive sustainable terminal "
                         "cash flow; use NAV or a separate recovery/runoff model")
    _keys(model["bridge"], BRIDGE)
    bridge = {k: _number(model["bridge"][k], f"bridge.{k}", minimum=0)
              for k in sorted(BRIDGE)}
    if model["method"] == "dcf_equity" and any(bridge[k] for k in CLAIMS):
        raise ModelError("dcf_equity cash flows are already after all senior claims; "
                         "debt, preferred, noncontrolling and other_claims must be zero")
    discounted = _checked([cash / (1 + rate) ** year
                           for year, cash in enumerate(flows, 1)])
    terminal_next = terminal_base * (1 + growth)
    terminal = terminal_next / (rate - growth)
    pv_terminal = terminal / (1 + rate) ** len(flows)
    pv_explicit = math.fsum(discounted)
    value_before_bridge = pv_explicit + pv_terminal
    adjustment = bridge["excess_cash"] - math.fsum(bridge[k] for k in CLAIMS)
    return value_before_bridge + adjustment, {
        "cash_flow_basis": "FCFF" if model["method"] == "dcf_firm" else "FCFE",
        "discount_rate_basis": "WACC" if model["method"] == "dcf_firm" else "cost_of_equity",
        "discounted_cash_flows": discounted,
        "pv_explicit_cash_flows": pv_explicit,
        "terminal_cash_flow_base": terminal_base,
        "terminal_cash_flow_next_year": terminal_next,
        "terminal_value_at_horizon": terminal,
        "pv_terminal_value": pv_terminal,
        "value_before_bridge": value_before_bridge,
        "bridge": bridge,
        "bridge_adjustment": adjustment,
    }, pv_terminal / value_before_bridge if value_before_bridge > 0 else None


def _nav(model):
    components = {}
    for kind in ("assets", "liabilities"):
        entries = model[kind]
        if not isinstance(entries, list) or (kind == "assets" and not entries):
            raise ModelError(f"{kind} must be a list; assets cannot be empty")
        names, values = set(), []
        for item in entries:
            _keys(item, {"name", "value"})
            name = item["name"]
            if not isinstance(name, str) or not name.strip() or name in names:
                raise ModelError(f"{kind} entries need unique nonempty names")
            names.add(name)
            values.append({"name": name, "value": _number(
                item["value"], f"{kind}.{name}", minimum=0)})
        components[kind] = values
        components[f"total_{kind}"] = math.fsum(v["value"] for v in values)
    return components["total_assets"] - components["total_liabilities"], components, None


def calculate(model: dict) -> dict:
    """Calculate an explicit method. Amounts and ordinary shares use the same scale."""
    method = model.get("method") if isinstance(model, dict) else None
    if not isinstance(method, str) or method not in METHODS:
        raise ModelError("Supported methods: dcf_equity, dcf_firm, nav")
    fields = ({"assets", "liabilities"} if model["method"] == "nav" else
              {"cash_flows", "discount_rate", "terminal_growth", "bridge"})
    optional = {"ordinary_shares_per_security"}
    if model["method"] != "nav":
        optional.add("terminal_cash_flow")
    _keys(model, COMMON | fields, optional)
    _metadata(model)
    shares = _number(model["shares"], "shares", positive=True)
    price = _number(model["quote_price"], "quote_price", positive=True)
    ratio = _number(model.get("ordinary_shares_per_security", 1),
                    "ordinary_shares_per_security", positive=True)
    try:
        equity, components, terminal_share = (_nav(model) if model["method"] == "nav"
                                               else _dcf(model))
        per_share = equity / shares
        per_security = per_share * ratio
        gap = per_security - price
        warnings = []
        if equity <= 0:
            warnings.append("Nonpositive residual equity is not a feasible stock price; "
                            "margin of safety is undefined. No limited-liability option is modeled.")
        if terminal_share is not None and terminal_share > 1:
            warnings.append("Terminal value exceeds total pre-bridge value because "
                            "explicit-period net cash flow has negative present value.")
        return _checked({
            "method": model["method"], "currency": model["currency"], "unit": model["unit"],
            "shares": shares, "ordinary_shares_per_security": ratio, "quote_price": price,
            "equity_value": equity, "per_share": per_share, "per_security": per_security,
            "gap": gap, "upside_to_quote": gap / price,
            "margin_of_safety": gap / per_security if per_security > 0 else None,
            "terminal_value_share": terminal_share, "components": components,
            "definitions": {
                "per_share": "equity_value / ordinary shares (matching monetary/share scale)",
                "per_security": "per_share * ordinary_shares_per_security",
                "gap": "per_security - quote_price; same currency per traded security",
                "upside_to_quote": "gap / quote_price; fraction, not percent or expected return",
                "margin_of_safety": "gap / per_security; fraction; null if per_security <= 0",
                "terminal_value_share": "PV terminal / value before bridge; null for NAV or nonpositive denominator",
            }, "warnings": warnings,
        })
    except (OverflowError, ZeroDivisionError) as exc:
        raise ModelError("Calculation exceeded numeric range; revise scale or assumptions") from exc


def owner_earnings(data: dict) -> dict:
    """Reconcile NI or CFO into maintenance earnings and cash after growth investment."""
    common = {"route", "currency", "unit", "maintenance_capex", "growth_capex",
              "growth_working_capital", "sbc_expense_in_net_income", "sbc_economic_cost"}
    routes = {
        "net_income": {"net_income", "noncash_adjustments_excluding_sbc", "maintenance_working_capital"},
        "cash_from_operations": {"cash_from_operations", "sbc_added_back_in_cfo"},
    }
    route = data.get("route") if isinstance(data, dict) else None
    if not isinstance(route, str) or route not in routes:
        raise ModelError("owner_earnings route must be net_income or cash_from_operations")
    route = data["route"]
    _keys(data, common | routes[route])
    _metadata(data)
    nonnegative = {"maintenance_capex", "growth_capex", "sbc_economic_cost"}
    amounts = {k: _number(v, k, minimum=0 if k in nonnegative else None)
               for k, v in data.items() if k not in {"route", "currency", "unit"}}
    adjustment = amounts["sbc_expense_in_net_income"] - amounts["sbc_economic_cost"]
    if route == "net_income":
        starting = amounts["net_income"]
        noncash = amounts["noncash_adjustments_excluding_sbc"]
        working_capital = -amounts["maintenance_working_capital"]
    else:
        starting = amounts["cash_from_operations"]
        noncash = -amounts["sbc_added_back_in_cfo"]
        working_capital = amounts["growth_working_capital"]
    try:
        maintenance = math.fsum([starting, noncash, working_capital, adjustment,
                                 -amounts["maintenance_capex"]])
        growth = math.fsum([amounts["growth_capex"], amounts["growth_working_capital"]])
        return _checked({
            "route": route, "currency": data["currency"], "unit": data["unit"],
            "owner_earnings_before_growth": maintenance,
            "growth_reinvestment": growth, "cash_after_growth": maintenance - growth,
            "components": {"starting_amount": starting, "noncash_adjustment": noncash,
                           "working_capital_adjustment": working_capital,
                           "sbc_cost_replacement": adjustment,
                           "maintenance_capex": amounts["maintenance_capex"]},
            "convention": "CFO includes all working capital. SBC expense and economic cost "
                          "use the same after-tax basis; CFO addback is the actual reconciled "
                          "amount. Cash after growth is before net borrowing, not automatically FCFE.",
        })
    except OverflowError as exc:
        raise ModelError("Owner-earnings calculation exceeded numeric range") from exc


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ModelError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="JSON model file, or - for standard input")
    parser.add_argument("--owner-earnings", action="store_true",
                        help="Reconcile an owner-earnings model instead of valuing equity")
    args = parser.parse_args(argv)
    try:
        if args.input == "-":
            model = json.load(sys.stdin, object_pairs_hook=_unique_object)
        else:
            with open(args.input, encoding="utf-8") as handle:
                model = json.load(handle, object_pairs_hook=_unique_object)
        result = owner_earnings(model) if args.owner_earnings else calculate(model)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, UnicodeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
