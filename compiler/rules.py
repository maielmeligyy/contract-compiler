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
import keyword
import operator
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

ALLOWED_FUNCS = {"min": min, "max": max, "abs": abs}
ALLOWED_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                  ast.Div: Fraction, ast.FloorDiv: operator.floordiv}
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
        try:
            return _eval(self.tree, env)
        except ZeroDivisionError as exc:
            raise CompileError(f"division by zero in {self.source!r}") from exc


def _parse(source: str, allowed_names: set[str], expected: type,
           kinds: dict[str, str]) -> Expr:
    if not isinstance(source, str) or not source.strip() or len(source) > 1024:
        raise CompileError("expected a non-empty expression of at most 1024 characters")
    source = source.strip()
    try:
        tree = ast.parse(source, mode="eval").body
    except SyntaxError as exc:
        raise CompileError(f"syntax error in {source!r}: {exc.msg}") from exc
    except RecursionError as exc:
        raise CompileError("expression too deep") from exc
    if sum(1 for _ in ast.walk(tree)) > 128:
        raise CompileError("expression too complex")
    names: set[str] = set()

    def check(node: ast.expr, want: type | None = None) -> type | None:
        # Legacy variable lists have no type information until evaluation.
        if isinstance(node, ast.Constant) and type(node.value) in (int, bool):
            kind = type(node.value)
        elif isinstance(node, ast.Name):
            if node.id not in allowed_names or node.id in ALLOWED_FUNCS:
                raise CompileError(f"unknown variable {node.id!r} in {source!r}")
            names.add(node.id)
            kind = {"bool": bool, "count": int, "int": int}.get(kinds.get(node.id))
        elif isinstance(node, ast.BinOp) and type(node.op) in ALLOWED_BINOPS:
            check(node.left, int)
            check(node.right, int)
            kind = int
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.Not)):
            kind = bool if isinstance(node.op, ast.Not) else int
            check(node.operand, kind)
        elif isinstance(node, ast.BoolOp):
            for value in node.values:
                check(value, bool)
            kind = bool
        elif isinstance(node, ast.Compare):
            left = check(node.left)
            for op, comp in zip(node.ops, node.comparators):
                if type(op) not in ALLOWED_CMPOPS:
                    raise CompileError("comparison not allowed")
                right = check(comp)
                _check_comparison(op, left, right)
                left = right
            kind = bool
        elif isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Name) and node.func.id in ALLOWED_FUNCS):
                raise CompileError(f"function not allowed in {source!r}")
            valid = len(node.args) == 1 if node.func.id == "abs" else len(node.args) >= 2
            if node.keywords or not valid:
                raise CompileError(f"invalid arguments to {node.func.id}")
            for arg in node.args:
                check(arg, int)
            kind = int
        else:
            raise CompileError(f"construct not allowed in {source!r}")
        if want and kind and kind is not want:
            raise CompileError(f"expected {want.__name__} expression in {source!r}")
        return kind

    check(tree, expected)
    return Expr(source=source, tree=tree, names=names)


def _check_comparison(op, left, right):
    if left and right and (left is bool) != (right is bool):
        raise CompileError("cannot compare booleans with numbers")
    if bool in (left, right) and not isinstance(op, (ast.Eq, ast.NotEq)):
        raise CompileError("booleans only support equality comparisons")


def _number(value):
    if type(value) not in (int, Fraction):
        raise CompileError("expected a number")
    return value


def _boolean(value):
    if type(value) is not bool:
        raise CompileError("expected a boolean")
    return value


