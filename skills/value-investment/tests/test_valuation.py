"""Financial identities, input failures and the actual command-line interface."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "valuation.py"
SPEC = importlib.util.spec_from_file_location("valuation", SCRIPT)
valuation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(valuation)
calculate, owner_earnings, ModelError = (
    valuation.calculate, valuation.owner_earnings, valuation.ModelError)


def dcf(method="dcf_firm"):
    return {"method": method, "currency": "USD", "unit": "millions",
            "cash_flows": [100, 100, 100], "discount_rate": 0.10,
            "terminal_growth": 0, "shares": 10, "quote_price": 50,
            "bridge": {"excess_cash": 50, "debt": 200, "preferred": 10,
                       "noncontrolling": 5, "other_claims": 15}}


def earnings(route="net_income"):
    common = {"route": route, "currency": "USD", "unit": "millions",
              "maintenance_capex": 15, "growth_capex": 40,
              "growth_working_capital": 12, "sbc_expense_in_net_income": 14,
              "sbc_economic_cost": 18}
    if route == "net_income":
        common.update(net_income=120, noncash_adjustments_excluding_sbc=30,
                      maintenance_working_capital=10)
    else:
        common.update(cash_from_operations=148, sbc_added_back_in_cfo=20)
    return common


class ValuationTests(unittest.TestCase):
    def test_constant_perpetuity_and_complete_firm_bridge(self):
        result = calculate(dcf())
        self.assertAlmostEqual(result["components"]["value_before_bridge"], 1000)
        self.assertAlmostEqual(result["components"]["bridge_adjustment"], -180)
        self.assertAlmostEqual(result["equity_value"], 820)
        self.assertAlmostEqual(result["per_share"], 82)
        self.assertAlmostEqual(result["gap"], 32)
        self.assertAlmostEqual(result["upside_to_quote"], 32 / 50)
        self.assertAlmostEqual(result["margin_of_safety"], 32 / 82)
        self.assertAlmostEqual(result["terminal_value_share"], 1 / 1.1 ** 3)

    def test_terminal_normalization_is_base_year_not_next_year(self):
        model = dcf()
        model.update(cash_flows=[100], terminal_cash_flow=200, terminal_growth=0.03)
        result = calculate(model)["components"]
        self.assertAlmostEqual(result["terminal_cash_flow_next_year"], 206)
        self.assertAlmostEqual(result["value_before_bridge"], 100 / 1.1 + 206 / .07 / 1.1)

    def test_adr_conversion_uses_underlying_ordinary_shares(self):
        model = dcf()
        model.update(ordinary_shares_per_security=2, quote_price=100)
        result = calculate(model)
        self.assertAlmostEqual(result["per_share"], 82)
        self.assertAlmostEqual(result["per_security"], 164)
        self.assertAlmostEqual(result["upside_to_quote"], .64)
        model["ordinary_shares_per_security"] = .5
        self.assertAlmostEqual(calculate(model)["per_security"], 41)

    def test_unit_scaling_leaves_per_share_unchanged(self):
        scaled = dcf()
        scaled["unit"] = "units"
        scaled["cash_flows"] = [value * 1e6 for value in scaled["cash_flows"]]
        scaled["shares"] *= 1e6
        scaled["bridge"] = {key: value * 1e6 for key, value in scaled["bridge"].items()}
        self.assertAlmostEqual(calculate(scaled)["per_share"], calculate(dcf())["per_share"])

    def test_equity_route_rejects_every_senior_claim(self):
        model = dcf("dcf_equity")
        model["bridge"] = {key: 0 for key in model["bridge"]}
        self.assertAlmostEqual(calculate(model)["equity_value"], 1000)
        for key in ("debt", "preferred", "noncontrolling", "other_claims"):
            bad = copy.deepcopy(model)
            bad["bridge"][key] = 1
            with self.subTest(key=key), self.assertRaises(ModelError):
                calculate(bad)
        model["bridge"]["excess_cash"] = 20
        self.assertAlmostEqual(calculate(model)["equity_value"], 1020)

    def test_negative_explicit_cash_flow_requires_sustainable_terminal_cash(self):
        model = dcf()
        model["cash_flows"] = [-200, -100]
        with self.assertRaisesRegex(ModelError, "positive sustainable"):
            calculate(model)
        model["terminal_cash_flow"] = 50
        result = calculate(model)
        self.assertGreater(result["terminal_value_share"], 1)
        self.assertTrue(result["warnings"])
        for value in (-10, 0):
            model["terminal_cash_flow"] = value
            with self.subTest(value=value), self.assertRaises(ModelError):
                calculate(model)

    def test_rates_enforce_convergence_and_decimal_not_percentage_input(self):
        for rate, growth in [(0.02, 0.02), (.02, .03), (-1, -2), (.1, -1), (10, .03)]:
            model = dcf()
            model.update(discount_rate=rate, terminal_growth=growth)
            with self.subTest(rate=rate, growth=growth), self.assertRaises(ModelError):
                calculate(model)
        model = dcf()
        model.update(discount_rate=-.01, terminal_growth=-.02)
        self.assertGreater(calculate(model)["per_share"], 0)

    def test_discount_rate_and_debt_have_expected_direction(self):
        model = dcf()
        original = calculate(model)["equity_value"]
        model["discount_rate"] = .12
        self.assertLess(calculate(model)["equity_value"], original)
        model = dcf()
        model["bridge"]["debt"] += 100
        self.assertAlmostEqual(calculate(model)["equity_value"], original - 100)

    def test_malformed_and_unsupported_models_fail(self):
        for bad in (None, [], {}, {"method": []}, {"method": "bank_excess_capital"},
                    {"method": "universal_dcf"}):
            with self.subTest(model=bad), self.assertRaises(ModelError):
                calculate(bad)
        for field in ("discount_rate", "shares", "quote_price"):
            for value in (True, "10", float("nan"), float("inf"), 10 ** 1000):
                model = dcf()
                model[field] = value
                with self.subTest(field=field, value=str(value)[:12]), self.assertRaises(ModelError):
                    calculate(model)
        for field in ("shares", "quote_price", "ordinary_shares_per_security"):
            model = dcf()
            model[field] = 0
            with self.subTest(field=field), self.assertRaises(ModelError):
                calculate(model)

    def test_missing_bridge_claim_unknown_field_and_overflow_fail(self):
        model = dcf()
        del model["bridge"]["debt"]
        with self.assertRaises(ModelError):
            calculate(model)
        model = dcf()
        model["wacc"] = .1
        with self.assertRaises(ModelError):
            calculate(model)
        model = dcf()
        model["cash_flows"] = [1e308] * 3
        with self.assertRaises(ModelError):
            calculate(model)

    def test_nav_and_nonpositive_residual_do_not_create_a_safety_margin(self):
        model = {"method": "nav", "currency": "USD", "unit": "millions",
                 "shares": 10, "quote_price": 50,
                 "assets": [{"name": "property", "value": 800}, {"name": "cash", "value": 100}],
                 "liabilities": [{"name": "debt", "value": 300}]}
        result = calculate(model)
        self.assertAlmostEqual(result["per_share"], 60)
        self.assertAlmostEqual(result["margin_of_safety"], 1 / 6)
        self.assertIsNone(result["terminal_value_share"])
        model["liabilities"][0]["value"] = 1000
        result = calculate(model)
        self.assertEqual(result["equity_value"], -100)
        self.assertIsNone(result["margin_of_safety"])
        self.assertTrue(result["warnings"])
        model["liabilities"][0]["value"] = -100
        with self.assertRaises(ModelError):
            calculate(model)

    def test_inputs_are_not_mutated(self):
        model = dcf()
        original = copy.deepcopy(model)
        calculate(model)
        self.assertEqual(model, original)


class OwnerEarningsTests(unittest.TestCase):
    def test_income_and_cfo_routes_reconcile_with_tax_basis_difference(self):
        income, cfo = owner_earnings(earnings()), owner_earnings(earnings("cash_from_operations"))
        self.assertEqual(income["owner_earnings_before_growth"], 121)
        self.assertEqual(income["cash_after_growth"], 69)
        self.assertEqual(cfo["owner_earnings_before_growth"], income["owner_earnings_before_growth"])
        self.assertEqual(cfo["cash_after_growth"], income["cash_after_growth"])

    def test_reported_sbc_is_not_charged_twice_on_income_route(self):
        model = earnings()
        model["sbc_economic_cost"] = model["sbc_expense_in_net_income"]
        self.assertEqual(owner_earnings(model)["owner_earnings_before_growth"], 125)

    def test_cfo_cannot_subtract_maintenance_working_capital_twice(self):
        model = earnings("cash_from_operations")
        model["maintenance_working_capital"] = 10
        with self.assertRaises(ModelError):
            owner_earnings(model)

    def test_reported_sbc_reversals_reconcile_without_negative_economic_cost(self):
        income, cfo = earnings(), earnings("cash_from_operations")
        for model in (income, cfo):
            model.update(sbc_expense_in_net_income=-7, sbc_economic_cost=0)
        cfo.update(cash_from_operations=118, sbc_added_back_in_cfo=-10)
        self.assertEqual(owner_earnings(income)["owner_earnings_before_growth"], 118)
        self.assertEqual(owner_earnings(cfo)["cash_after_growth"], 66)
        self.assertEqual(owner_earnings(income)["cash_after_growth"], 66)
        cfo["sbc_economic_cost"] = -1
        with self.assertRaises(ModelError):
            owner_earnings(cfo)

    def test_growth_wc_release_is_signed_and_growth_capex_reduces_cash(self):
        model = earnings()
        before = owner_earnings(model)
        model["growth_working_capital"] = -5
        after = owner_earnings(model)
        self.assertEqual(after["owner_earnings_before_growth"], before["owner_earnings_before_growth"])
        self.assertEqual(after["cash_after_growth"] - before["cash_after_growth"], 17)
        model["growth_capex"] += 10
        self.assertEqual(owner_earnings(model)["cash_after_growth"], after["cash_after_growth"] - 10)

    def test_missing_sbc_assumption_negative_capex_and_bad_route_fail(self):
        for key, value in [("route", []), ("maintenance_capex", -1), ("sbc_economic_cost", True)]:
            model = earnings()
            model[key] = value
            with self.subTest(key=key), self.assertRaises(ModelError):
                owner_earnings(model)
        model = earnings()
        del model["sbc_economic_cost"]
        with self.assertRaises(ModelError):
            owner_earnings(model)


class CommandLineTests(unittest.TestCase):
    def run_cli(self, *args, payload=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args], input=payload,
                              text=True, capture_output=True, check=False)

    def test_help_file_input_and_owner_earnings(self):
        self.assertEqual(self.run_cli("--help").returncode, 0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            path.write_text(json.dumps(dcf()), encoding="utf-8")
            result = self.run_cli(str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertAlmostEqual(json.loads(result.stdout)["per_share"], 82)
        result = self.run_cli("--owner-earnings", "-", payload=json.dumps(earnings()))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["cash_after_growth"], 69)

    def test_bad_json_duplicates_nonfinite_and_unsupported_exit_nonzero(self):
        cases = ["{broken", '{"method":"nav","method":"dcf_firm"}',
                 '{"method":"bank_excess_capital"}', json.dumps(dict(dcf(), shares=float("nan")))]
        cases.append('{"method":"nav","shares":' + "1" * 5000 + '}')
        for payload in cases:
            result = self.run_cli("-", payload=payload)
            with self.subTest(payload=payload):
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn("error", json.loads(result.stderr))


if __name__ == "__main__":
    unittest.main()
