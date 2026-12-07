"""Document flow from the interface, simulated: no browser, no provider, no download."""

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_panel as panel
import eureka_nacional_ui_documents as flows
import eureka_nacional_ui_run as ui_run

NOW = datetime(2026, 11, 30, 9, tzinfo=flows.BOGOTA)
READY = {"ready": True, "checks": [{"name": "session", "ok": True}]}
NOT_READY = {"ready": False, "checks": [{"name": "session", "ok": False, "instruction": "x"}]}
NO_HUMAN = {"experience": None, "commercial": None, "reviewed": False, "count": 0}


def record(number, *, source="secop2", hours=48, amount=5_000_000, **extra):
    key = f"CO1.NTC.{number}" if source == "secop2" else f"secop1:26-13-{number}"
    return {
        "key": key,
        "source": source,
        "entity_name": f"Entidad {number}",
        "object": "Papelería",
        "department": "Boyacá",
        "deadline_at": (NOW + timedelta(hours=hours)).isoformat(),
        "validity": "open",
        "budget": {"status": "eligible", "amount_cop": amount},
        "human": dict(NO_HUMAN),
        "documents_status": "sin_inventario",
        "pending_reason": "no_iniciado",
        "view": "open",
        "exclusion_reasons": [],
        "first_seen_at": "2026-11-28T10:06-05:00",
        "last_seen_run": "en01-new",
        "runs": [{"run": "en01-new", "scope": "discovery"}],
        "url": f"https://community.secop.gov.co/{number}",
        **extra,
    }


def plan_for(records, now=NOW):
    return flows.build_plan({"records": records}, now)


def keys(entries):
    return [e["key"] for e in entries]


def write_panel(root, records, run="en01-new"):
    path = root / panel.PANEL_DIR / "panel.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "records": records,
        "latest_discovery": {"run": run, "new_candidates": [r["key"] for r in records]},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_plan_applies_budget_reviews_evidence_deadline_and_source_rules():
    records = [
        record(1, hours=72),
        record(2, hours=24),
        record(3, budget={"status": "over_limit", "amount_cop": 30_000_000}),
        record(4, human={**NO_HUMAN, "reviewed": True}),
        record(5, analysis={"finding": "uncertain"}, pending_reason=None),
        record(6, hours=3),
        record(
            14852528,
            source="secop1",
            documents_status="rector_pendiente",
            pending_reason="requiere_adquisicion_asistida",
        ),
        record(
            8,
            inventory="complete",
            pending_reason="rector_no_descargado",
            documents=[{"document_id": "9", "role": "primary", "extension": "pdf"}],
        ),
        record(9, inventory="complete", pending_reason="bloqueado_por_tamano"),
        record(10, view="excluded", exclusion_reasons=["filtro_comercial"]),
    ]
    plan = plan_for(records)
    excluded = {e["key"]: e["reason"] for e in plan["excluded"]}
    manual = {e["key"]: e["reason"] for e in plan["manual"]}

    assert [(i["key"], i["stage"]) for i in plan["items"]] == [
        ("CO1.NTC.2", "inventario"),  # 24–72 h: closest day first
        ("CO1.NTC.8", "rector"),
        ("CO1.NTC.1", "inventario"),  # exactly 72 h: 3–7 days
    ]
    # Closes within 6 h: never in the automatic batches, never excluded silently.
    assert keys(plan["urgent"]) == ["CO1.NTC.6"]
    assert keys(plan["urgent_selectable"]) == ["CO1.NTC.6"]
    assert plan["urgent_selectable"][0]["reason"] == flows.URGENT_SELECTION
    assert plan["counts"]["pending_eligible"] == 6
    assert excluded["CO1.NTC.3"] == "cuantia_igual_o_superior_al_limite"
    assert excluded["CO1.NTC.4"] == "revision_humana_registrada"
    assert "CO1.NTC.6" not in excluded
    assert excluded["CO1.NTC.10"] == "fuera_del_alcance_comercial"
    assert manual["secop1:26-13-14852528"] == "requiere_adquisicion_asistida"
    assert manual["CO1.NTC.9"] == "bloqueado_por_tamano"
    # Already analysed: never planned again (no new download).
    assert "CO1.NTC.5" not in keys(plan["items"] + plan["deferred"] + plan["manual"])
    assert plan["needs_session"] is True
    assert plan["limits"]["retries"] == 0


