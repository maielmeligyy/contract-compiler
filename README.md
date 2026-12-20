# Contract Compiler

Run a what-if scenario against a set of local, human-written rules. Each charge
links back to a clause ID and its text. The examples use fictional terms and
GBP. They illustrate the calculations and provide no legal advice.

Open `index.html` in a browser for a local calculator covering the two fictional examples. The browser implements the example formulas directly. Use the Python CLI for source review, validation and other rules.

## Run the examples

Use Python 3.12 or 3.13 from the repository root. These PowerShell commands
create an isolated environment alongside the apps directory. On macOS or Linux
use the environment's `bin/python` in place of `Scripts/python.exe`.

```powershell
python -m venv ../../contractenv
$py = "../../contractenv/Scripts/python.exe"
& $py -m pip install -r requirements.txt
& $py examples/run_quotes.py
& $py -m compiler review examples/subscription.json
& $py -m compiler quote examples/subscription.json examples/cancel.json
& $py -m compiler quote examples/subscription.json examples/cancel.json --json
& $py -m unittest discover -s tests -v
```

The tenancy examples give **£1,350**, **£1,200** and **£0**. Two months of
notice waives only the short-notice surcharge. In the subscription example,
cancelling on day 14 with eight months left costs half the remaining fees
capped at three £20 monthly payments. Two extra seats cost £10, for **£70**
in total. Change `days_since_signup` to 13 and only the £10 seat charge remains.

JSON output contains `total_p` and `lines`. Each line is an array of clause ID,
integer pence and original clause text. A zero charge stays in the trace.
Informational clauses appear in review only.

## Import and review a document

```powershell
& $py -m compiler extract examples/terms.txt
& $py -m compiler import examples/terms.txt draft.json
& $py -m compiler review draft.json
```

The first review **should be blocked**. Import saves the source filename and
a location for each non-empty block. The draft holds a copy of the extracted
text and refuses to overwrite an existing file. Choose a fresh output path
for subsequent imports. Substitute a local PDF or DOCX path for the text
file to use the same workflow.

1. Read the source alongside the draft. Correct extraction errors and join
   wrapped lines where needed. Keep the source locations and unique IDs.
2. Declare the inputs in `variables`, for example `{"extra_seats": "count"}`.
3. For the seat fee, set `when` to `"extra_seats > 0"` and `charge_p` to
   `"500 * extra_seats"`. For a billing note, use `"True"` and `null`.
4. Set `reviewed` to `true` on each verified block. Run review again. Review
   lists the source, text, condition and formula, and reports clause errors.
   Loading an imported contract requires every block to pass review.

Compare your edits with the complete worked example. Two seats cost **£10**.

```powershell
& $py -m compiler review examples/reviewed.json
& $py -m compiler quote examples/reviewed.json examples/seats.json
```

Exit status is 0 on success, 1 for a review with clause issues and 2 for
command, input, contract structure or evaluation errors.

## Rule format

A contract has a title, variables and a non-empty list of clauses. Each clause
has `id`, `text`, a boolean expression in `when` and an optional `charge_p`.
A null charge is informational. Hand-written rules may omit the charge,
but imported rules must specify it. Use `"0"` for an explicit waiver.

- Variable names are ASCII Python identifiers. Use `count` for non-negative
  integers including pence, `int` for signed integers and `bool` for flags.
  Legacy lists of names still work with runtime type checks. Supply exactly
  the declared variables. Integer inputs are limited to 128 bits in magnitude.
- Expressions support integers, `True`, `False`, comparisons, short-circuit
  `and` and `or`, `not`, arithmetic (`+ - * / //`), `min`, `max` and `abs`.
  The evaluator walks a restricted Python syntax tree. Expressions are limited
  to 1,024 characters and 128 syntax nodes.
- Division uses exact fractions. Each applied charge rounds once to the
  nearest penny, ties to even. Floor division rounds down. Negative charges
  and division by zero fail the quote with a clause ID.

## Scope and tests

Parsing and quoting JSON use the standard library. PDF extraction uses pypdf
and DOCX extraction uses python-docx. No network service or model runs during
import, review or quoting. Use trusted local inputs. The tests build synthetic
files in temporary directories. CI can also run `python -m pytest -q tests`.

- TXT uses UTF-8. PDF and TXT split by extracted line. Encrypted PDFs and PDFs
  with any textless page are rejected. There is no OCR. Check reading order
  and missing content in scans, columns and mixed image/text pages.
- DOCX reads body paragraphs and top-level table rows in order. Headers,
  footers, tracked changes, nested tables and text boxes can be missed.
- People translate text into rules. Review checks syntax and approval flags.
  It cannot verify that wording, business logic or legal interpretation agree.
  Flags are editable and must be revisited after changes. Test boundary
  scenarios before relying on a calculation.
