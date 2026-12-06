"""Operational document flow: continuation as one discovery, rereading, cancellation and a
governing PDF attached by the operator. Offline, synthetic runs, no provider request."""

import json
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import eureka_nacional_panel as panel
import eureka_nacional_secop1_flow as reader
import eureka_nacional_ui_documents as flows
from test_eureka_nacional_deferred import discovery, notice, records, write
from test_eureka_nacional_ui_documents import NOW, READY, FakeExecutor, record

SECOP = "https://community.secop.gov.co/Public/Archive/RetrieveFile/Index?DocumentId="


def held(number, **extra):
    return record(
        number,
        inventory="complete",
        documents_status="rector_descargado",
        documents=[
            {"document_id": f"9{number}", "role": "primary", "extension": "pdf", "held": True}
        ],
        **extra,
    )


# ---------------------------------------------------------------- continuation = one search


def test_a_continuation_counts_as_the_same_discovery_and_keeps_its_own_run(tmp_path):
    root = tmp_path / "runs"
    cutoff = "2026-11-28T10:06:00-05:00"
    discovery(root, "en01-a", cutoff, [notice(n) for n in range(1, 4)])
    write(
        root / "en01-b" / "processes.json",
        {
            "cutoff": cutoff,
            "continuation_of": "en01-a",
            "start_page": 19,
            "processes": [notice(n) for n in range(4, 6)],
        },
    )

    result, by_key = records(root)

    latest = result["latest_discovery"]
    assert latest["run"] == "en01-a"
    assert latest["new_candidates"] == [f"CO1.NTC.{n}" for n in range(1, 6)]
    # Inventory plans start from the run that really holds the process.
    assert by_key["CO1.NTC.4"]["last_seen_run"] == "en01-b"
    assert by_key["CO1.NTC.4"]["first_seen_run"] == "en01-a"


# ---------------------------------------------------------------- rereading


def test_held_governing_pdfs_are_read_again_only_under_an_earlier_reading_policy():
    pending = held(1, pending_reason="analisis_pendiente")
    old = held(
        2,
        pending_reason="lectura_parcial",
        analysis={"finding": "uncertain", "reading_policy": "estructura-v2"},
    )
    current = held(
        3,
        pending_reason="lectura_parcial",
        analysis={"finding": "uncertain", "reading_policy": reader.READING_STRATEGY},
    )

    plan = flows.build_plan({"records": [pending, old, current]}, NOW)

    assert [(i["key"], i["stage"]) for i in plan["items"]] == [
        ("CO1.NTC.1", "lectura"),
        ("CO1.NTC.2", "lectura"),
    ]
    assert plan["authorized"]["secop2_rereadings"] == 2
    assert plan["authorized"]["secop2_document_downloads_max"] == 0
    # Already read with the current policy: assisted review or an attached legible copy.
    assert plan["manual"] == [
        {
            **plan["manual"][0],
            "key": "CO1.NTC.3",
            "reason": "lectura_parcial_politica_vigente",
            "attachable": True,
        }
    ]


def flow_for(tmp_path, records, after, executor=None):
    root = tmp_path / "runs"
    (root / "en01-new").mkdir(parents=True)
    (root / "en01-new" / "processes.json").write_text(json.dumps({"recent_days": 3}))
    path = root / panel.PANEL_DIR / "panel.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"records": records}), encoding="utf-8")
    fake = executor or FakeExecutor(root)
    flow = flows.DocumentFlow(
        root,
        execute=fake,
        check=lambda: READY,
        refresh=lambda: None,
        consolidate=lambda: {"records": after},
        now=lambda: NOW,
    )
    return flow, fake, root


