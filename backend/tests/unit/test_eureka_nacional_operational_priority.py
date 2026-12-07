"""Operational priority of the document work (decided 07-12-2026), simulated offline:
24–72 h first, then 3–7 days, more than 7 days, 6–24 h; within 6 h only by explicit urgent
selection; without a closing date last. Nothing is executed."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import eureka_nacional_ui_documents as flows
from test_eureka_nacional_ui_documents import (
    NOW,
    READY,
    keys,
    make_flow,
    plan_for,
    record,
    wait,
)


def undated(number, **extra):
    return record(number, deadline_at=None, validity="unknown", view="validity_review", **extra)


BANDS = [
    record(1, hours=3),  # within 6 h
    record(2, hours=12),  # 6–24 h
    record(3, hours=30),  # 24–72 h
    record(4, hours=100),  # 3–7 days
    record(5, hours=200),  # more than 7 days
    undated(6),  # closing date unknown
]


def test_bands_follow_the_operational_order_and_nothing_is_lost():
    plan = plan_for(BANDS)

    assert keys(plan["items"]) == ["CO1.NTC.3", "CO1.NTC.4", "CO1.NTC.5", "CO1.NTC.2", "CO1.NTC.6"]
    assert keys(plan["urgent_selectable"]) == ["CO1.NTC.1"]
    assert plan["urgent_selectable"][0]["stage"] == "inventario"
    planned = keys(plan["items"] + plan["urgent_selectable"] + plan["manual"] + plan["excluded"])
    assert sorted(planned) == sorted(keys(BANDS))
    assert plan["counts"]["pending_eligible"] == len(BANDS)
    assert plan["counts"]["urgent_selectable"] == 1


def test_closer_day_first_then_commercial_a_before_b_then_time():
    records = [
        record(1, hours=50, commercial={"priority": "B"}),
        record(2, hours=52, commercial={"priority": "A"}),  # same closing day as 1
        record(3, hours=30, commercial={"priority": "B"}),  # earlier day
    ]
    assert keys(plan_for(records)["items"]) == ["CO1.NTC.3", "CO1.NTC.2", "CO1.NTC.1"]


def test_the_first_batch_never_goes_to_processes_closing_within_6_hours():
    urgent = [record(n, hours=1 + n / 10) for n in range(1, 10)]
    margin = [record(n, hours=40 + n) for n in range(20, 30)]
    plan = plan_for(urgent + margin)

    first = [i for i in plan["items"] if i["batch"] == 1]
    assert len(first) == flows.MAX_PROCESSES
    assert {i["key"] for i in first} <= set(keys(margin))
    assert not any(i["closing_soon"] for i in plan["items"])
    assert len(plan["urgent_selectable"]) == 9


def test_secop1_inventory_follows_the_same_order():
    records = [
        record(1, source="secop1", hours=2),
        record(2, source="secop1", hours=10),
        record(3, source="secop1", hours=40),
        record(4, source="secop1", hours=150),
    ]
    plan = plan_for(records)

    # One lot per band (a lot never mixes a near closing with a later one), in band order.
    assert [lot["constancias"] for lot in plan["secop1_lots"]] == [
        ["26-13-3"],
        ["26-13-4"],
        ["26-13-2"],
    ]
    assert keys(plan["urgent_selectable"]) == ["secop1:26-13-1"]
    assert plan["urgent_selectable"][0]["stage"] == "inventario_secop1"


def test_the_run_scope_uses_the_same_order():
    panel = {
        "records": BANDS,
        "latest_discovery": {"run": "en01-new", "new_candidates": keys(BANDS)},
    }
    plan = flows.build_plan(panel, NOW, "run")

    assert keys(plan["items"]) == ["CO1.NTC.3", "CO1.NTC.4", "CO1.NTC.5", "CO1.NTC.2", "CO1.NTC.6"]
    assert keys(plan["urgent_selectable"]) == ["CO1.NTC.1"]


def test_an_urgent_plan_covers_only_the_selected_urgent_processes():
    records = [record(1, hours=3), record(2, hours=4), record(3, hours=30)]
    panel = {"records": records}

    chosen = flows.build_plan(panel, NOW, "urgent", ["CO1.NTC.2", "CO1.NTC.3", "CO1.NTC.99"])
    assert keys(chosen["items"]) == ["CO1.NTC.2"]  # not urgent or unknown: ignored
    assert chosen["items"][0]["closing_soon"] is True
    assert chosen["urgent_selectable"] == []
    assert flows.build_plan(panel, NOW, "urgent", [])["items"] == []
    other = flows.build_plan(panel, NOW, "urgent", ["CO1.NTC.1", "CO1.NTC.2"])
    assert other["plan_sha256"] != chosen["plan_sha256"]


def test_selected_keys_are_plain_bounded_strings():
    assert flows.selected_keys("CO1.NTC.1") == []
    assert flows.selected_keys(["CO1.NTC.2", 7, "", "x" * 65, "CO1.NTC.2", "CO1.NTC.1"]) == [
        "CO1.NTC.1",
        "CO1.NTC.2",
    ]
    assert len(flows.selected_keys([f"k{n}" for n in range(200)])) == flows.MAX_SELECTED_KEYS


def test_an_urgent_confirmation_is_bound_to_its_selection(tmp_path, monkeypatch):
    records = [record(1, hours=3), record(2, hours=4), record(3, hours=30)]
    flow, executor, _, _ = make_flow(tmp_path, records, check=READY, monkeypatch=monkeypatch)

    general = flow.readiness()
    assert keys(general["plan"]["items"]) == ["CO1.NTC.3"]
    assert keys(general["plan"]["urgent_selectable"]) == ["CO1.NTC.1", "CO1.NTC.2"]

    result = flow.readiness("urgent", ["CO1.NTC.2"])
    assert keys(result["plan"]["items"]) == ["CO1.NTC.2"]
    assert flow.start(result["confirmation_id"])["started"] is True
    wait(flow)
    inventory = next(args for _, args in executor.calls if args[0] == "plan")
    assert "CO1.NTC.2" in inventory
    assert "CO1.NTC.1" not in inventory
    assert "CO1.NTC.3" not in inventory


def test_secop1_lots_from_different_runs_are_ordered_by_their_processes():
    records = [
        record(1, source="secop1", hours=40),
        record(2, source="secop1", hours=10),  # 6–24 h, same run as 1
        record(3, source="secop1", hours=200, last_seen_run="en01-other"),
    ]
    plan = plan_for(records)

    assert [lot["constancias"] for lot in plan["secop1_lots"]] == [
        ["26-13-1"],
        ["26-13-3"],
        ["26-13-2"],
    ]


def test_urgent_ones_are_listed_by_closest_closing_regardless_of_commercial_priority():
    records = [
        record(1, hours=5, commercial={"priority": "A"}),
        record(2, hours=1, commercial={"priority": "B"}),
    ]
    assert keys(plan_for(records)["urgent_selectable"]) == ["CO1.NTC.2", "CO1.NTC.1"]
