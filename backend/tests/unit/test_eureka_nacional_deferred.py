"""Deferred-by-lot state derived from existing persistent records (offline, synthetic runs)."""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_budget as budget
import eureka_nacional_panel as panel
import eureka_nacional_ui_documents as flows
from licitaciones_freshness import BOGOTA

NOW = datetime(2026, 11, 29, 2, tzinfo=BOGOTA)
POLICY = budget.BudgetPolicy(version="test", limit_cop=30_000_000)


def notice(number, *, source="secop2", sampled=True, hours=96):
    identity = f"CO1.NTC.{number}" if source == "secop2" else f"secop1:26-13-{number}"
    return {
        "process_reference": f"ref:{number}",
        "source": source,
        "source_identity": identity,
        "entity_name": f"Entidad {number}",
        "object": "Suministro de elementos de papelería y útiles de oficina",
        "deadline_at": (NOW + timedelta(hours=hours)).isoformat(),
        "amount": "475384",
        "excluded_reason": None,
        "sampled": sampled,
        "inventory_capable": source == "secop2",
    }


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def records(root, now=NOW):
    result = panel.consolidate(root, now=now, reviews=[], budget_policy=POLICY)
    return result, {r["key"]: r for r in result["records"]}


def discovery(root, name, cutoff, processes):
    write(root / name / "processes.json", {"cutoff": cutoff, "processes": processes})


def test_a_selected_process_left_out_of_an_executed_inventory_lot_is_deferred(tmp_path):
    root = tmp_path / "runs"
    # Like Cocorná: selected in the run, but the executed lot took eight others.
    discovery(
        root,
        "en01-a",
        "2026-11-28T10:06:00-05:00",
        [notice(n) for n in range(1, 10)] + [notice(14853902, source="secop1")],
    )
    write(
        root / "en01-inv_a" / "inventory_plan.json",
        {
            "source_run": "en01-a",
            "items": [{"source_identity": f"CO1.NTC.{n}"} for n in range(1, 9)],
        },
    )
    _, by_key = records(root)

    assert by_key["CO1.NTC.9"]["deferred_by_lot"] == "lote_de_inventario:en01-a"
    assert by_key["CO1.NTC.9"]["pending_reason"] == "diferido_por_limite_del_lote"
    assert by_key["CO1.NTC.1"]["deferred_by_lot"] is None
    # SECOP I is not deferred by the SECOP II lot: it needs assisted acquisition.
    assert by_key["secop1:26-13-14853902"]["pending_reason"] == "secop1_inventario_pendiente"


def test_deferred_from_a_started_flow_survive_a_new_search_and_keep_their_dates(tmp_path):
    root = tmp_path / "runs"
    discovery(root, "en01-a", "2026-11-28T10:06:00-05:00", [notice(n) for n in range(1, 13)])
    write(
        root / panel.PANEL_DIR / panel.FLOWS_DIR / "20261129T010000.json",
        {
            "flow_id": "20261129T010000",
            "plan": {
                "deferred": [
                    {"key": f"CO1.NTC.{n}", "reason": "limite_operativo_del_lote"}
                    for n in range(9, 13)
                ]
            },
        },
    )
    # A later search observes some of them again and brings new processes.
    discovery(
        root,
        "en01-b",
        "2026-11-29T01:30:00-05:00",
        [notice(n) for n in range(10, 13)] + [notice(n) for n in range(20, 25)],
    )
    result, by_key = records(root)

    for n in range(9, 13):
        record = by_key[f"CO1.NTC.{n}"]
        assert record["pending_reason"] == "diferido_por_limite_del_lote"
        assert record["first_seen_at"] == "2026-11-28T10:06-05:00"  # never "new" again
        assert record["new_in_latest_run"] is False
    plan = flows.build_plan(result, NOW)
    planned = [i["key"] for i in plan["items"]]
    assert set(planned[:4]) == {f"CO1.NTC.{n}" for n in range(9, 13)}  # before new ones
    # One authorization covers the whole eligible set, in technical batches of eight.
    assert len(planned) == 17
    assert [i["batch"] for i in plan["items"]] == [1] * 8 + [2] * 8 + [3]


def test_the_lot_proposal_deferred_list_also_counts(tmp_path):
    root = tmp_path / "runs"
    discovery(root, "en01-a", "2026-11-28T10:06:00-05:00", [notice(1, sampled=False)])
    write(
        root / panel.PANEL_DIR / panel.NEXT_LOT_FILE,
        {"lots": [{"kind": "secop2_inventory", "deferred": ["CO1.NTC.1"]}]},
    )
    _, by_key = records(root)

    assert by_key["CO1.NTC.1"]["deferred_by_lot"] == "propuesta_de_lote"