def wait(flow, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = flow.status()
        if not state["active"] and state["flow"] and state["flow"].get("finished_at"):
            return state["flow"]
        time.sleep(0.02)
    raise AssertionError("no terminó")


def test_a_rereading_plans_and_analyses_without_downloading(tmp_path, monkeypatch):
    item = held(1, pending_reason="analisis_pendiente")
    flow, fake, root = flow_for(tmp_path, [item], [item])
    write(root / "en01-new" / "download_receipts.json", {"91:pdf": {"sha256": "x"}})
    monkeypatch.setattr(
        flows.targeted, "preview_plan", lambda source, ids, **_: (ids, "doc-h", None)
    )

    ready = flow.readiness()
    assert flow.start(ready["confirmation_id"])["started"] is True
    result = wait(flow)

    commands = [(script, args[0]) for script, args in fake.calls]
    assert result["status"] == "finalizada"
    assert commands == [
        ("eureka_nacional_targeted_documents.py", "plan"),
        ("eureka_nacional_targeted_documents.py", "analyze"),
    ]
    assert not any(args[0] == "acquire-secop2" for _, args in fake.calls)


# ---------------------------------------------------------------- cancellation


def test_cancel_stops_between_steps_and_keeps_what_was_done(tmp_path, monkeypatch):
    items = [record(n) for n in range(1, 11)]  # two technical batches
    calls = []
    gate, entered = threading.Event(), threading.Event()

    class Blocking(FakeExecutor):
        def __call__(self, argv, timeout):
            calls.append(Path(argv[1]).name)
            if len(calls) == 1:
                entered.set()
                gate.wait(5)  # the operator cancels while the first step runs
            return super().__call__(argv, timeout)

    flow, _fake, root = flow_for(tmp_path, items, [], Blocking(tmp_path / "runs"))
    monkeypatch.setattr(
        flows.targeted, "preview_plan", lambda source, ids, **_: (ids, "doc-h", None)
    )
    ready = flow.readiness()
    assert flow.start(ready["confirmation_id"])["started"] is True

    assert entered.wait(5)
    assert flow.cancel()["accepted"] is True
    gate.set()
    result = wait(flow)

    assert result["status"] == "cancelada"
    assert result["cancel_reason"] == "interrupcion_del_operador"
    assert len(calls) == 1  # the running step finished; nothing else started
    assert result["unresolved"]["count"] == 10
    assert flow.cancel() == {"accepted": False, "reason": "sin_analisis_activo"}
    assert not (root / panel.PANEL_DIR / flows.ui_run.LOCK_FILE).exists()


# ---------------------------------------------------------------- attached governing PDF


def inventoried_run(root, run="en01-new"):
    write(
        root / run / "processes.json",
        {
            "recent_days": 3,
            "processes": [
                {
                    "process_reference": "ref:1",
                    "source": "secop2",
                    "source_identity": "CO1.NTC.1",
                    "entity_name": "Entidad 1",
                }
            ],
        },
    )
    write(
        root / run / "documents.json",
        [
            {
                "process_reference": "ref:1",
                "documents": [
                    {
                        "document_id": "777",
                        "name": "Invitación pública",
                        "extension": "pdf",
                        "role": "primary",
                        "url": f"{SECOP}777",
                    }
                ],
            }
        ],
    )


def attach_flow(tmp_path):
    item = record(
        1,
        inventory="complete",
        documents_status="documento_inaccesible",
        pending_reason="documento_inaccesible",
        documents=[{"document_id": "777", "role": "primary", "extension": "pdf"}],
    )
    flow, fake, root = flow_for(tmp_path, [item], [item])
    inventoried_run(root)
    return flow, fake, root


def test_an_attached_pdf_is_stored_by_hash_with_provenance_and_analysed_at_once(tmp_path):
    flow, fake, root = attach_flow(tmp_path)
    payload = b"%PDF-1.4\n" + b"x" * 2048 + b"\n%%EOF\n"

    started = flow.attach_manual("CO1.NTC.1", payload)
    result = wait(flow)

    assert started["started"] is True
    assert result["status"] == "finalizada"
    assert [s["name"] for s in result["steps"]] == ["manual", "analisis"]
    target = next(root.glob("en01-target_new_m*"))
    receipts = json.loads((target / "download_receipts.json").read_text(encoding="utf-8"))
    provenance = json.loads((target / "manual_provenance.json").read_text(encoding="utf-8"))
    assert list(receipts) == ["777:pdf"]
    assert provenance["provided_by"] == "operador"
    assert provenance["network_requests"] == 0
    assert provenance["bytes"] == len(payload)
    analyze = [args for script, args in fake.calls if args[0] == "analyze"]
    assert analyze[0][1] == target.name
    plan = json.loads((target / "targeted_plan.json").read_text(encoding="utf-8"))
    assert analyze[0][analyze[0].index("--expect-sha256") + 1] == plan["batch_sha256"]
    # No download, no attempt record: the operator provided the bytes.
    assert not any(args[0] == "acquire-secop2" for _, args in fake.calls)
    assert not (target / "targeted_attempts").exists()


def test_attached_files_are_validated_before_anything_is_written(tmp_path):
    flow, fake, root = attach_flow(tmp_path)

    assert flow.attach_manual("CO1.NTC.1", b"<html>login</html>") == {
        "started": False,
        "reason": "no_es_un_pdf",
    }
    assert flow.attach_manual("CO1.NTC.1", b"%PDF-1.4 truncado")["reason"] == "pdf_incompleto"
    too_big = b"%PDF-" + b"0" * flows.MANUAL_MAX_BYTES["secop2"]
    assert flow.attach_manual("CO1.NTC.1", too_big)["reason"] == "supera_el_tamano_maximo"
    assert flow.attach_manual("CO1.NTC.99", b"%PDF-1.4")["reason"] == "proceso_no_encontrado"
    assert fake.calls == []
    assert not list(root.glob("en01-target_*"))


# ---------------------------------------------------------------- stored flows, as presented


def stored_flow(tmp_path, **record):
    flow, _fake, _root = flow_for(tmp_path, [], [])
    base = {
        "flow_id": "20261205T235849",
        "status": "cancelada",
        "started_at": "2026-12-05T23:58:49-05:00",
        "finished_at": "2026-12-06T00:07:24-05:00",
        "plan": {"items": []},
        "steps": [{"name": "analisis", "status": "ok"}],
        "batch_results": [{"batch": 1, "outcomes": []}],
        "stop_after_batch_requested_at": "2026-12-05T23:59:00-05:00",
    }
    base.update(record)
    flow.dir.mkdir(parents=True, exist_ok=True)
    path = flow.dir / f"{base['flow_id']}.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    return flow, path


def test_an_earlier_requested_stop_after_a_complete_batch_is_shown_as_such(tmp_path):
    flow, path = stored_flow(tmp_path)
    before = path.read_bytes()

    shown = flow.status()["flow"]

    assert shown["status"] == "detenida_por_solicitud"
    assert shown["stored_status"] == "cancelada"
    assert shown["stop_reason"] == "solicitud_del_operador_tras_completar_el_lote"
    assert shown["completed_batches"] == [1]
    assert path.read_bytes() == before  # the stored record is never rewritten


@pytest.mark.parametrize(
    "record",
    [
        {"cancel_requested_at": "2026-12-05T23:59:30-05:00"},  # interrupted by the operator
        {"steps": [{"name": "analisis", "status": "fallido"}]},  # a step failed
        {"batch_results": []},  # no batch was completed
        {"stop_after_batch_requested_at": None},  # no stop was requested
    ],
)
def test_interruptions_and_failures_are_never_shown_as_a_requested_stop(tmp_path, record):
    flow, _ = stored_flow(tmp_path, **record)
    assert flow.status()["flow"]["status"] == "cancelada"
