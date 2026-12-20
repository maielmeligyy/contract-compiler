import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from compiler import CompileError, compile_clause, load_contract  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "tenancy.json"
VARS = {"months_remaining", "monthly_rent_p", "notice_months", "leaves_early", "deposit_p"}


@pytest.fixture(scope="module")
def contract():
    return load_contract(EXAMPLE)


def scenario(**kw):
    base = {"months_remaining": 3, "monthly_rent_p": 60000, "notice_months": 0,
            "leaves_early": False, "deposit_p": 0}
    base.update(kw)
    return base


def test_no_early_departure_owes_nothing(contract):
    q = contract.quote(scenario())
    assert q.total_p == 0
    assert q.lines == []


def test_short_notice_charges_rent_plus_surcharge(contract):
    # 3 months left, 1 month notice: rent for 2 months (clause 4.1) + £150 (4.2)
    q = contract.quote(scenario(leaves_early=True, notice_months=1))
    assert q.total_p == 2 * 60000 + 15000
    assert [cid for cid, _, _ in q.lines] == ["4.1", "4.2"]


def test_two_months_notice_is_free_beyond_rent_clause(contract):
    # 4.3 fires with a £0 charge and stays in the trace; the surcharge does not apply
    q = contract.quote(scenario(leaves_early=True, notice_months=2, months_remaining=1))
    assert q.total_p == 60000
    assert [cid for cid, _, _ in q.lines] == ["4.1", "4.3"]


def test_rent_is_capped_at_two_months(contract):
    q = contract.quote(scenario(leaves_early=True, notice_months=5, months_remaining=10))
    assert q.total_p == 2 * 60000


def test_scenario_missing_variable_is_rejected(contract):
    with pytest.raises(KeyError):
        contract.quote({"leaves_early": True})


def test_unknown_variable_is_rejected_at_compile_time():
    # an LLM that invents "rent_p" must fail before any quote is produced
    with pytest.raises(CompileError, match="unknown variable"):
        compile_clause({"id": "x", "text": "t", "when": "leaves_early",
                        "charge_p": "rent_p * 2"}, VARS)


@pytest.mark.parametrize("bad", [
    "__import__('os').system('echo hi')",
    "monthly_rent_p.__class__",
    "[monthly_rent_p]",
    "lambda: 1",
    "open('x')",
])
def test_unsafe_expressions_are_rejected(bad):
    with pytest.raises(CompileError):
        compile_clause({"id": "x", "text": "t", "when": "leaves_early",
                        "charge_p": bad}, VARS)


def test_syntax_error_reports_clean_error():
    with pytest.raises(CompileError, match="syntax error"):
        compile_clause({"id": "x", "text": "t", "when": "leaves_early and and"}, VARS)


def test_negative_charge_is_refused(contract):
    bad = load_contract(EXAMPLE)
    bad.clauses[0].charge_p = compile_clause(
        {"id": "x", "text": "t", "when": "leaves_early", "charge_p": "-500"}, VARS).charge_p
    with pytest.raises(CompileError):
        bad.quote(scenario(leaves_early=True))


def test_every_line_has_a_source_clause(contract):
    q = contract.quote(scenario(leaves_early=True, notice_months=0))
    assert all(cid and text for cid, _, text in q.lines)
