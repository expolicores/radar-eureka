"""EUREKA_SECOP1_DOCUMENTS_ENABLED: OFF conserva metadata_only; ON solo agrega evidencia verificada.

Sin red, sin Edge/CDP y sin base de datos.
"""

import hashlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from public_procurement.documents.adapters.retry import RetryOnceDownloader
from public_procurement.documents.adapters.routing import DatasetRoutingDownloader
from public_procurement.documents.adapters.secop1_verified import (
    MANIFEST_FORMAT,
    Secop1VerifiedCatalog,
)
from public_procurement.documents.services import (
    SECOP1_DOCUMENT_DATASET,
    build_document_service,
)
from public_procurement.eureka.domain.radar import AlertDecision
from public_procurement.licitaciones_cdp import services as operation
from public_procurement.licitaciones_cdp.adapters import LicitacionesInfoSource, provider_metadata
from public_procurement.shared import secop1
from public_procurement.shared.config import Settings

from .test_licitaciones_operations import FakeRepository, FakeSource, candidate

CONSTANCIA = "26-13-14824613"
LINK = f"https://www.contratos.gov.co/consultas/detalleProceso.do?numConstancia={CONSTANCIA}"
HEADERS = ["Nombre", "Tipo", "Tamaño", "Fecha publicación del documento", "Documento"]
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def path(n):
    return f"/2020/2020Q2/2026/INVMC/1/{CONSTANCIA}/INVMC_PROCESO_{CONSTANCIA}_1_{n}.pdf"


def secop1_row(**changes):
    values = {
        "key_config": "secop1",
        "id_ultima_fase": None,
        "id_fuente_contract": "2",
        "raw_source_reference": {"Link": LINK},
        **changes,
    }
    return candidate(**values)


def inventory_body(names):
    rows = [
        [
            name,
            "<img src='/img/extensiones/pdf.svg' class='table_icono_tipo' />",
            "<span class='text-nowrap'>552 KB</span>",
            "26-11-2026 <br> 06:27 pm",
            f"<a onclick='window.openDocumentoSecop1(\"{path(n)}\")'>"
            "<i class='icon-Descargas-click'></i> Descargar</a>",
        ]
        for n, name in enumerate(names, 1)
    ]
    return {
        "status": 1,
        "cantidad": len(rows),
        "documentos": {"encabezados": HEADERS, "campos": rows},
    }


def catalog(root: Path, *numbers: int) -> Secop1VerifiedCatalog:
    entries = []
    for n in numbers:
        digest = hashlib.sha256(PDF).hexdigest()
        target = root / "sha256" / digest[:2] / digest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(PDF)
        entries.append(
            {
                "document_id": secop1.document_identity(CONSTANCIA, path(n)),
                "constancia": CONSTANCIA,
                "relative_path": path(n),
                "sha256": digest,
                "observed_size": len(PDF),
                "content_type": "application/pdf",
            }
        )
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(
        json.dumps({"format": MANIFEST_FORMAT, "documents": entries}), encoding="utf-8"
    )
    return Secop1VerifiedCatalog(root)


def source_with(monkeypatch, row, *, secop1_catalog=None, inventory=None):
    observer = Mock()
    source = LicitacionesInfoSource(observer, secop1_catalog=secop1_catalog)
    process = source._with_secop1_capability(row)
    process = source.modules["sources"].annotate_source(process)
    source.processes = {process["source_identity"]: process}
    source.client = Mock()
    source.client.post.return_value = inventory
    monkeypatch.setattr(
        source.modules["freshness"], "apply_freshness", lambda *a: ([process], {}, [])
    )
    monkeypatch.setattr(
        source.modules["validity"], "apply_validity", lambda *a: ([process], {}, [])
    )
    fetch_inventory = Mock(side_effect=AssertionError("SECOP II inventory must not run"))
    monkeypatch.setattr(source.modules["cdp_runtime"], "fetch_inventory", fetch_inventory)
    return source, process, observer


# --- Etapa 0: caracterización con flag OFF -------------------------------------------------


def test_off_secop1_stays_metadata_only_without_any_provider_request(monkeypatch):
    # Arrange
    source, process, observer = source_with(monkeypatch, secop1_row())
    # Act
    documents = source.fetch(process["source_identity"])
    # Assert
    assert process["source_identity"] == f"secop1:{CONSTANCIA}"
    assert process["document_capable"] is False
    assert documents == []
    observer.assert_called_once_with("metadata_only", {"source": "secop1"})
    source.client.post.assert_not_called()


def test_off_service_builds_source_exactly_as_before():
    settings = Settings(database_url="sqlite://", _env_file=None)
    assert operation.secop1_source_options(settings) == {}


def test_off_document_service_keeps_the_exact_secop2_downloader(tmp_path):
    settings = Settings(
        database_url="sqlite://", _env_file=None, local_storage_path=tmp_path / "documents"
    )
    service = build_document_service(Mock(), settings, retry_once=True)
    assert isinstance(service.downloader, RetryOnceDownloader)


