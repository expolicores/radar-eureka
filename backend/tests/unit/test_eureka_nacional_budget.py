"""Commercial budget policy (< configured limit): offline, synthetic runs."""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_budget as budget
import eureka_nacional_panel as panel
from licitaciones_freshness import BOGOTA

NOW = datetime(2026, 11, 30, 9, tzinfo=BOGOTA)
POLICY = budget.BudgetPolicy(version="test", limit_cop=30_000_000)


@pytest.mark.parametrize(
    ("value", "status", "amount"),
    [
        ("29999999", "eligible", 29_999_999),
        ("30000000", "over_limit", 30_000_000),
        ("30000000.00", "over_limit", 30_000_000),
        ("5.500.000", "eligible", 5_500_000),
        ("$ 12,000,000", "eligible", 12_000_000),
        ("0", "unknown", None),
        ("", "unknown", None),
        (None, "unknown", None),
        ("no informado", "unknown", None),
        ("-5", "unknown", None),
    ],
)
def test_limit_is_strict_and_unknown_is_never_zero(value, status, amount):
    result = budget.assess_budget(POLICY, value)

    assert result["status"] == status
    assert result["amount_cop"] == amount
    assert result["amount_cop"] is None or isinstance(result["amount_cop"], int)


def test_the_limit_comes_from_configuration(tmp_path):
    default = budget.load_budget_policy()
    assert default.limit_cop == 30_000_000
    custom = tmp_path / "budget.json"
    custom.write_text(json.dumps({"version": "x", "max_budget_exclusive_cop": 50_000_000}))
    policy = budget.load_budget_policy(custom)

    assert budget.assess_budget(policy, "45000000")["status"] == "eligible"
    custom.write_text(json.dumps({"version": "x", "max_budget_exclusive_cop": 2.5}))
    with pytest.raises(ValueError, match="entero COP positivo"):
        budget.load_budget_policy(custom)


def notice(number, amount, *, deadline=48):
    identity = f"CO1.NTC.{number}"
    return {
        "process_reference": f"ref:{number}",
        "source": "secop2",
        "source_identity": identity,
        "entity_name": f"Entidad {number}",
        "object": "Suministro de elementos de papelería y útiles de oficina",
        "deadline_at": (NOW + timedelta(hours=deadline)).isoformat(),
        "amount": amount,
        "excluded_reason": None,
    }


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_panel_excludes_over_limit_keeps_unknown_and_human_decisions(tmp_path):
    root = tmp_path / "runs"
    write(
        root / "en01-a" / "processes.json",
        {
            "cutoff": "2026-11-30T08:00:00-05:00",
            "processes": [
                notice(1, "29999999"),
                notice(2, "30000000"),
                notice(3, "0"),
                notice(4, "48573118"),  # reviewed by a human: stays where it was
            ],
        },
    )
    reviews = [
        {
            "identifiers": ["CO1.NTC.4"],
            "observation": "experience_requirement_found",
            "review_id": "r4",
            "system_verified": False,
        }
    ]
    result = panel.consolidate(root, now=NOW, reviews=reviews, budget_policy=POLICY)
    records = {r["key"]: r for r in result["records"]}

    assert records["CO1.NTC.1"]["view"] == "open"
    assert records["CO1.NTC.1"]["budget"]["status"] == "eligible"
    assert records["CO1.NTC.2"]["view"] == "excluded"
    assert records["CO1.NTC.2"]["exclusion_reasons"] == ["cuantia_igual_o_superior_al_limite"]
    assert records["CO1.NTC.2"]["budget"]["amount_cop"] == 30_000_000  # still queryable
    assert records["CO1.NTC.3"]["view"] == "open"
    assert records["CO1.NTC.3"]["budget"]["status"] == "unknown"
    # Reviewed but over the limit: out of the operational lists, human label unchanged.
    assert records["CO1.NTC.4"]["view"] == "excluded"
    assert records["CO1.NTC.4"]["group"] == "human_requirement"
    assert records["CO1.NTC.4"]["human_reviews"] == reviews
    assert records["CO1.NTC.4"]["budget"]["status"] == "over_limit"
    # New in the latest run only when commercially operational.
    assert records["CO1.NTC.1"]["new_in_latest_run"] is True
    assert records["CO1.NTC.2"]["new_in_latest_run"] is False
    assert records["CO1.NTC.3"]["new_in_latest_run"] is True
    assert result["latest_discovery"]["new_identities"] == 4
    assert result["budget_policy"] == {"version": "test", "limit_cop": 30_000_000}
