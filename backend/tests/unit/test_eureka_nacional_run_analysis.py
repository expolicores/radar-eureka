"""«Analizar documentos de esta corrida»: grouped confirmation, simulated end to end."""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import eureka_nacional_panel as panel
import eureka_nacional_ui_documents as flows
from test_eureka_nacional_ui_documents import NO_HUMAN, NOW, READY, FakeExecutor, record

RUN = "en01-new"


def new(number, *, source="secop2", hours=72, priority="A", **extra):
    base = record(number, source=source, hours=hours, **extra)
    base["commercial"] = {"priority": priority}
    if source == "secop1":
        base.setdefault("pending_reason", "secop1_inventario_pendiente")
    return base


def panel_of(records):
    return {
        "records": records,
        "latest_discovery": {"run": RUN, "new_candidates": [r["key"] for r in records]},
    }


def run_plan(records):
    return flows.build_plan(panel_of(records), NOW, "run")


def test_one_authorization_covers_the_whole_set_in_batches_of_eight():
    records = [new(n, hours=40 + n, priority="B" if n % 2 else "A") for n in range(1, 31)]
    plan = run_plan(records)

    # The whole finite set (30) is authorized at once, processed in technical batches.
    assert len(plan["items"]) == 30
    assert plan["batches"] == 4
    assert [sum(i["batch"] == b for i in plan["items"]) for b in (1, 2, 3, 4)] == [8, 8, 8, 6]
    assert plan["deferred"] == []
    # Same closing day: A before B.
    first_day = [
        i for i in plan["items"] if i["deadline_at"][:10] == plan["items"][0]["deadline_at"][:10]
    ]
    priorities = [i["commercial_priority"] for i in first_day]
    assert priorities == sorted(priorities)
    assert plan["authorized"]["secop2_processes"] == 30
    assert plan["authorized"]["secop2_document_downloads_max"] == 30
    # Each technical batch: one bootstrap plus the per-process inventory page ceiling.
    assert plan["authorized"]["secop2_inventory_credits_max"] == 3 * (1 + 10 * 8) + (1 + 10 * 6)
    assert plan["authorized"]["secop2_inventory_credits_expected"] == 3 * 17 + 13


def test_the_authorization_ceiling_is_only_a_runaway_guard(monkeypatch):
    monkeypatch.setattr(flows, "AUTHORIZATION_CEILING", 10)
    plan = run_plan([new(n) for n in range(1, 13)])

    assert len(plan["items"]) == 10
    assert {d["reason"] for d in plan["deferred"]} == {"limite_de_seguridad_de_la_autorizacion"}


def test_run_scope_excludes_reviewed_analysed_over_budget_and_closed_and_lists_urgent_apart():
    records = [
        new(1),
        new(2, human={**NO_HUMAN, "reviewed": True}),
        new(3, analysis={"finding": "uncertain"}, pending_reason=None),
        new(4, budget={"status": "over_limit", "amount_cop": 31_000_000}),
        new(5, hours=4),
        new(6, validity="closed", hours=-2),
    ]
    plan = run_plan(records)
    excluded = {e["key"]: e["reason"] for e in plan["excluded"]}

    # Closing within 6 h: never excluded silently, but outside the automatic batches; it is
    # listed as urgent and only analysed if selected expressly.
    assert [i["key"] for i in plan["items"]] == ["CO1.NTC.1"]
    assert [(u["key"], u["reason"]) for u in plan["urgent"]] == [
        ("CO1.NTC.5", "seleccion_manual_urgente")
    ]
    assert plan["urgent"][0]["closing_soon"] is True
    assert plan["urgent"][0]["url"]
    assert excluded == {
        "CO1.NTC.2": "revision_humana_registrada",
        "CO1.NTC.3": "evidencia_documental_ya_disponible",
        "CO1.NTC.4": "cuantia_igual_o_superior_al_limite",
        "CO1.NTC.6": "cerrado",
    }


def test_secop1_without_inventory_goes_to_inventory_lots_of_five():
    secop1 = [new(14853000 + n, source="secop1", last_seen_run=RUN) for n in range(12)]
    inventoried = new(
        14859999,
        source="secop1",
        documents_status="rector_pendiente",
        inventory="complete",
        pending_reason="requiere_adquisicion_asistida",
    )
    plan = run_plan([*secop1, inventoried])

    assert [len(lot["constancias"]) for lot in plan["secop1_lots"]] == [5, 5, 2]
    assert plan["secop1_lots"][0]["constancias"][0] == "26-13-14853000"
    assert plan["authorized"]["secop1_inventory_credits_max"] == 12
    assert plan["authorized"]["secop1_document_downloads"] == 0
    # Inventoried is not acquired: it waits for assisted acquisition.
    assert plan["manual"][0]["reason"] == "requiere_adquisicion_asistida"
    assert plan["needs_session"] is True


