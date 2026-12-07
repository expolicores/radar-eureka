"""Bounded authorization «secop2_lotes»: only SECOP II, only the processes listed, at most N
technical batches, applied by the backend. Simulated offline: no browser, no download."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import eureka_nacional_ui_documents as flows
from test_eureka_nacional_ui_documents import NOW, READY, keys, make_flow, record, wait

BOUNDED = flows.BOUNDED


def queue():
    secop2 = [record(n, hours=30 + n) for n in range(1, 21)]
    secop1 = [record(n, source="secop1", hours=30 + n) for n in range(1, 4)]
    return secop2, secop1


def bounded(records, selected, batches=2):
    return flows.build_plan({"records": records}, NOW, BOUNDED, selected, batches)


def test_only_the_listed_secop2_processes_in_at_most_n_batches():
    secop2, secop1 = queue()
    chosen = keys(secop2[:16])
    plan = bounded(secop2 + secop1, chosen)

    assert keys(plan["items"]) == chosen
    assert [i["batch"] for i in plan["items"]] == [1] * 8 + [2] * 8
    assert plan["batches"] == 2
    assert plan["secop1_lots"] == []
    assert plan["authorized"]["secop1_inventory_processes"] == 0
    assert plan["authorized"]["secop1_document_downloads"] == 0
    assert plan["authorization"] == {
        "source": "secop2",
        "max_batches": 2,
        "selected": sorted(chosen),
        "omitted": [],
    }


def test_a_process_no_longer_eligible_is_reported_and_never_replaced():
    secop2, _ = queue()
    chosen = keys(secop2[:16])
    secop2[3] = {**secop2[3], "budget": {"status": "over_limit", "amount_cop": 31_000_000}}
    secop2[5] = {**secop2[5], "analysis": {"finding": "uncertain"}, "pending_reason": None}
    plan = bounded(secop2, chosen)

    assert len(plan["items"]) == 14
    assert set(keys(plan["items"])) <= set(chosen)  # never a process outside the list
    assert plan["authorization"]["omitted"] == [
        {"key": "CO1.NTC.4", "reason": "cuantia_igual_o_superior_al_limite"},
        {"key": "CO1.NTC.6", "reason": "ya_no_pendiente"},  # already analysed: not repeated
    ]


def test_secop1_urgent_and_excess_processes_are_omitted_with_their_reason():
    secop2, secop1 = queue()
    soon = record(99, hours=3)
    chosen = [*keys(secop2[:17]), secop1[0]["key"], soon["key"]]
    plan = bounded(secop2 + secop1 + [soon], chosen)

    assert len(plan["items"]) == 16
    assert plan["secop1_lots"] == []
    omitted = {o["key"]: o["reason"] for o in plan["authorization"]["omitted"]}
    assert omitted == {
        "CO1.NTC.17": "excede_los_lotes_autorizados",
        secop1[0]["key"]: "fuente_no_autorizada",
        "CO1.NTC.99": flows.URGENT_SELECTION,
    }


def test_the_confirmation_is_bound_to_the_list_and_the_number_of_batches():
    secop2, _ = queue()
    chosen = keys(secop2[:16])
    two = bounded(secop2, chosen, 2)
    assert bounded(secop2, chosen, 1)["plan_sha256"] != two["plan_sha256"]
    assert bounded(secop2, chosen[:15], 2)["plan_sha256"] != two["plan_sha256"]
    assert len(bounded(secop2, chosen, 1)["items"]) == 8


def test_bounded_batches_accepts_only_small_integers():
    assert flows.bounded_batches("2") == 1
    assert flows.bounded_batches(True) == 1
    assert flows.bounded_batches(0) == 1
    assert flows.bounded_batches(2) == 2
    assert flows.bounded_batches(99) == flows.MAX_AUTHORIZED_BATCHES


def test_after_the_second_batch_nothing_else_runs(tmp_path, monkeypatch):
    secop2, secop1 = queue()
    chosen = keys(secop2[:16])
    flow, executor, _, _ = make_flow(
        tmp_path, secop2 + secop1, check=READY, monkeypatch=monkeypatch
    )

    result = flow.readiness(BOUNDED, chosen, 2)
    assert result["ready"] is True  # the Edge session is still verified
    assert result["plan"]["authorization"]["max_batches"] == 2
    assert flow.start(result["confirmation_id"])["started"] is True
    final = wait(flow)

    assert final["status"] == "finalizada"  # stops by itself, no operator action
    assert [b["batch"] for b in final["batch_results"]] == [1, 2]
    scripts = [script for script, _ in executor.calls]
    assert "eureka_nacional_en01.py" not in scripts  # no SECOP I inventory
    planned = [
        args
        for script, args in executor.calls
        if script == "eureka_nacional_inventory_batch.py" and args[0] == "plan"
    ]
    assert len(planned) == 2  # exactly two technical batches
    identities = [a for args in planned for a in args if a.startswith("CO1.NTC.")]
    assert sorted(identities) == sorted(chosen)
    # The last step is the panel refresh of batch 2: no third batch, no SECOP I step after it.
    assert final["steps"][-1]["name"] == "panel"
    flat = " ".join(a for _, args in executor.calls for a in args)
    assert "CO1.NTC.17" not in flat
    assert "secop1" not in flat
