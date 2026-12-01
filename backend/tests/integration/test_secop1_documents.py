"""PostgreSQL real: acquisition_reference en upsert/migración y comparación OFF/ON SECOP I."""

import importlib
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text

from public_procurement.documents.domain.document import (
    SECOP1_DOCUMENT_DATASET,
    AcquisitionStatus,
    SourceDocument,
    StoredBinary,
)
from public_procurement.documents.repositories import SqlDocumentRepository
from public_procurement.shared import secop1
from public_procurement.shared.config import Settings
from public_procurement.shared.persistence import create_session_factory

from .conftest import migration_config

pytestmark = pytest.mark.integration

BACKEND = Path(__file__).resolve().parents[2]
FIXTURE = BACKEND / "tests/fixtures/secop1/beteitiva"
CONSTANCIA = "26-13-14851414"
STUDY = (
    "/2020/2020Q2/2026/DA/21509215/26-13-14851414/DA_PROCESO_26-13-14851414_21509215_140899271.pdf"
)
INVITATION = (
    "/2020/2020Q2/2026/INVMC/21509215/26-13-14851414/"
    "INVMC_PROCESO_26-13-14851414_21509215_140899274.pdf"
)
SHA256 = "48547ead869cce1cada616c42fd82e2e2899d50a4dfe7d40987032dbafd2c311"
AT = datetime(2026, 11, 27, 12, tzinfo=UTC)


def secop1_source(path: str = STUDY, name: str = "ESTUDIOS PREVIOS.pdf") -> SourceDocument:
    return SourceDocument(
        secop1.document_identity(CONSTANCIA, path),
        f"secop1:{CONSTANCIA}",
        name,
        None,
        None,
        SECOP1_DOCUMENT_DATASET,
        path,
    )


def test_acquisition_reference_column_is_nullable_text(migrated_engine: Engine) -> None:
    columns = {
        c["name"]: c for c in inspect(migrated_engine).get_columns("document", schema="documents")
    }
    assert columns["acquisition_reference"]["nullable"] is True


def test_secop1_upsert_persists_reference_and_is_idempotent(migrated_engine: Engine) -> None:
    # Arrange
    sessions = create_session_factory(migrated_engine)
    process_id = uuid.uuid4()
    source = secop1_source()
    secop2 = SourceDocument("900", "CO1.NTC.1", "a.pdf", None, "https://community.secop.gov.co/x")
    # Act
    for _ in range(2):
        with sessions.begin() as session:
            repository = SqlDocumentRepository(session)
            repository.sync(process_id, source, AT)
            repository.sync(process_id, secop2, AT)
    # Assert
    with sessions() as session:
        repository = SqlDocumentRepository(session)
        documents = repository.list_for(process_id, f"secop1:{CONSTANCIA}")
        found = repository.find_document(source.id_documento)
        rows = session.execute(text("SELECT count(*) FROM documents.document")).scalar_one()
        legacy = repository.find_document("900")
    assert rows == 2
    assert [d.source for d in documents] == [source]
    assert documents[0].source.acquisition_reference == STUDY
    assert found is not None
    assert found.source == source
    assert legacy is not None
    assert legacy.source.acquisition_reference is None


def test_secop1_version_survives_resync_and_metadata_change_requeues(
    migrated_engine: Engine,
) -> None:
    # Arrange
    sessions = create_session_factory(migrated_engine)
    process_id = uuid.uuid4()
    source = secop1_source()
    with sessions.begin() as session:
        SqlDocumentRepository(session).sync(process_id, source, AT)
    with sessions() as session:
        (document,) = SqlDocumentRepository(session).list_for(process_id, source.portfolio_id)
    binary = StoredBinary(SHA256, f"sha256/48/{SHA256}", 255_827, "application/pdf")
    # Act
    with sessions.begin() as session:
        repository = SqlDocumentRepository(session)
        attempt = repository.start_attempt(document, AT)
        assert repository.finish(document, attempt, AT, binary, None, None)
    with sessions.begin() as session:
        SqlDocumentRepository(session).sync(process_id, source, AT)
    with sessions() as session:
        unchanged = SqlDocumentRepository(session).find_document(source.id_documento)
        version = SqlDocumentRepository(session).latest_version(document.id)
    renamed = secop1_source(name="Estudios previos (actualizado).pdf")
    with sessions.begin() as session:
        SqlDocumentRepository(session).sync(process_id, renamed, AT)
    with sessions() as session:
        requeued = SqlDocumentRepository(session).find_document(source.id_documento)
    # Assert
    assert unchanged is not None
    assert unchanged.status is AcquisitionStatus.AVAILABLE
    assert version is not None
    assert (version.sha256, version.observed_size) == (SHA256, 255_827)
    assert requeued is not None
    assert requeued.status is AcquisitionStatus.PENDING


def test_same_document_reached_by_two_processes_is_one_document(migrated_engine: Engine) -> None:
    sessions = create_session_factory(migrated_engine)
    source = secop1_source(INVITATION, "Invitación.pdf")
    first, second = uuid.uuid4(), uuid.uuid4()
    with sessions.begin() as session:
        SqlDocumentRepository(session).sync(first, source, AT)
        SqlDocumentRepository(session).sync(second, source, AT)
    with sessions() as session:
        documents = session.execute(text("SELECT count(*) FROM documents.document")).scalar_one()
        links = session.execute(
            text("SELECT count(*) FROM documents.document_process")
        ).scalar_one()
    assert (documents, links) == (1, 2)


