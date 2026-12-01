"""Suficiencia documental y conflicto en la corrida CDP; sin red ni base de datos.

La política aplica solo a SECOP I con EUREKA_SECOP1_DOCUMENTS_ENABLED encendido. SECOP II,
otras fuentes y SECOP I con el flag apagado conservan exactamente las entradas de main.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from public_procurement.eureka.domain.radar import AlertDecision
from public_procurement.licitaciones_cdp import services as operation
from public_procurement.licitaciones_cdp.services import document_sufficiency
from public_procurement.shared.config import Settings

from .test_licitaciones_operations import FakeRepository, FakeSource, candidate
from .test_secop1_documents_flag import secop1_row


@pytest.mark.parametrize(
    ("flags", "quality", "expected"),
    [
        ({}, {"document_status": "unavailable"}, None),
        ({}, {}, "sufficient"),
        ({}, {"extraction_coverage": {"coverage_complete": True}}, "sufficient"),
        ({}, {"extraction_coverage": {"coverage_complete": False}}, "insufficient"),
        ({"partial_document_coverage": True}, {}, "insufficient"),
        ({"ocr_truncated": True}, {}, "insufficient"),
        ({"extraction_failed": True}, {}, "insufficient"),
        ({"unsupported_format": True}, {}, "insufficient"),
        ({"document_download_failed": True}, {}, "insufficient"),
        # Hechos sospechosos o conflictos no son falta de cobertura.
        ({"suspicious_fact": True, "consolidation_conflict": True}, {}, "sufficient"),
    ],
)
def test_document_sufficiency_from_current_evidence(flags, quality, expected):
    assert document_sufficiency(flags, quality) == expected


def run_with(
    monkeypatch,
    *,
    enrichment_status="consolidated",
    quality=None,
    event=None,
    history=None,
    row=None,
    enabled=True,
):
    repo = FakeRepository()
    repo.review_history = history or []
    observers, received = [], []
    pipeline = Mock()

    def enrich(record, stage):
        if event:
            observers[0](*event)
        return SimpleNamespace(
            process_id=uuid.uuid4(),
            opportunity_id=uuid.uuid4(),
            enrichment_status=enrichment_status,
            score=65,
            quality=quality or {},
        )

    def evaluate(*args):
        received.append(args)
        return AlertDecision(False, False, "low", False, [], {})

    pipeline.enrich.side_effect = enrich
    monkeypatch.setattr(operation, "evaluate_source_alert", evaluate)
    settings = Settings(
        database_url="sqlite://",
        _env_file=None,
        licitaciones_profile_id="730001",
        eureka_secop1_documents_enabled=enabled,
    )

    def factory(observer):
        observers.append(observer)
        return FakeSource([secop1_row() if row is None else row])

    run = operation.LicitacionesInfoRunService(repo, settings, factory, lambda *a: pipeline).run()
    return run["items"][0], received[0]


def test_partial_coverage_reaches_alert_decision_as_insufficient(monkeypatch):
    item, args = run_with(
        monkeypatch, event=("secop1_documents_pending", {"pending": 1, "available": 1})
    )
    assert args[3] == "insufficient"
    assert item["requires_manual_document_review"] is True


def test_complete_coverage_reaches_alert_decision_as_sufficient(monkeypatch):
    _, args = run_with(monkeypatch, quality={"extraction_coverage": {"coverage_complete": True}})
    assert args[3] == "sufficient"


def test_without_documents_sufficiency_is_not_declared(monkeypatch):
    _, args = run_with(monkeypatch, quality={"document_status": "unavailable"})
    assert args[3] is None


def test_previous_run_warnings_do_not_make_current_evidence_insufficient(monkeypatch):
    history = [
        {
            "run_id": "previous",
            "result": {
                "document_review": {"partial_document_coverage": True},
                "manual_review_reasons": ["partial_document_coverage"],
            },
        }
    ]
    item, args = run_with(monkeypatch, history=history)
    assert args[3] == "sufficient"
    # El historial sigue visible para la revisión humana.
    assert "partial_document_coverage" in item["manual_review_reasons"]


def test_consolidation_conflict_always_signals_human_review(monkeypatch):
    item, args = run_with(monkeypatch, enrichment_status="conflict")
    assert args[3] == "sufficient"
    assert item["requires_manual_document_review"] is True
    assert "consolidation_conflict" in item["manual_review_reasons"]
    assert "consolidation_conflict" in {w["code"] for w in item["warnings"]}
    assert item["decision"]["snapshot"]["consolidation_conflict"] is True


# --- Aislamiento: fuera de SECOP I con flag ON, entradas idénticas a main ------------------

OUT_OF_POLICY = {
    "secop2_flag_on": (candidate, True),
    "secop2_flag_off": (candidate, False),
    "fao_flag_on": (
        lambda: candidate(
            key_config="fao",
            id_ultima_fase=None,
            raw_source_reference={"Link": "https://www.fao.org/convocatoria/1"},
        ),
        True,
    ),
    "secop1_flag_off": (secop1_row, False),
}
SCENARIOS = {
    "conflict": {"enrichment_status": "conflict"},
    "partial": {"quality": {"extraction_coverage": {"coverage_complete": False}}},
    "complete": {"quality": {"extraction_coverage": {"coverage_complete": True}}},
}


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("case", OUT_OF_POLICY)
def test_policy_never_reaches_decisions_outside_secop1_with_flag_on(monkeypatch, case, scenario):
    make_row, enabled = OUT_OF_POLICY[case]
    item, args = run_with(monkeypatch, row=make_row(), enabled=enabled, **SCENARIOS[scenario])
    # La decisión recibe exactamente las entradas de main: sin suficiencia declarada.
    assert args[3] is None
    assert "consolidation_conflict" not in item["document_review"]
    assert "consolidation_conflict" not in item["manual_review_reasons"]
    assert "consolidation_conflict" not in {w["code"] for w in item.get("warnings", [])}
    assert "consolidation_conflict" not in item["decision"]["snapshot"]


def test_secop1_with_flag_on_is_the_only_policy_scope(monkeypatch):
    item, args = run_with(monkeypatch, row=secop1_row(), enabled=True, enrichment_status="conflict")
    assert item["metadata"]["provider_source"] == "secop1"
    assert args[3] == "sufficient"
    assert item["decision"]["snapshot"]["consolidation_conflict"] is True


@pytest.fixture(autouse=True)
def configured_commercial_profile(monkeypatch):
    monkeypatch.setenv("LICITACIONES_PROFILE_ID", "730001")
