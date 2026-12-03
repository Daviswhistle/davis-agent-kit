import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import research as r


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.work = self.root / "research"
        r.init_workspace(self.work, "Example", "EX", "2024-04-02T12:00:00Z", "synthetic", "USD", "millions")
        source = self.root / "filing.txt"
        source.write_text("Revenue 100. Cash flow 20. Total debt 25. Ordinary shares 10.\n", encoding="utf-8")
        r.add_source(self.work, "filing", source, "https://example.com/filing", "Synthetic annual filing",
                     "2024-04-01T12:00:00Z", "Fixture timestamp", "synthetic")
        self.case = r.read_json(self.work / "case.json")
        self.case["inputs"] = {
            "cash": {"kind": "fact", "value": 20, "unit": "money", "source_id": "filing", "locator": "cash flow", "period": "2023"},
            "debt": {"kind": "fact", "value": 25, "unit": "money", "source_id": "filing", "locator": "balance sheet", "period": "2023"},
            "shares": {"kind": "fact", "value": 10, "unit": "shares", "source_id": "filing", "locator": "cover", "period": "2024-04-01"},
            "rate": {"kind": "assumption", "value": .1, "unit": "ratio", "rationale": "Scenario cost of capital"},
            "growth": {"kind": "assumption", "value": 0, "unit": "ratio", "rationale": "No perpetuity growth"},
            "zero": {"kind": "assumption", "value": 0, "unit": "money", "rationale": "Fixture has no other claims or cash"},
            "market_price": {"kind": "assumption", "value": 20, "unit": "price", "rationale": "Synthetic entry price"},
        }
        ref = lambda k: {"ref": k}
        model = {"method": "dcf_firm", "currency": "USD", "unit": "millions", "shares": ref("shares"),
                 "quote_price": ref("market_price"), "cash_flows": [ref("cash")], "discount_rate": ref("rate"),
                 "terminal_growth": ref("growth"), "bridge": {k: ref("debt" if k == "debt" else "zero")
                    for k in ("excess_cash", "debt", "preferred", "noncontrolling", "other_claims")}}
        self.case["scenarios"] = [{"name": "base", "role": "base", "model": model}]
        self.case["analysis"] = {"business": "A fixture cash generator.", "thesis": "Stable returns.",
                                 "counter_thesis": "Cash falls with demand.", "falsifiers": ["Cash falls below 10"], "unknowns": ["Future demand"]}
        self.case["decision"] = {"posture": "watch", "reason": "Price exceeds scenario value.",
                                 "trigger": "Observed economics or price improves.", "opportunity_cost": "Compare cash."}
        self.save()

    def tearDown(self):
        self.tmp.cleanup()

    def save(self):
        r.write_json(self.work / "case.json", self.case)

    def review(self):
        result = r.audit(self.work)
        self.assertTrue(result["ok"], result)
        review = {"evidence_digest": result["evidence_digest"], "reviewer": "independent fixture reader",
                  "assessment": "Fixture numbers and economics checked.", "source_checks": {
                      k: {"verdict": "supported", "reason": "Matches synthetic source."}
                      for k, item in self.case["inputs"].items() if item["kind"] == "fact"}, "findings": []}
        r.write_json(self.work / "review.json", review)

    def fails(self, substring):
        result = r.audit(self.work)
        self.assertFalse(result["ok"])
        self.assertIn(substring, " ".join(result["errors"]))

    def test_value_and_trace(self):
        result = r.audit(self.work)
        self.assertTrue(result["ok"], result)
        self.assertAlmostEqual(result["valuations"]["base"]["per_security"], 17.5)
        self.assertTrue(result["mechanical_checks_only"])
        self.assertIn("https://example.com/filing", r.render(self.work, result))

    def test_future_publication_is_rejected(self):
        meta = self.work / "sources/filing/metadata.json"
        obj = r.read_json(meta)
        obj["published_at"] = "2024-04-03T00:00:00Z"
        r.write_json(meta, obj)
        self.fails("future evidence")

    def test_report_preserves_review_qualification_and_findings(self):
        self.review()
        review = r.read_json(self.work / "review.json")
        review["assessment"] = "Only a conditional demonstration, not completed diligence."
        review["findings"] = [{"severity": "warning", "reason": "The discount-rate sensitivity reverses the price comparison."},
                              {"severity": "info", "reason": "The quoted price is hypothetical."}]
        r.write_json(self.work / "review.json", review)
        result = r.audit(self.work)
        self.assertTrue(result["ok"], result)
        report = r.render(self.work, result)
        self.assertIn(review["assessment"], report)
        for finding in review["findings"]:
            self.assertIn(finding["reason"], report)

    def test_unknown_publication_is_rejected(self):
        meta = self.work / "sources/filing/metadata.json"
        obj = r.read_json(meta)
        obj["published_at"] = None
        r.write_json(meta, obj)
        self.fails("availability is unknown")

    def test_period_is_not_availability(self):
        self.case["inputs"]["cash"]["period"] = "1900"
        self.save()
        meta = self.work / "sources/filing/metadata.json"
        obj = r.read_json(meta)
        obj["published_at"] = "2025-01-01T00:00:00Z"
        r.write_json(meta, obj)
        self.fails("future evidence")

    def test_source_edit_is_detected(self):
        (self.work / "sources/filing/source.txt").write_text("Changed", encoding="utf-8")
        self.fails("hash mismatch")

    def test_quote_must_exist_but_entailment_is_reviewed(self):
        self.case["inputs"]["cash"]["quote"] = "Cash flow 999"
        self.save()
        self.fails("quote not present")

    def test_formula_and_dimensions(self):
        self.case["inputs"]["next_cash"] = {"kind": "derived", "unit": "money", "expression": "cash * (1 + rate)"}
        self.save()
        self.assertAlmostEqual(r.audit(self.work)["values"]["next_cash"]["value"], 22)
        self.case["inputs"]["next_cash"]["expression"] = "cash + shares"
        self.save()
        self.fails("incompatible units")

    def test_formula_cannot_execute_code(self):
        self.case["inputs"]["bad"] = {"kind": "derived", "unit": "money", "expression": "__import__('os').getcwd()"}
        self.save()
        self.fails("only input names")

    def test_formula_cycles(self):
        self.case["inputs"]["loop"] = {"kind": "derived", "unit": "money", "expression": "loop + cash"}
        self.save()
        self.fails("circular formula")

    def test_unattributed_model_number(self):
        self.case["scenarios"][0]["model"]["shares"] = 10
        self.save()
        self.fails("unattributed numeric")

    def test_wrong_share_units(self):
        self.case["inputs"]["shares"]["unit"] = "money"
        self.save()
        self.fails("requires shares")

    def test_review_is_bound_to_exact_inputs(self):
        self.review()
        self.case["inputs"]["market_price"]["value"] = 19
        self.save()
        self.fails("review is stale")

    def test_seal_requires_review(self):
        with self.assertRaisesRegex(r.ResearchError, "review.json"):
            r.seal(self.work)

    def test_seal_preserves_and_verifies_evidence(self):
        self.review()
        run = Path(r.seal(self.work)["run"])
        self.assertTrue(r.verify_run(run)["ok"])
        with self.assertRaisesRegex(r.ResearchError, "already sealed"):
            r.seal(self.work)
        (self.work / "sources/filing/source.txt").write_text("new working input", encoding="utf-8")
        self.assertTrue(r.verify_run(run)["ok"])
        (run / "report.md").write_text("changed result", encoding="utf-8")
        with self.assertRaisesRegex(r.ResearchError, "sealed file changed"):
            r.verify_run(run)

    def test_synthetic_case_cannot_be_actionable(self):
        self.case["decision"]["posture"] = "act"
        self.save()
        self.fails("observed market price")

    def test_future_price(self):
        self.case["price_at"] = "2025-01-01T00:00:00Z"
        self.save()
        self.fails("price is after")

    def test_unknown_source_not_in_search(self):
        meta = self.work / "sources/filing/metadata.json"
        obj = r.read_json(meta)
        obj["published_at"] = None
        r.write_json(meta, obj)
        self.assertEqual(r.search_sources(self.work, "Cash"), [])

    def test_source_cannot_be_overwritten(self):
        with self.assertRaises(FileExistsError):
            r.add_source(self.work, "filing", self.root / "filing.txt", "https://example.com/filing", "x",
                         None, "unknown", "extract")

    def test_source_id_cannot_escape(self):
        with self.assertRaises(r.ResearchError):
            r.add_source(self.work, "../escape", self.root / "filing.txt", "https://example.com/filing", "x", None, "unknown", "extract")

    def test_timezone_is_mandatory(self):
        self.case["as_of"] = "2024-04-02"
        self.save()
        self.fails("timezone is required")

    def test_valuation_dependencies_cannot_opt_out_of_review(self):
        for item in self.case["inputs"].values():
            if item["kind"] == "fact":
                item["material"] = False
        self.save()
        self.review()
        obj = r.read_json(self.work / "review.json")
        obj["source_checks"] = {}
        r.write_json(self.work / "review.json", obj)
        self.fails("lacks a support review")

    def test_transitive_fact_dependencies_cannot_opt_out(self):
        self.case["inputs"]["cash"]["material"] = False
        self.case["inputs"]["net_cash"] = {"kind": "derived", "unit": "money", "expression": "cash - zero"}
        self.case["scenarios"][0]["model"]["cash_flows"] = [{"ref": "net_cash"}]
        self.assertIn("cash", r.required_fact_reviews(self.case))

    def test_future_real_cutoff(self):
        self.case["mode"] = "current"
        self.case["as_of"] = "2099-01-01T00:00:00Z"
        self.save()
        self.fails("cannot be in the future")

    def test_early_rejection_without_a_quote(self):
        self.case["decision"]["posture"] = "reject"
        self.case["scenarios"] = []
        self.case["price_input"] = None
        del self.case["price_at"]
        del self.case["inputs"]["market_price"]
        self.save()
        self.review()
        result = r.audit(self.work, require_review=True)
        self.assertTrue(result["ok"], result)
        self.assertTrue(r.verify_run(r.seal(self.work)["run"])["ok"])

    def test_declared_fx_quote_can_be_observed(self):
        original = self.case["inputs"]["cash"].copy()
        self.case["inputs"]["native_quote"] = dict(original, value=18, unit="price")
        self.case["inputs"]["fx"] = dict(original, value=10/9, unit="ratio")
        self.case["inputs"]["market_price"] = {"kind": "derived", "unit": "price",
            "expression": "native_quote * fx", "observation": {
                "type": "fx_conversion", "native_price": "native_quote", "fx_rate": "fx"}}
        self.assertTrue(r.is_observed_quote(self.case))
        self.case["inputs"]["market_price"]["expression"] = "cash / shares"
        self.assertFalse(r.is_observed_quote(self.case))

    def test_two_negative_fx_inputs_are_not_an_observed_positive_quote(self):
        original = self.case["inputs"]["cash"].copy()
        self.case["inputs"]["native_quote"] = dict(original, value=-18, unit="price")
        self.case["inputs"]["fx"] = dict(original, value=-10/9, unit="ratio")
        self.case["inputs"]["market_price"] = {"kind":"derived", "unit":"price",
            "expression":"native_quote * fx", "observation":{
                "type":"fx_conversion", "native_price":"native_quote", "fx_rate":"fx"}}
        self.assertFalse(r.is_observed_quote(self.case))

    def test_mixed_review_seal_is_aborted(self):
        self.review()
        real_copy = r.shutil.copy2
        def racing_copy(src, dst, *args, **kwargs):
            result = real_copy(src, dst, *args, **kwargs)
            if Path(src) == self.work / "case.json":
                obj = r.read_json(self.work / "review.json")
                obj["reviewer"] = "concurrent reviewer"
                r.write_json(self.work / "review.json", obj)
            return result
        with patch.object(r.shutil, "copy2", side_effect=racing_copy):
            with self.assertRaisesRegex(r.ResearchError, "inputs changed while sealing"):
                r.seal(self.work)
        self.assertEqual(list((self.work / "runs").iterdir()), [])

    def test_replacing_review_and_checksum_changes_content_identity(self):
        self.review()
        run = Path(r.seal(self.work)["run"])
        obj = r.read_json(run / "review.json")
        obj["reviewer"] = "replacement reviewer"
        r.write_json(run / "review.json", obj)
        manifest = r.read_json(run / "manifest.json")
        manifest["files"]["review.json"] = r.sha((run / "review.json").read_bytes())
        r.write_json(run / "manifest.json", manifest)
        with self.assertRaisesRegex(r.ResearchError, "content identity changed"):
            r.verify_run(run)

    def test_user_supplied_source_does_not_need_invented_url(self):
        meta = r.add_source(self.work, "provided", self.root / "filing.txt", "provided:input.md", "User input",
                            "2024-04-01T12:00:00Z", "Explicit synthetic material", "synthetic")
        self.assertEqual(meta["url"], "provided:input.md")

    def test_duplicate_json_keys_are_rejected(self):
        path = self.root / "duplicate.json"
        path.write_text('{"value":1,"value":2}')
        with self.assertRaisesRegex(r.ResearchError, "duplicate JSON key"):
            r.read_json(path)


if __name__ == "__main__":
    unittest.main()