def test_downgrade_refuses_while_secop1_documents_exist(
    migrated_engine: Engine, database_settings: Settings
) -> None:
    # Arrange
    config = migration_config(database_settings)
    sessions = create_session_factory(migrated_engine)
    with sessions.begin() as session:
        SqlDocumentRepository(session).sync(uuid.uuid4(), secop1_source(), AT)
    # Act / Assert
    with pytest.raises(RuntimeError, match="SECOP I"):
        command.downgrade(config, "0020_review_temporal_trace")
    with migrated_engine.begin() as connection:
        connection.execute(text("DELETE FROM documents.document_process"))
        connection.execute(text("DELETE FROM documents.document"))
    command.downgrade(config, "0020_review_temporal_trace")
    columns = {c["name"] for c in inspect(migrated_engine).get_columns("document", "documents")}
    assert "acquisition_reference" not in columns
    command.upgrade(config, "head")


def test_flag_comparison_on_versioned_beteitiva_fixture(
    database_settings: Settings, tmp_path: Path
) -> None:
    """Mismos inputs OFF/ON; ON solo agrega evidencia verificada y estados explícitos."""
    scripts = str(BACKEND / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    comparison = importlib.import_module("secop1_flag_comparison")
    # Act
    assert comparison.main(["--fixture", str(FIXTURE), "--output", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "comparison.json").read_text(encoding="utf-8"))
    off, on = report["off"], report["on"]
    (before,) = off["processes"]
    (after,) = on["processes"]
    # Assert: misma configuración de reglas e identidad.
    assert off["rule_version"] == on["rule_version"]
    assert before["identity"] == after["identity"] == f"secop1:{CONSTANCIA}"
    # OFF: comportamiento actual, sin ninguna solicitud documental.
    assert off["provider_requests"] == 0
    assert before["document_capable"] is False
    assert before["documents"] == []
    assert before["document_status"] == "unavailable"
    assert before["evidence_level"] == "metadata_only"
    assert "metadata_only" in before["warnings"]
    assert before["requires_manual_document_review"] is True
    # ON: inventario (1 solicitud) + solo el binario verificado versionado.
    assert on["provider_requests"] == 1
    assert after["document_capable"] is True
    assert [(d["sha256"], d["acquisition_reference"]) for d in after["documents"]] == [
        (SHA256, STUDY)
    ]
    assert "secop1_verified_binary_unavailable" in after["warnings"]
    assert "partial_document_coverage" in (after["manual_review_reasons"] or [])
    assert after["requires_manual_document_review"] is True
    assert after["document_status"] == "available"
    # Cobertura parcial: no confirmar no es evidencia negativa; la alerta sigue provisional.
    assert after["document_sufficiency"] == "insufficient"
    assert after["evidence_level"] == "metadata_only"
    assert before["decision"]["create"] is after["decision"]["create"] is True
    assert before["alert_created"] is after["alert_created"] is True
    assert after["decision"]["confirmed"] is False
    assert after["decision"]["review_required"] is True
    assert "documents_insufficient" in after["decision"]["reasons"]
    assert after["decision"]["score"] == before["decision"]["score"]
    assert after["decision"]["priority"] == before["decision"]["priority"]
    assert after["coverage"]["coverage_complete"] is True
    assert after["facts"]
    assert all(
        any(p.startswith("ESTUDIOS PREVIOS.pdf#p") for p in f["provenance"]) for f in after["facts"]
    )


LOCAL_CATALOG = BACKEND / ".local/secop1-comparison/catalog-local"


@pytest.fixture(scope="module")
def local_three(database_settings: Settings, tmp_path_factory: pytest.TempPathFactory):
    """Betéitiva completa, Panqueba y Jericó: binarios locales NO versionados."""
    if not (LOCAL_CATALOG / "manifest.json").exists():
        pytest.skip("Catálogo local no versionado ausente (Jericó/Panqueba no se versionan).")
    scripts = str(BACKEND / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    comparison = importlib.import_module("secop1_flag_comparison")
    output = tmp_path_factory.mktemp("local-three")
    assert comparison.main(["--fixture", str(LOCAL_CATALOG), "--output", str(output)]) == 0
    report = json.loads((output / "comparison.json").read_text(encoding="utf-8"))
    return {mode: {p["identity"]: p for p in report[mode]["processes"]} for mode in ("off", "on")}


def test_local_beteitiva_complete_coverage_may_drop_provisional_alert(local_three) -> None:
    before, after = (local_three[m]["secop1:26-13-14851414"] for m in ("off", "on"))
    assert before["alert_created"] is True
    assert after["document_sufficiency"] == "sufficient"
    assert after["evidence_level"] == "document_confirmed"
    assert after["decision"]["create"] is False
    assert after["alert_created"] is False
    assert after["requires_manual_document_review"] is False


def test_local_panqueba_partial_coverage_keeps_provisional_alert(local_three) -> None:
    before, after = (local_three[m]["secop1:26-13-14852082"] for m in ("off", "on"))
    assert before["alert_created"] is True
    assert after["document_sufficiency"] == "insufficient"
    assert after["evidence_level"] == "metadata_only"
    assert after["decision"]["create"] is True
    assert after["alert_created"] is True
    assert after["requires_manual_document_review"] is True
    assert "secop1_verified_binary_unavailable" in after["warnings"]
    assert "documents_insufficient" in after["decision"]["reasons"]


def test_local_jerico_conflict_signals_human_review_without_alert(local_three) -> None:
    before, after = (local_three[m]["secop1:26-13-14853212"] for m in ("off", "on"))
    assert before["decision"]["create"] is False
    assert after["enrichment_status"] == "conflict"
    assert after["decision"]["create"] is False
    assert after["requires_manual_document_review"] is True
    assert "consolidation_conflict" in after["manual_review_reasons"]
    assert "consolidation_conflict" in after["warnings"]