def test_twelve_eligible_are_authorized_together_in_two_technical_batches():
    records = [record(n, hours=72 + n) for n in range(1, 13)]
    plan = plan_for(records)

    assert len(plan["items"]) == 12
    assert [i["batch"] for i in plan["items"]] == [1] * flows.MAX_PROCESSES + [2] * 4
    assert plan["deferred"] == []
    assert plan["counts"] == {
        "pending_eligible": 12,
        "automatic": 12,
        "next_batch": 12,
        "deferred": 0,
        "manual": 0,
        "excluded": 0,
        "batches": 2,
        "secop1_inventory": 0,
        "urgent": 0,
        "urgent_selectable": 0,
        "by_source": {"secop2": 12},
    }


def test_after_a_batch_the_four_deferred_lead_the_next_preview():
    first = [record(n, hours=72 + n) for n in range(1, 13)]
    # The first batch was analysed; the four left out were recorded as deferred.
    after = [
        {**r, "pending_reason": None, "analysis": {"finding": "uncertain"}} for r in first[:8]
    ] + [
        {
            **r,
            "pending_reason": "diferido_por_limite_del_lote",
            "deferred_by_lot": "lote_documental:x",
        }
        for r in first[8:]
    ]
    plan = plan_for(after)

    assert keys(plan["items"]) == [f"CO1.NTC.{n}" for n in range(9, 13)]
    assert all(i["previously_deferred"] for i in plan["items"])
    assert plan["deferred"] == []


def test_previously_deferred_go_before_equivalent_new_processes_but_not_before_closer_ones():
    deferred_old = [
        record(
            n,
            hours=80,
            deferred_by_lot="lote_de_inventario:en01-old",
            first_seen_at="2026-11-26T09:00-05:00",
        )
        for n in range(1, 4)
    ]
    new = [record(n, hours=80) for n in range(10, 17)]
    urgent = [record(20, hours=30)]
    plan = plan_for(deferred_old + new + urgent)

    assert keys(plan["items"])[:4] == ["CO1.NTC.20", "CO1.NTC.1", "CO1.NTC.2", "CO1.NTC.3"]
    assert len(plan["items"]) == 11  # new processes follow in the second technical batch
    assert plan["deferred"] == []


def test_a_new_search_does_not_drop_the_deferred():
    deferred = [
        record(
            n,
            hours=100,
            pending_reason="diferido_por_limite_del_lote",
            deferred_by_lot="lote_de_inventario:en01-old",
            last_seen_run="en01-old",
        )
        for n in range(1, 3)
    ]
    # A later discovery run brought ten new processes.
    newer = [record(n, hours=90, last_seen_run="en01-newer") for n in range(10, 20)]
    plan = plan_for(deferred + newer)

    assert {"CO1.NTC.1", "CO1.NTC.2"} <= set(keys(plan["items"]))
    sources = {i["key"]: i["source_run"] for i in plan["items"]}
    assert sources["CO1.NTC.1"] == "en01-old"  # inventory plans start from its own run


def test_old_pendings_hidden_by_the_cleanup_and_over_budget_never_come_back():
    hidden = record(
        30,
        hours=100,
        group="not_analyzed",
        first_seen_basis="corrida_de_descubrimiento",
        first_seen_at="2026-11-24T10:00-05:00",
    )
    over = record(31, budget={"status": "over_limit", "amount_cop": 45_000_000})
    unknown = record(32, budget={"status": "unknown", "amount_cop": None})
    plan = plan_for([hidden, over, unknown])
    excluded = {e["key"]: e["reason"] for e in plan["excluded"]}

    assert excluded["CO1.NTC.30"] == "pendiente_antiguo_oculto"
    assert excluded["CO1.NTC.31"] == "cuantia_igual_o_superior_al_limite"
    assert keys(plan["items"]) == ["CO1.NTC.32"]  # unknown budget: still to verify


def test_reviewed_processes_leave_the_pending_work():
    reviewed = record(
        1,
        human={**NO_HUMAN, "reviewed": True, "experience": "x"},
        pending_reason="diferido_por_limite_del_lote",
        deferred_by_lot="y",
    )
    plan = plan_for([reviewed])

    assert plan["items"] == []
    assert plan["excluded"][0]["reason"] == "revision_humana_registrada"