def test_every_secop1_without_inventory_enters_the_authorization_in_lots_of_five():
    secop1 = [new(14853000 + n, source="secop1") for n in range(17)]
    plan = run_plan(secop1)

    assert [len(lot["constancias"]) for lot in plan["secop1_lots"]] == [5, 5, 5, 2]
    assert plan["deferred"] == []
    assert plan["authorized"]["secop1_inventory_credits_max"] == 17


# ---------------------------------------------------------------- execution


def make(tmp_path, records, monkeypatch, **executor):
    root = tmp_path / "runs"
    (root / RUN).mkdir(parents=True)
    (root / RUN / "processes.json").write_text(json.dumps({"recent_days": 3}))
    path = root / panel.PANEL_DIR / "panel.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(panel_of(records)), encoding="utf-8")
    fake = FakeExecutor(root, **executor)
    after = [
        {
            **r,
            "inventory": "complete",
            "documents": [{"document_id": f"d{r['key']}", "role": "primary", "extension": "pdf"}],
            "runs": [*r["runs"], {"run": "en01-inv_x", "scope": "inventory_batch"}],
        }
        for r in records
    ]
    monkeypatch.setattr(
        flows.targeted, "preview_plan", lambda source, ids, **_: (ids, "doc-h", None)
    )
    monkeypatch.setattr(
        flows.runner, "secop1_recovery_digest", lambda source, constancias, **_: ("s1-h", {})
    )
    refreshes = []
    flow = flows.DocumentFlow(
        root,
        execute=fake,
        check=lambda: READY,
        refresh=lambda: refreshes.append(1),
        consolidate=lambda: {"records": after},
        now=lambda: NOW,
    )
    return flow, fake, refreshes, root


