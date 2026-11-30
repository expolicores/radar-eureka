"""Commercial budget policy of Eureka Nacional (configurable, offline, no provider access).

Only processes whose official budget is strictly below the configured limit are commercial
opportunities. A missing, non-numeric or non-positive budget is never read as zero: it stays
``unknown`` (to verify). The policy only classifies; it never deletes records, documents or
human reviews, and the reason stays visible and queryable.
"""

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

DEFAULT_POLICY = Path(__file__).resolve().parents[1] / "config" / "eureka_nacional_budget.v1.json"
ELIGIBLE, OVER_LIMIT, UNKNOWN = "eligible", "over_limit", "unknown"
THOUSANDS_DOTS = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
THOUSANDS_COMMAS = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")


@dataclass(frozen=True)
class BudgetPolicy:
    version: str
    limit_cop: int


def load_budget_policy(path=DEFAULT_POLICY):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    limit = data["max_budget_exclusive_cop"]
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        raise ValueError("max_budget_exclusive_cop debe ser un entero COP positivo.")
    return BudgetPolicy(version=data["version"], limit_cop=limit)


def parse_amount(value):
    """Official budget in whole COP, or None when it is missing or not reliable."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip().replace("$", "").replace("COP", "").replace(" ", "")
    if not text:
        return None
    if THOUSANDS_DOTS.fullmatch(text):
        text = text.replace(".", "")
    elif THOUSANDS_COMMAS.fullmatch(text):
        text = text.replace(",", "")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    return int(amount)  # COP: whole pesos, never float


def assess_budget(policy, value):
    amount = parse_amount(value)
    status = UNKNOWN if amount is None else ELIGIBLE if amount < policy.limit_cop else OVER_LIMIT
    return {
        "status": status,
        "amount_cop": amount,
        "limit_cop": policy.limit_cop,
        "policy": policy.version,
    }


def operational(assessment):
    """Eligible or still to verify; only a known budget at or above the limit is excluded."""
    return (assessment or {}).get("status") != OVER_LIMIT