class FakeExecutor:
    """Records each fixed command and imitates the files the real stages write."""

    def __init__(self, root, *, fail_at=None, session_lost_from=None, inventory_stop=None):
        self.root, self.fail_at, self.calls = root, fail_at, []
        self.session_lost_from = session_lost_from  # nth preflight (1-based) that fails
        self.inventory_stop = inventory_stop
        self.preflights = 0

    def __call__(self, argv, timeout):
        script, args = Path(argv[1]).name, argv[2:]
        self.calls.append((script, args))
        name = f"{script}:{args[0]}"
        if self.fail_at and self.fail_at in name:
            return 2
        if script == "eureka_nacional_inventory_batch.py" and args[0] == "plan":
            suffix = args[args.index("--suffix") + 1]
            target = self.root / f"en01-inv_{args[1][5:]}_{suffix}"
            target.mkdir(parents=True)
            (target / "inventory_plan.json").write_text(json.dumps({"batch_sha256": "inv-h"}))
        if script == "eureka_nacional_inventory_batch.py" and args[0] == "preflight":
            self.preflights += 1
            lost = self.session_lost_from and self.preflights >= self.session_lost_from
            verdict = {
                "session": "expired" if lost else "valid",
                "profile": "only_configured",
                "profile_count": 1,
            }
            (self.root / args[1] / "preflight.json").write_text(
                json.dumps(
                    {
                        "recorded_at": datetime.now(flows.BOGOTA).isoformat(),
                        "verdict": verdict,
                        "feed_requests_forwarded": 0,
                    }
                )
            )
            return 1 if lost else 0
        if script == "eureka_nacional_inventory_batch.py" and args[0] == "run":
            (self.root / args[1] / "inventory_summary.json").write_text(
                json.dumps({"stop_reason": self.inventory_stop})
            )
        if script == "eureka_nacional_en01.py":
            return 2 if self.inventory_stop == "secop1" else 0
        if script == "eureka_nacional_candidate_queue.py":
            return 0
        return 0


def make_flow(tmp_path, records, *, check=READY, fail_at=None, monkeypatch=None):
    root = tmp_path / "runs"
    (root / "en01-new").mkdir(parents=True)
    (root / "en01-new" / "processes.json").write_text(json.dumps({"recent_days": 3}))
    write_panel(root, records)
    executor = FakeExecutor(root, fail_at=fail_at)
    refreshed = []
    after = [
        {
            **r,
            "inventory": "complete",
            "documents": [
                {"document_id": f"d{r['key'][-1]}", "role": "primary", "extension": "pdf"}
            ],
            "runs": [*r["runs"], {"run": "en01-inv_new_x", "scope": "inventory_batch"}],
        }
        for r in records
    ]
    if monkeypatch is not None:
        monkeypatch.setattr(
            flows.targeted, "preview_plan", lambda source, ids, **_: (ids, "doc-h", None)
        )
    flow = flows.DocumentFlow(
        root,
        execute=executor,
        check=lambda: check,
        refresh=lambda: refreshed.append(1),
        consolidate=lambda: {"records": after},
        now=lambda: NOW,
    )
    return flow, executor, refreshed, root