def _eval(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.BinOp):
        return ALLOWED_BINOPS[type(node.op)](
            _number(_eval(node.left, env)), _number(_eval(node.right, env)))
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.USub):
            return -_number(_eval(node.operand, env))
        if isinstance(node.op, ast.Not):
            return not _boolean(_eval(node.operand, env))
        raise CompileError("unary operator not allowed")
    if isinstance(node, ast.BoolOp):
        vals = (_boolean(_eval(v, env)) for v in node.values)
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval(comp, env)
            _check_comparison(op, type(left), type(right))
            if not ALLOWED_CMPOPS[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        return ALLOWED_FUNCS[node.func.id](*[_number(_eval(a, env)) for a in node.args])
    raise CompileError(f"cannot evaluate {type(node).__name__}")


@dataclass
class Clause:
    clause_id: str
    text: str
    when: Expr
    charge_p: Expr | None  # charge in pence; None means "no charge, just a condition"


def compile_clause(raw: dict[str, Any], allowed_names: set[str],
                   kinds: dict[str, str] | None = None) -> Clause:
    if not isinstance(raw, dict):
        raise CompileError("expected a clause object")
    if "source" in raw or "reviewed" in raw:
        if raw.get("reviewed") is not True:
            raise CompileError("pending review")
        if not isinstance(raw.get("source"), str) or not raw["source"].strip():
            raise CompileError("missing source")
        if "charge_p" not in raw:
            raise CompileError("imported clauses need charge_p (use null for information only)")
    unknown = raw.keys() - {"id", "text", "when", "charge_p", "source", "reviewed"}
    if unknown:
        raise CompileError(f"unknown clause fields: {sorted(unknown)}")
    for key in ("id", "text", "when"):
        if key not in raw:
            raise CompileError(f"clause missing {key!r}")
    if type(raw["id"]) not in (str, int) or not str(raw["id"]).strip():
        raise CompileError("invalid clause id")
    if not isinstance(raw["text"], str) or not raw["text"].strip():
        raise CompileError("empty clause text")
    charge = raw.get("charge_p")
    return Clause(
        clause_id=str(raw["id"]).strip(),
        text=raw["text"],
        when=_parse(raw["when"], allowed_names, bool, kinds or {}),
        charge_p=_parse(str(charge) if type(charge) is int else charge,
                        allowed_names, int, kinds or {}) if charge is not None else None,
    )


@dataclass
class Quote:
    total_p: int
    lines: list[tuple[str, int, str]]  # (clause_id, amount_p, clause text)

    def explain(self) -> str:
        if not self.lines:
            return "No charge applies. Total owed: £0.00"
        parts = [f"Clause {cid} ({text}): £{amt // 100}.{amt % 100:02d}"
                 for cid, amt, text in self.lines]
        return "\n".join(parts) + f"\nTotal owed: £{self.total_p // 100}.{self.total_p % 100:02d}"


@dataclass
class Contract:
    title: str
    variables: set[str]
    clauses: list[Clause]
    kinds: dict[str, str] = field(default_factory=dict)

    def quote(self, scenario: dict[str, Any]) -> Quote:
        if not isinstance(scenario, dict):
            raise CompileError("expected a scenario object")
        missing = self.variables - set(scenario)
        if missing:
            raise KeyError(f"scenario is missing variables: {sorted(missing)}")
        if scenario.keys() - self.variables:
            raise CompileError("unexpected scenario variables")
        for name, value in scenario.items():
            kind = self.kinds.get(name)
            if (type(value) not in (int, bool) or value.bit_length() > 128
                    or (kind and (kind == "bool") != (type(value) is bool))
                    or (kind == "count" and value < 0)):
                raise CompileError(f"invalid value for {name}")
        lines: list[tuple[str, int, str]] = []
        for clause in self.clauses:
            try:
                if not _boolean(clause.when.evaluate(scenario)) or clause.charge_p is None:
                    continue
                amount = _number(clause.charge_p.evaluate(scenario))
                if amount < 0:
                    raise CompileError("negative charge")
                lines.append((clause.clause_id, round(amount), clause.text))
            except CompileError as exc:
                raise CompileError(f"clause {clause.clause_id}: {exc}") from exc
        return Quote(total_p=sum(a for _, a, _ in lines), lines=lines)


def read_json(path: str | Path) -> Any:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise CompileError(f"duplicate JSON field {key!r}")
            result[key] = value
        return result

    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


@dataclass
class Review:
    contract: Contract | None
    entries: list[str]
    errors: list[str]

    def explain(self) -> str:
        status = "Blocked" if self.errors else "Ready to quote"
        return "\n".join([*self.entries, status, *(f"- {e}" for e in self.errors)])


def review_contract(path: str | Path) -> Review:
    """Collect validation problems without executing any rules."""
    data = read_json(path)
    if not isinstance(data, dict):
        raise CompileError("expected a contract object")
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise CompileError("missing contract title")
    spec = data.get("variables")
    if not isinstance(spec, (list, dict)) or any(
        not isinstance(v, str) or not v.isascii() or not v.isidentifier()
        or keyword.iskeyword(v) or v in ALLOWED_FUNCS for v in spec
    ):
        raise CompileError("invalid variable declarations")
    names = set(spec)
    kinds = spec if isinstance(spec, dict) else {}
    if len(names) != len(spec) or any(k not in ("count", "int", "bool") for k in kinds.values()):
        raise CompileError("duplicate variable or invalid type")
    rows = data.get("clauses")
    if not isinstance(rows, list) or not rows:
        raise CompileError("expected a non-empty clauses list")
    entries = [title]
    if "imported_from" in data:
        if not isinstance(data["imported_from"], str) or not data["imported_from"].strip():
            raise CompileError("invalid source filename")
        entries.append(f"Source: {data['imported_from']}")
    entries.append(f"Variables: {spec}")
    errors = []
    clauses = []
    seen = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            errors.append(f"row {index}: expected an object")
            continue
        cid = str(row.get("id", "")).strip()
        label = f"clause {cid}" if cid else f"row {index}"
        if cid in seen:
            errors.append(f"{label}: duplicate id")
        seen.add(cid)
        if "imported_from" in data and "reviewed" not in row:
            row = dict(row, reviewed=False)
        charge = row.get("charge_p")
        formula = "information only" if charge is None else f"{charge} pence"
        entries.append(f"{label} [{row.get('source', 'manual')}] {row.get('text', '')}"
                       f"\n  when {row.get('when') or '(unset)'} -> {formula}")
        try:
            clauses.append(compile_clause(row, names, kinds))
        except CompileError as exc:
            errors.append(f"{label}: {exc}")
    contract = None if errors else Contract(title, names, clauses, kinds)
    return Review(contract, entries, errors)


def load_contract(path: str | Path) -> Contract:
    review = review_contract(path)
    if review.contract is None:
        raise CompileError("; ".join(review.errors))
    return review.contract
