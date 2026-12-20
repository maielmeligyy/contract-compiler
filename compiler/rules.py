"""Compile contract clauses into safe, checkable rules.

A clause has a condition and a charge, written as arithmetic over named
scenario variables, for example:

    when:   "leaves_early and notice_months < 2"
    charge: "monthly_rent_p * min(months_remaining, 2)"

Expressions are parsed with `ast` and evaluated with a whitelist. They can't
call functions beyond a fixed set, reach attributes, or import anything.
Unknown variables are rejected at compile time. That matters because an LLM
translating clauses can invent variable names. The compiler catches that
before any answer is given.

Money is kept in integer pence to avoid float rounding.
"""
from __future__ import annotations

import ast
import json
import operator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ALLOWED_FUNCS = {"min": min, "max": max, "abs": abs}
ALLOWED_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                  ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv}
ALLOWED_CMPOPS = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
                  ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne}


class CompileError(ValueError):
    """Raised when a clause can't be compiled to a safe rule."""


@dataclass
class Expr:
    source: str
    tree: ast.expr
    names: set[str] = field(default_factory=set)

    def evaluate(self, env: dict[str, Any]) -> Any:
        return _eval(self.tree, env)


def _parse(source: str, allowed_names: set[str]) -> Expr:
    try:
        tree = ast.parse(source, mode="eval").body
    except SyntaxError as exc:
        raise CompileError(f"syntax error in {source!r}: {exc.msg}") from exc
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id not in allowed_names and node.id not in ALLOWED_FUNCS:
                raise CompileError(f"unknown variable {node.id!r} in {source!r}")
            names.add(node.id)
        elif isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Name) and node.func.id in ALLOWED_FUNCS):
                raise CompileError(f"function not allowed in {source!r}")
        elif isinstance(node, (ast.Attribute, ast.Subscript, ast.Lambda, ast.Dict,
                               ast.List, ast.Set, ast.Tuple, ast.comprehension,
                               ast.JoinedStr, ast.Starred, ast.NamedExpr)):
            raise CompileError(f"construct not allowed in {source!r}")
    return Expr(source=source, tree=tree, names=names)


def _eval(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env[node.id] if node.id in env else ALLOWED_FUNCS[node.id]
    if isinstance(node, ast.BinOp):
        return ALLOWED_BINOPS[type(node.op)](_eval(node.left, env), _eval(node.right, env))
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.USub):
            return -_eval(node.operand, env)
        if isinstance(node.op, ast.Not):
            return not _eval(node.operand, env)
        raise CompileError("unary operator not allowed")
    if isinstance(node, ast.BoolOp):
        vals = [_eval(v, env) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval(comp, env)
            if not ALLOWED_CMPOPS[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        return ALLOWED_FUNCS[node.func.id](*[_eval(a, env) for a in node.args])
    raise CompileError(f"cannot evaluate {type(node).__name__}")


@dataclass
class Clause:
    clause_id: str
    text: str
    when: Expr
    charge_p: Expr | None  # charge in pence; None means "no charge, just a condition"


def compile_clause(raw: dict[str, Any], allowed_names: set[str]) -> Clause:
    for key in ("id", "text", "when"):
        if key not in raw:
            raise CompileError(f"clause missing {key!r}")
    charge = raw.get("charge_p")
    return Clause(
        clause_id=str(raw["id"]),
        text=str(raw["text"]),
        when=_parse(str(raw["when"]), allowed_names),
        charge_p=_parse(str(charge), allowed_names) if charge is not None else None,
    )


@dataclass
class Quote:
    total_p: int
    lines: list[tuple[str, int, str]]  # (clause_id, amount_p, clause text)

    def explain(self) -> str:
        if not self.lines:
            return "No clause applies. Nothing is owed under this contract."
        parts = [f"Clause {cid} ({text}): £{amt / 100:.2f}" for cid, amt, text in self.lines]
        return "\n".join(parts) + f"\nTotal owed: £{self.total_p / 100:.2f}"


@dataclass
class Contract:
    title: str
    variables: set[str]
    clauses: list[Clause]

    def quote(self, scenario: dict[str, Any]) -> Quote:
        missing = self.variables - set(scenario)
        if missing:
            raise KeyError(f"scenario is missing variables: {sorted(missing)}")
        lines: list[tuple[str, int, str]] = []
        for clause in self.clauses:
            if not clause.when.evaluate(scenario):
                continue
            if clause.charge_p is None:
                continue
            amount = clause.charge_p.evaluate(scenario)
            if not isinstance(amount, (int, float)) or amount < 0:
                raise CompileError(f"clause {clause.clause_id} produced an invalid charge")
            lines.append((clause.clause_id, int(round(amount)), clause.text))
        return Quote(total_p=sum(a for _, a, _ in lines), lines=lines)


def load_contract(path: str | Path) -> Contract:
    data = json.loads(Path(path).read_text())
    variables = set(data["variables"])
    clauses = [compile_clause(c, variables) for c in data["clauses"]]
    return Contract(title=data["title"], variables=variables, clauses=clauses)