def wait(flow, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = flow.status()
        if not state["active"] and state["flow"] and state["flow"].get("finished_at"):
            return state["flow"]
        time.sleep(0.02)
    raise AssertionError("el flujo simulado no terminó")


def test_session_not_ready_blocks_the_flow_without_any_command(tmp_path):
    flow, executor, _, _ = make_flow(tmp_path, [record(1)], check=NOT_READY)

    result = flow.readiness()

    assert result["ready"] is False
    assert "confirmation_id" not in result
    assert flow.start("x")["started"] is False
    assert executor.calls == []


def test_confirmed_flow_chains_the_existing_commands_once(tmp_path, monkeypatch):
    flow, executor, refreshed, _ = make_flow(
        tmp_path, [record(1), record(2)], monkeypatch=monkeypatch
    )
    token = flow.readiness()["confirmation_id"]

    assert flow.start(token)["started"] is True
    assert flow.start(token)["started"] is False  # double click: single use
    result = wait(flow)

    steps = [(script, args[0]) for script, args in executor.calls]
    assert steps == [
        ("eureka_nacional_window_reevaluation.py", "en01-new"),
        ("eureka_nacional_inventory_batch.py", "plan"),
        ("eureka_nacional_inventory_batch.py", "preflight"),
        ("eureka_nacional_inventory_batch.py", "run"),
        ("eureka_nacional_targeted_documents.py", "plan"),
        ("eureka_nacional_targeted_documents.py", "acquire-secop2"),
        ("eureka_nacional_targeted_documents.py", "analyze"),
    ]
    run_args = executor.calls[3][1]
    assert run_args[run_args.index("--expect-sha256") + 1] == "inv-h"
    acquire = executor.calls[5][1]
    assert acquire[acquire.index("--expect-sha256") + 1] == "doc-h"
    assert result["status"] == "finalizada"
    assert result["panel_refreshed"] is True
    assert refreshed
    assert [s["status"] for s in result["steps"]] == [
        "ok"
    ] * 9  # includes the panel refresh after the batch
    # Never feed queries, inventories of other processes or uncontrolled downloads.
    flat = " ".join(a for _, args in executor.calls for a in args)
    assert "--discovery" not in flat
    assert "--max-mib" not in flat


def test_a_failed_step_stops_the_flow_and_is_never_retried(tmp_path, monkeypatch):
    flow, executor, _, root = make_flow(
        tmp_path, [record(1)], fail_at="inventory_batch.py:run", monkeypatch=monkeypatch
    )
    flow.start(flow.readiness()["confirmation_id"])
    result = wait(flow)

    assert result["status"] == "detenida"
    assert result["failed_step"] == "inventario"
    assert [s for s, a in executor.calls].count("eureka_nacional_inventory_batch.py") == 3
    assert not any("targeted" in s for s, _ in executor.calls)
    assert not (root / panel.PANEL_DIR / ui_run.LOCK_FILE).exists()
    assert result["outcomes"][0]["key"] == "CO1.NTC.1"


def test_search_and_document_flow_share_one_lock(tmp_path, monkeypatch):
    flow, executor, _, root = make_flow(tmp_path, [record(1)], monkeypatch=monkeypatch)
    token = flow.readiness()["confirmation_id"]
    lock = root / panel.PANEL_DIR / ui_run.LOCK_FILE
    lock.write_text("busqueda en curso")

    assert flow.start(token) == {"started": False, "reason": "corrida_activa"}
    assert flow.readiness()["busy"] is True
    assert executor.calls == []


def test_a_changed_plan_requires_a_new_review(tmp_path, monkeypatch):
    flow, executor, _, root = make_flow(tmp_path, [record(1)], monkeypatch=monkeypatch)
    token = flow.readiness()["confirmation_id"]
    write_panel(root, [record(1), record(2)])

    assert flow.start(token)["reason"] == "el_plan_cambio_vuelva_a_revisarlo"
    assert executor.calls == []


@pytest.mark.parametrize("stage_needed", ["rector"])
def test_without_inventory_steps_no_session_is_required(tmp_path, monkeypatch, stage_needed):
    complete = record(
        1,
        inventory="complete",
        documents=[{"document_id": "d1", "role": "primary", "extension": "pdf"}],
    )
    flow, executor, _, _ = make_flow(tmp_path, [complete], check=NOT_READY, monkeypatch=monkeypatch)
    result = flow.readiness()

    assert result["plan"]["items"][0]["stage"] == stage_needed
    assert result["ready"] is True  # SECOP II direct download: no Licitaciones session
    flow.start(result["confirmation_id"])
    wait(flow)
    assert [s for s, _ in executor.calls] == ["eureka_nacional_targeted_documents.py"] * 3


def test_http_endpoints_are_local_guarded_and_ignore_browser_parameters(tmp_path, monkeypatch):
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    import eureka_nacional_api as api

    flow, executor, _, root = make_flow(tmp_path, [record(1)], monkeypatch=monkeypatch)
    registry = tmp_path / "reviews.json"
    registry.write_text(json.dumps({"schema": "x", "purpose": "x", "reviews": []}))
    store = api.Store(root, registry)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(store, [], None, flow))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/api/nacional"

    def call(path, body=None, header=True):
        request = urllib.request.Request(  # noqa: S310 - local test server
            base + path,
            data=json.dumps(body or {}).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                **({"X-Eureka-Nacional": "1"} if header else {}),
            },
        )
        try:
            with urllib.request.urlopen(request) as response:  # noqa: S310
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    try:
        assert call("/documents/readiness", header=False)[0] == 403
        status, ready = call("/documents/readiness")
        assert status == 200
        body = {
            "confirmation_id": ready["confirmation_id"],
            "argv": ["calc.exe"],
            "items": ["CO1.NTC.999"],
        }
        assert call("/documents/start", body)[0] == 202
        assert call("/documents/start", body)[0] == 409
        wait(flow)
        with urllib.request.urlopen(base + "/documents/status") as response:  # noqa: S310
            state = json.loads(response.read())
    finally:
        httpd.shutdown()
        httpd.server_close()

    flat = " ".join(a for _, args in executor.calls for a in args)
    assert "calc.exe" not in flat
    assert "CO1.NTC.999" not in flat
    assert state["flow"]["status"] == "finalizada"
