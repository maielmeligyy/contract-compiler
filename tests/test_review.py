import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler import CompileError, Contract, compile_clause, load_contract, review_contract

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        self.contract = load_contract(EXAMPLES / "subscription.json")
        self.case = json.loads((EXAMPLES / "cancel.json").read_text(encoding="utf-8"))

    def test_boundary_and_cap(self):
        for day, months, expected in [(13, 7, 0), (14, 0, 0), (14, 1, 1000),
                                      (14, 6, 6000), (15, 12, 6000)]:
            with self.subTest(day=day, months=months):
                quote = self.contract.quote(dict(self.case, days_since_signup=day,
                                                 months_remaining=months))
                self.assertEqual(quote.total_p, expected + 1000)
                self.assertEqual([line[0] for line in quote.lines],
                                 ["2.1" if day < 14 else "2.2", "3.1"])

    def test_seats_independent_of_cancellation(self):
        self.assertEqual(self.contract.quote(dict(self.case, cancels=False)).total_p, 1000)
        self.assertEqual(self.contract.quote(dict(self.case, cancels=False, extra_seats=0)).lines, [])

    def test_scenario_validation_even_for_unused_values(self):
        for changes in [dict(cancels=1), dict(extra_seats=True), dict(monthly_fee_p=1.2),
                        dict(cancels=False, months_remaining=-1), dict(typo=0),
                        dict(extra_seats="4"), dict(extra_seats=2**130)]:
            with self.subTest(changes=changes), self.assertRaises(CompileError):
                self.contract.quote(self.case | changes)


class ExpressionTests(unittest.TestCase):
    def evaluate(self, charge, when="True", n=0):
        rule = compile_clause({"id": "x", "text": "test", "when": when,
                               "charge_p": charge}, {"n"})
        return Contract("Example", {"n"}, [rule]).quote({"n": n})

    def test_round_half_even_per_line(self):
        self.assertEqual(self.evaluate("5 / 2").total_p, 2)
        self.assertEqual(self.evaluate("7 / 2").total_p, 4)
        self.assertEqual(self.evaluate("1 / (2 / 3)").total_p, 2)

    def test_money_never_passes_through_float(self):
        q = self.evaluate("n / 3", n=3 * (10**18 + 1))
        self.assertEqual(q.total_p, 10**18 + 1)
        self.assertIn("£10000000000000000.01", q.explain())

    def test_short_circuit(self):
        self.assertEqual(self.evaluate("1 / n", "n != 0 and 1 / n > 0").lines, [])
        self.assertEqual(self.evaluate("3", "n == 0 or 1 / n > 0").total_p, 3)
        with self.assertRaisesRegex(CompileError, "clause x: division by zero"):
            self.evaluate("1 // n")

    def test_booleans_are_distinct_from_numbers(self):
        for expr, when, n in [("n", "True", False), ("n + 2", "True", True),
                              ("1", "n", 1), ("1", "n == 1", True), ("1", "1", 0)]:
            with self.subTest(expr=expr, when=when), self.assertRaises(CompileError):
                self.evaluate(expr, when, n)

    def test_allowed_functions_and_comparisons(self):
        q = self.evaluate("max(3, abs(-9)) // 2", "not (0 < n <= 2)")
        self.assertEqual(q.total_p, 4)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "contract.json"
        self.row = {"id": "one", "text": "Sample", "when": "True", "charge_p": "3"}

    def save(self, rows, variables):
        self.path.write_text(json.dumps(dict(title="Test", clauses=rows, variables=variables)),
                             encoding="utf-8")

    def test_review_collects_problems_and_blocks_quote(self):
        self.save([dict(self.row, when="missing"), dict(self.row, charge=5),
                   dict(self.row, id="two", when="n")], {"n": "count"})
        review = review_contract(self.path)
        self.assertIsNone(review.contract)
        for problem in ("unknown variable", "unknown clause fields", "duplicate id", "expected bool"):
            self.assertIn(problem, review.explain())
        with self.assertRaises(CompileError):
            load_contract(self.path)

    def test_invalid_declarations(self):
        for spec in [["a", "a"], ["min"], ["a b"], ["if"], {"n": "float"}, None]:
            with self.subTest(spec=spec), self.assertRaises(CompileError):
                self.save([self.row], spec)
                load_contract(self.path)

    def test_legacy_list_and_informational_rule(self):
        self.save([dict(self.row, charge_p=None, when="active")], ["active"])
        self.assertIn("information only", review_contract(self.path).explain())
        self.assertEqual(load_contract(self.path).quote({"active": True}).lines, [])

    def test_approval_requires_a_source_and_explicit_charge_decision(self):
        row = dict(self.row, reviewed=True)
        with self.assertRaisesRegex(CompileError, "missing source"):
            compile_clause(row, set())
        row["source"] = "page 1"
        del row["charge_p"]
        with self.assertRaisesRegex(CompileError, "charge_p"):
            compile_clause(row, set())
        row.update(reviewed=False, charge_p=0)
        with self.assertRaisesRegex(CompileError, "pending review"):
            compile_clause(row, set())

    def test_duplicate_json_fields(self):
        self.path.write_text('{"title":"A","title":"B"}', encoding="utf-8")
        with self.assertRaisesRegex(CompileError, "duplicate JSON"):
            load_contract(self.path)
