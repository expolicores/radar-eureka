"""Suficiencia documental: sin confirmación, solo la cobertura suficiente es evidencia negativa."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from public_procurement.eureka.domain.radar import evaluate_alert
from public_procurement.eureka.radar_config import load_radar_config
from public_procurement.eureka.radar_services import radar_process
from public_procurement.shared.config import Settings

from .test_affinity import details
from .test_event_discovery import candidate, empty_details, record


@pytest.fixture
def config():
    return load_radar_config(
        Settings(database_url="postgresql://unused", _env_file=None).eureka_radar_config_path
    )


@pytest.fixture
def guateque():
    path = Path(__file__).parents[2] / "fixtures/eureka/mg_mic_057_2026.json"
    return json.loads(path.read_text(encoding="utf-8"))


COMMERCIAL_TITLE = "Suministro de papelería"


def evaluate(config, guateque, quality, *, title=COMMERCIAL_TITLE, confirmed=False):
    value = record(guateque, title=title)
    base = details() if confirmed else empty_details()
    return evaluate_alert(
        radar_process(value),
        candidate(value, config),
        replace(base, quality=quality),
        config,
        30_000_000,
    )


def codes(decision):
    return {reason["code"] for reason in decision.reasons}


def test_without_documents_metadata_alert_stays_provisional(config, guateque):
    decision = evaluate(config, guateque, {"document_status": "unavailable"})
    assert decision.create
    assert not decision.confirmed
    assert decision.snapshot["evidence_level"] == "metadata_only"
    assert "document_sufficiency" not in decision.snapshot
    assert "documents_unavailable" in codes(decision)


def test_undeclared_sufficiency_keeps_the_previous_decision(config, guateque):
    # Rutas que no evalúan suficiencia (p. ej. Radar Socrata) quedan idénticas.
    decision = evaluate(config, guateque, {})
    assert not decision.create
    assert decision.snapshot["evidence_level"] == "document_confirmed"
    assert "document_sufficiency" not in decision.snapshot
    assert "documents_insufficient" not in codes(decision)


def test_sufficient_documents_without_confirmation_may_drop_provisional_alert(config, guateque):
    decision = evaluate(config, guateque, {"document_sufficiency": "sufficient"})
    assert not decision.create
    assert decision.snapshot["evidence_level"] == "document_confirmed"
    assert decision.snapshot["document_status"] == "available"
    assert decision.snapshot["document_sufficiency"] == "sufficient"
    assert "documents_insufficient" not in codes(decision)


def test_insufficient_documents_are_not_negative_evidence(config, guateque):
    decision = evaluate(config, guateque, {"document_sufficiency": "insufficient"})
    assert decision.create
    assert not decision.confirmed
    assert decision.review_required
    assert decision.snapshot["evidence_level"] == "metadata_only"
    assert decision.snapshot["document_status"] == "available"
    assert decision.snapshot["document_sufficiency"] == "insufficient"
    assert decision.snapshot["category"]
    assert "documents_insufficient" in codes(decision)
    assert "documents_unavailable" not in codes(decision)


def test_confirmed_match_with_insufficient_documents_keeps_confirmation_and_review(
    config, guateque
):
    decision = evaluate(
        config,
        guateque,
        {"document_sufficiency": "insufficient"},
        title="Gestión de eventos",
        confirmed=True,
    )
    assert decision.create
    assert decision.confirmed
    assert decision.review_required
    assert decision.snapshot["evidence_level"] == "document_confirmed"
    assert "documents_insufficient" in codes(decision)


@pytest.mark.parametrize("sufficiency", ["sufficient", "insufficient"])
def test_scoring_is_independent_of_sufficiency(config, guateque, sufficiency):
    baseline = evaluate(config, guateque, {})
    decision = evaluate(config, guateque, {"document_sufficiency": sufficiency})
    assert decision.snapshot["score"] == baseline.snapshot["score"]
    assert decision.priority == baseline.priority
    assert decision.snapshot["candidate_matches"] == baseline.snapshot["candidate_matches"]


def test_unknown_sufficiency_value_is_ignored(config, guateque):
    decision = evaluate(config, guateque, {"document_sufficiency": "partial?"})
    assert not decision.create
    assert "document_sufficiency" not in decision.snapshot