def wait(flow, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = flow.status()
        if not state["active"] and state["flow"] and state["flow"].get("finished_at"):
            return state["flow"]
        time.sleep(0.02)
    raise AssertionError("no terminó")


def identities_inventoried(fake):
    return [
        a
        for s, args in fake.calls
        if s == "eureka_nacional_inventory_batch.py" and args[0] == "plan"
        for a in args
        if a.startswith("CO1.NTC.")
    ]


def test_three_batches_run_in_order_with_a_panel_refresh_after_each(tmp_path, monkeypatch):
    records = [new(n, hours=40 + n) for n in range(1, 21)]
    flow, fake, _refreshes, _ = make(tmp_path, records, monkeypatch)
    ready = flow.readiness("run")

    assert flow.start(ready["confirmation_id"])["started"] is True
    result = wait(flow)

    assert result["status"] == "finalizada"
    assert [b["batch"] for b in result["batch_results"]] == [1, 2, 3]
    plans = [
        args
        for s, args in fake.calls
        if s == "eureka_nacional_inventory_batch.py" and args[0] == "plan"
    ]
    assert len(plans) == 3
    # Never more than what the confirmation showed.
    assert sorted(identities_inventoried(fake)) == sorted(i["key"] for i in ready["plan"]["items"])
    assert len(identities_inventoried(fake)) == 20
    assert sum(1 for s in result["steps"] if s["name"] == "panel") >= 3


def test_session_lost_between_batches_pauses_safely(tmp_path, monkeypatch):
    records = [new(n, hours=40 + n) for n in range(1, 21)]
    flow, fake, _, _ = make(tmp_path, records, monkeypatch, session_lost_from=2)
    flow.start(flow.readiness("run")["confirmation_id"])
    result = wait(flow)

    assert result["status"] == "pausada"
    assert result["pause_reason"].startswith("sesion_requiere_intervencion")
    assert [b["batch"] for b in result["batch_results"]] == [1]
    runs = [
        args
        for s, args in fake.calls
        if s == "eureka_nacional_inventory_batch.py" and args[0] == "run"
    ]
    assert len(runs) == 1  # batch 2 never queried the provider
    assert not (flow.root / panel.PANEL_DIR / "ui_run.lock").exists()


def test_an_interrupted_run_resumes_without_repeating_work(tmp_path, monkeypatch):
    records = [new(n, hours=40 + n) for n in range(1, 21)]
    flow, _, _, root = make(tmp_path, records, monkeypatch, session_lost_from=2)
    first = flow.readiness("run")["plan"]
    flow.start(flow.readiness("run")["confirmation_id"])
    wait(flow)
    done = {i["key"] for i in first["items"] if i["batch"] == 1}
    # The panel after batch 1: those eight now carry their documentary result.
    resumed = [
        {**r, "analysis": {"finding": "uncertain"}, "pending_reason": None}
        if r["key"] in done
        else r
        for r in records
    ]
    (root / panel.PANEL_DIR / "panel.json").write_text(json.dumps(panel_of(resumed)))
    plan = flow.readiness("run")["plan"]

    assert not done & {i["key"] for i in plan["items"]}
    assert len(plan["items"]) == 12


def test_a_changed_plan_is_never_executed_with_an_old_confirmation(tmp_path, monkeypatch):
    records = [new(n) for n in range(1, 4)]
    flow, fake, _, root = make(tmp_path, records, monkeypatch)
    token = flow.readiness("run")["confirmation_id"]
    (root / panel.PANEL_DIR / "panel.json").write_text(json.dumps(panel_of([*records, new(99)])))

    assert flow.start(token)["reason"] == "el_plan_cambio_vuelva_a_revisarlo"
    assert fake.calls == []


def test_secop1_inventory_lot_uses_the_candidate_queue_and_the_approved_hash(tmp_path, monkeypatch):
    records = [new(14853000 + n, source="secop1", last_seen_run=RUN) for n in range(3)]
    flow, fake, _, _ = make(tmp_path, records, monkeypatch)
    flow.start(flow.readiness("run")["confirmation_id"])
    result = wait(flow)

    scripts = [s for s, _ in fake.calls]
    assert scripts == ["eureka_nacional_candidate_queue.py", "eureka_nacional_en01.py"]
    args = fake.calls[1][1]
    assert args[:3] == ["--secop1-inventory-from", RUN, "--secop1-from-queue"]
    assert args[args.index("--secop1-expect-sha256") + 1] == "s1-h"
    assert args.count("--secop1-constancia") == 3
    assert not any("acquire" in s for s in scripts)  # inventory is not acquisition
    assert result["status"] == "finalizada"


def test_secop1_inventory_stopped_by_session_pauses(tmp_path, monkeypatch):
    records = [new(14853000, source="secop1", last_seen_run=RUN), new(1)]
    flow, fake, _, _ = make(tmp_path, records, monkeypatch, inventory_stop="secop1")
    flow.start(flow.readiness("run")["confirmation_id"])
    result = wait(flow)

    scripts = [s for s, _ in fake.calls]
    assert result["status"] == "pausada"
    # The first SECOP II batch goes first; the SECOP I inventory pause stops what follows.
    assert scripts.index("eureka_nacional_inventory_batch.py") < scripts.index(
        "eureka_nacional_en01.py"
    )
    assert scripts[-1] == "eureka_nacional_en01.py"


def test_stop_after_batch_finishes_the_first_batch_and_nothing_else(tmp_path, monkeypatch):
    records = [new(n) for n in range(1, 11)] + [new(14853000, source="secop1", last_seen_run=RUN)]
    flow, fake, _, _ = make(tmp_path, records, monkeypatch)
    started = flow.start(flow.readiness("run")["confirmation_id"])
    assert started["started"] is True
    assert flow.cancel(after_batch=True)["accepted"] is True
    result = wait(flow)

    scripts = [s for s, _ in fake.calls]
    # A requested stop after a complete batch is not a failure nor an interruption.
    assert result["status"] == "detenida_por_solicitud"
    assert result["stop_reason"] == "solicitud_del_operador_tras_completar_el_lote"
    assert result["completed_batches"] == [1]
    assert "cancel_reason" not in result
    assert [b["batch"] for b in result["batch_results"]] == [1]
    assert "eureka_nacional_en01.py" not in scripts  # SECOP I inventory not started
    planned = [
        a for s, a in fake.calls if s == "eureka_nacional_inventory_batch.py" and a[0] == "plan"
    ]
    assert len(planned) == 1
    assert planned[0].count("--identity") == 8  # exactly the first technical batch