def test_metadata_identity_is_the_constancia_even_across_commercial_profiles():
    first = provider_metadata(secop1_row(profile_id="730001"))
    second = provider_metadata(secop1_row(profile_id="730002", id_contrato="99"))
    assert first["source_identity"] == second["source_identity"] == f"secop1:{CONSTANCIA}"


@pytest.mark.parametrize("constancia", ["ABC", "2026-13-1", "26-13-1%20"])
def test_non_canonical_constancia_never_becomes_secop1_identity(constancia):
    row = secop1_row(
        raw_source_reference={
            "Link": f"https://www.contratos.gov.co/consultas/detalleProceso.do?numConstancia={constancia}"
        }
    )
    identity = provider_metadata(row)["source_identity"]
    assert not str(identity).startswith("secop1:")


# --- Etapa 1: flag ON ---------------------------------------------------------------------


def test_on_capability_is_explicit_and_requires_no_phase(monkeypatch, tmp_path):
    _, process, _ = source_with(
        monkeypatch, secop1_row(), secop1_catalog=Secop1VerifiedCatalog(None)
    )
    assert process["document_capability"]["strategy"] == "secop1_inventory"
    assert process["document_capable"] is True


def test_on_only_verified_binaries_reach_the_pipeline_with_reference(monkeypatch, tmp_path):
    # Arrange
    verified = catalog(tmp_path / "verified", 1)
    source, process, observer = source_with(
        monkeypatch,
        secop1_row(),
        secop1_catalog=verified,
        inventory=inventory_body(["Invitación", "Estudios previos"]),
    )
    # Act
    documents = source.fetch(process["source_identity"])
    # Assert
    endpoint, payload = source.client.post.call_args.args
    assert endpoint == "/cliente/contratos/obtener-documentos-proceso"
    assert payload["idUltimaFase"] is None
    assert len(documents) == 1
    document = documents[0]
    assert document.dataset_id == SECOP1_DOCUMENT_DATASET
    assert document.portfolio_id == f"secop1:{CONSTANCIA}"
    assert document.acquisition_reference == path(1)
    assert document.source_url is None
    assert document.original_name == "Invitación.pdf"
    observer.assert_any_call("secop1_documents_pending", {"pending": 1, "available": 1})


def test_on_without_verified_binaries_degrades_to_metadata_only(monkeypatch, tmp_path):
    source, process, observer = source_with(
        monkeypatch,
        secop1_row(),
        secop1_catalog=Secop1VerifiedCatalog(None),
        inventory=inventory_body(["Invitación"]),
    )
    assert source.fetch(process["source_identity"]) == []
    observer.assert_any_call("secop1_documents_pending", {"pending": 1, "available": 0})


def test_on_does_not_change_secop2_inventory(monkeypatch, tmp_path):
    row = candidate()
    _, process, _ = source_with(monkeypatch, row, secop1_catalog=Secop1VerifiedCatalog(None))
    assert "document_capability" not in process
    assert process["document_capable"] is True


def test_on_document_service_routes_by_dataset(tmp_path):
    settings = Settings(
        database_url="sqlite://",
        _env_file=None,
        local_storage_path=tmp_path / "documents",
        eureka_secop1_documents_enabled=True,
    )
    service = build_document_service(Mock(), settings, retry_once=True)
    assert isinstance(service.downloader, DatasetRoutingDownloader)
    assert isinstance(service.downloader.routes["dmgg-8hin"], RetryOnceDownloader)


@pytest.mark.parametrize(
    ("event", "data", "warning", "partial"),
    [
        (
            "secop1_documents_pending",
            {"pending": 1, "available": 1},
            "secop1_verified_binary_unavailable",
            True,
        ),
        (
            "secop1_documents_pending",
            {"pending": 1, "available": 0},
            "secop1_verified_binary_unavailable",
            False,
        ),
        ("secop1_inventory_issues", {"count": 1}, "secop1_inventory_issues", True),
    ],
)
def test_missing_secop1_evidence_is_an_explicit_review_state(
    monkeypatch, event, data, warning, partial
):
    # Arrange
    repo = FakeRepository()
    observers = []
    pipeline = Mock()

    def enrich(record, stage):
        observers[0](event, data)
        return SimpleNamespace(
            process_id=uuid.uuid4(),
            opportunity_id=uuid.uuid4(),
            enrichment_status="consolidated",
            score=65,
            quality={},
        )

    pipeline.enrich.side_effect = enrich
    monkeypatch.setattr(
        operation,
        "evaluate_source_alert",
        lambda *a: AlertDecision(True, True, "high", False, [], {}),
    )
    settings = Settings(database_url="sqlite://", _env_file=None, licitaciones_profile_id="730001")

    def factory(observer):
        observers.append(observer)
        return FakeSource([candidate()])

    svc = operation.LicitacionesInfoRunService(repo, settings, factory, lambda *a: pipeline)
    # Act
    run = svc.run()
    # Assert
    item = run["items"][0]
    assert warning in {w["code"] for w in item["warnings"]}
    assert item["document_review"].get("partial_document_coverage", False) is partial


@pytest.fixture(autouse=True)
def configured_commercial_profile(monkeypatch):
    monkeypatch.setenv("LICITACIONES_PROFILE_ID", "730001")
