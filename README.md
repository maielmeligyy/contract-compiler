# Contract Compiler

Turns contract clauses into checkable rules, then answers "what would I owe if...?"
questions with a trace of which clause produced each charge.

## Why it's built this way

Language models are good at reading clauses and bad at arithmetic that must be
exactly right. This project separates the two:

1. **Translation (LLM, next step):** a model converts each clause into a condition and
   a charge expression.
2. **Compilation (this repo, deterministic):** expressions are parsed and checked.
   Unknown variables, unsafe constructs and negative charges are rejected before any
   answer is given. Money is integer pence.
3. **Evaluation:** the rules run on a scenario. Every amount carries its clause id.

If the translation step invents a variable (`rent_p` instead of `monthly_rent_p`), the
compiler refuses it. The model can't produce a quote that silently uses a wrong number.

## Status

- Working: safe expression compiler, contract loader, traced quotes, 14 tests.
- Not yet built: the LLM translation step, and the translation eval (translated rules
  compared with human-written answers on a labelled set of real clauses).
- The example contract is illustrative and not legal advice.

## Run

```
python -m pytest -q tests
python examples/run_quotes.py
```

## Example output

```
## Leave now, 1 month notice, 3 months left
Clause 4.1 (Early departure: rent for up to two remaining months): £1200.00
Clause 4.2 (Short notice surcharge: £150 if notice is under two months): £150.00
Total owed: £1350.00
```
