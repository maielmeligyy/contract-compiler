import unittest
from pathlib import Path

from compiler import CompileError, compile_clause, load_contract

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "tenancy.json"
VARS = {"months_remaining", "monthly_rent_p", "notice_months", "leaves_early", "deposit_p"}


def scenario(**kw):
    base = {"months_remaining": 3, "monthly_rent_p": 60000, "notice_months": 0,
            "leaves_early": False, "deposit_p": 0}
    base.update(kw)
    return base


class TenancyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = load_contract(EXAMPLE)

    def test_no_early_departure_owes_nothing(self):
        q = self.contract.quote(scenario())
        assert q.total_p == 0
        assert q.lines == []

    def test_short_notice_charges_rent_plus_surcharge(self):
        # 3 months left, 1 month notice: rent for 2 months (clause 4.1) + £150 (4.2)
        q = self.contract.quote(scenario(leaves_early=True, notice_months=1))
        assert q.total_p == 2 * 60000 + 15000
        assert [cid for cid, _, _ in q.lines] == ["4.1", "4.2"]

    def test_two_months_notice_is_free_beyond_rent_clause(self):
        # 4.3 fires with a £0 charge and stays in the trace; the surcharge does not apply
        q = self.contract.quote(scenario(leaves_early=True, notice_months=2, months_remaining=1))
        assert q.total_p == 60000
        assert [cid for cid, _, _ in q.lines] == ["4.1", "4.3"]

    def test_rent_is_capped_at_two_months(self):
        q = self.contract.quote(scenario(leaves_early=True, notice_months=5, months_remaining=10))
        assert q.total_p == 2 * 60000

    def test_scenario_missing_variable_is_rejected(self):
        with self.assertRaises(KeyError):
            self.contract.quote({"leaves_early": True})

    def test_unknown_variable_is_rejected_at_compile_time(self):
        # an LLM that invents "rent_p" must fail before any quote is produced
        with self.assertRaisesRegex(CompileError, "unknown variable"):
            compile_clause({"id": "x", "text": "t", "when": "leaves_early",
                            "charge_p": "rent_p * 2"}, VARS)

    def test_unsafe_expressions_are_rejected(self):
        for bad in [
            "__import__('os').system('echo hi')",
            "monthly_rent_p.__class__",
            "[monthly_rent_p]",
            "lambda: 1",
            "open('x')",
            "2 ** 3", "5 % 2", "1 if True else 0", "min(1)", "abs(2, 3)",
            "max(1, 2, key=3)", "False", "3.14", "'two'", "None", "min",
            "2 << 4", "1 in 3", "1 + " * 100 + "2",
        ]:
            with self.subTest(bad=bad), self.assertRaises(CompileError):
                compile_clause({"id": "x", "text": "t", "when": "leaves_early",
                                "charge_p": bad}, VARS)

    def test_syntax_error_reports_clean_error(self):
        with self.assertRaisesRegex(CompileError, "syntax error"):
            compile_clause({"id": "x", "text": "t", "when": "leaves_early and and"}, VARS)

    def test_negative_charge_is_refused(self):
        bad = load_contract(EXAMPLE)
        bad.clauses[0].charge_p = compile_clause(
            {"id": "x", "text": "t", "when": "leaves_early", "charge_p": "-500"}, VARS).charge_p
        with self.assertRaises(CompileError):
            bad.quote(scenario(leaves_early=True))

    def test_every_line_has_a_source_clause(self):
        q = self.contract.quote(scenario(leaves_early=True, notice_months=0))
        assert all(cid and text for cid, _, text in q.lines)
