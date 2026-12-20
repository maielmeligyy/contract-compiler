"""Print worked what-if answers for the example tenancy contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compiler import load_contract  # noqa: E402

c = load_contract(Path(__file__).with_name("tenancy.json"))
cases = {
    "Leave now, 1 month notice, 3 months left": dict(months_remaining=3, monthly_rent_p=60000, notice_months=1, leaves_early=True, deposit_p=50000),
    "Leave with 2 months notice, 3 months left": dict(months_remaining=3, monthly_rent_p=60000, notice_months=2, leaves_early=True, deposit_p=50000),
    "Stay to end of term": dict(months_remaining=0, monthly_rent_p=60000, notice_months=0, leaves_early=False, deposit_p=50000),
}
for name, s in cases.items():
    print(f"\n## {name}\n{c.quote(s).explain()}")
