"""Ingesta de binarios SECOP I verificados: identidad, hash, tamaño y firma; sin red."""

import hashlib
import json
from unittest.mock import Mock

import pytest

from public_procurement.documents.adapters.local_storage import LocalBinaryStorage
from public_procurement.documents.adapters.routing import DatasetRoutingDownloader
from public_procurement.documents.adapters.secop1_verified import (
    MANIFEST_FORMAT,
    Secop1CatalogError,
    Secop1VerifiedCatalog,
    VerifiedSecop1Downloader,
)
from public_procurement.documents.domain.document import (
    DOCUMENT_DATASET,
    SECOP1_DOCUMENT_DATASET,
    AcquisitionError,
    SourceDocument,
)
from public_procurement.shared import secop1

CONSTANCIA = "26-13-12345678"
PORTFOLIO = f"secop1:{CONSTANCIA}"
PATH = f"/2020/2020Q2/2026/INVMC/1/{CONSTANCIA}/INVMC_PROCESO_{CONSTANCIA}_1_2.pdf"
DOCUMENT_ID = secop1.document_identity(CONSTANCIA, PATH)
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class CatalogBuilder:
    """Test Data Builder: catálogo local con binarios direccionados por SHA-256."""

    def __init__(self, root):
        self.root, self.entries = root, []

    def with_binary(self, content=PDF, *, path=PATH, document_id=None, **overrides):
        digest = hashlib.sha256(content).hexdigest()
        target = self.root / "sha256" / digest[:2] / digest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        self.entries.append(
            {
                "document_id": document_id or secop1.document_identity(CONSTANCIA, path),
                "constancia": CONSTANCIA,
                "relative_path": path,
                "sha256": digest,
                "observed_size": len(content),
                "content_type": "application/pdf",
                "provenance": {"origin": "eureka-nacional", "receipt": "en01-test"},
                **overrides,
            }
        )
        return self

    def build(self):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "manifest.json").write_text(
            json.dumps({"format": MANIFEST_FORMAT, "documents": self.entries}), encoding="utf-8"
        )
        return Secop1VerifiedCatalog(self.root)


def source(**changes):
    values = {
        "id_documento": DOCUMENT_ID,
        "portfolio_id": PORTFOLIO,
        "original_name": "Invitación.pdf",
        "fecha_carga": None,
        "source_url": None,
        "dataset_id": SECOP1_DOCUMENT_DATASET,
        "acquisition_reference": PATH,
        **changes,
    }
    return SourceDocument(**values)


def test_verified_binary_is_stored_in_the_existing_content_addressed_storage(tmp_path):
    # Arrange
    catalog = CatalogBuilder(tmp_path / "verified").with_binary().build()
    storage = LocalBinaryStorage(tmp_path / "documents")
    # Act
    stored = VerifiedSecop1Downloader(catalog, 1024 * 1024).download(source(), storage)
    # Assert
    digest = hashlib.sha256(PDF).hexdigest()
    assert stored.sha256 == digest
    assert stored.storage_path == f"sha256/{digest[:2]}/{digest}"
    assert stored.observed_size == len(PDF)
    assert stored.content_type == "application/pdf"
    with storage.open_verified(stored.storage_path, digest, len(PDF), 1024) as file:
        assert file.read() == PDF


def test_same_binary_ingested_twice_reuses_the_same_storage_path(tmp_path):
    catalog = CatalogBuilder(tmp_path / "verified").with_binary().build()
    storage = LocalBinaryStorage(tmp_path / "documents")
    downloader = VerifiedSecop1Downloader(catalog, 1024 * 1024)
    first, second = downloader.download(source(), storage), downloader.download(source(), storage)
    assert first == second
    assert len(list((tmp_path / "documents" / "sha256").rglob("*"))) == 2  # dir + file


def test_missing_verified_binary_is_an_explicit_state(tmp_path):
    catalog = CatalogBuilder(tmp_path / "verified").build()
    with pytest.raises(AcquisitionError) as error:
        VerifiedSecop1Downloader(catalog, 1024).download(source(), Mock())
    assert error.value.code == "secop1_verified_binary_unavailable"


def test_without_configured_catalog_nothing_is_available():
    catalog = Secop1VerifiedCatalog(None)
    assert catalog.find(DOCUMENT_ID, PATH) is None
    with pytest.raises(AcquisitionError, match="binario SECOP I verificado"):
        VerifiedSecop1Downloader(catalog, 1024).download(source(), Mock())


def test_tampered_binary_is_rejected_by_hash(tmp_path):
    catalog = CatalogBuilder(tmp_path / "verified").with_binary().build()
    digest = hashlib.sha256(PDF).hexdigest()
    (tmp_path / "verified" / "sha256" / digest[:2] / digest).write_bytes(
        PDF.replace(b"1.4", b"1.7")
    )
    with pytest.raises(AcquisitionError) as error:
        VerifiedSecop1Downloader(catalog, 1024).download(source(), Mock())
    assert error.value.code == "hash_mismatch"


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"<html><body>Error</body></html>", "invalid_content"),
        (b"%PDF-1.4\ntruncated without end marker", "invalid_content"),
    ],
)
def test_html_or_truncated_content_never_becomes_a_version(tmp_path, content, code):
    catalog = CatalogBuilder(tmp_path / "verified").with_binary(content).build()
    with pytest.raises(AcquisitionError) as error:
        VerifiedSecop1Downloader(catalog, 1024).download(
            source(), LocalBinaryStorage(tmp_path / "documents")
        )
    assert error.value.code == code


def test_reference_must_match_document_identity(tmp_path):
    catalog = CatalogBuilder(tmp_path / "verified").with_binary().build()
    other = PATH.replace("_1_2.pdf", "_1_3.pdf")
    with pytest.raises(ValueError, match="verificable"):
        source(acquisition_reference=other)
    downloader = VerifiedSecop1Downloader(catalog, 1024)
    with pytest.raises(AcquisitionError) as error:
        downloader.download(source(dataset_id=DOCUMENT_DATASET, acquisition_reference=None), Mock())
    assert error.value.code == "unsupported_source"


def test_catalog_entry_for_another_path_is_not_reused(tmp_path):
    other = PATH.replace("_1_2.pdf", "_1_3.pdf")
    catalog = CatalogBuilder(tmp_path / "verified").with_binary(path=other).build()
    assert catalog.find(DOCUMENT_ID, PATH) is None


@pytest.mark.parametrize(
    "override",
    [
        {"document_id": f"secop1:{CONSTANCIA}:" + "0" * 64},
        {"constancia": "26-13-99999999"},
        {"content_type": "text/html"},
        {"observed_size": 0},
        {"sha256": "XYZ"},
        {"provenance": {"origin": 1}},
    ],
)
def test_inconsistent_catalog_is_rejected_entirely(tmp_path, override):
    with pytest.raises(Secop1CatalogError):
        CatalogBuilder(tmp_path / "verified").with_binary(**override).build()


def test_contradictory_duplicate_entries_are_rejected(tmp_path):
    builder = CatalogBuilder(tmp_path / "verified").with_binary()
    builder.with_binary(PDF + b"\n")
    builder.entries[1]["document_id"] = builder.entries[0]["document_id"]
    with pytest.raises(Secop1CatalogError, match="contradictorio"):
        builder.build()


def test_unknown_manifest_format_is_rejected(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"format": "x", "documents": []}))
    with pytest.raises(Secop1CatalogError):
        Secop1VerifiedCatalog(tmp_path)


def test_routing_keeps_each_dataset_on_its_own_adapter():
    secop2, secop1_route = Mock(), Mock()
    router = DatasetRoutingDownloader(
        {DOCUMENT_DATASET: secop2, SECOP1_DOCUMENT_DATASET: secop1_route}
    )
    secop2_source = SourceDocument("123", "CO1.NTC.1", "a.pdf", None, "https://x")
    router.download(secop2_source, Mock())
    router.download(source(), Mock())
    assert secop2.download.call_args.args[0] is secop2_source
    assert secop1_route.download.call_args.args[0] == source()
    with pytest.raises(AcquisitionError, match="dataset"):
        DatasetRoutingDownloader({DOCUMENT_DATASET: secop2}).download(source(), Mock())


@pytest.mark.parametrize(
    "changes",
    [
        {"source_url": "https://www.contratos.gov.co/consultas/VerDocumento"},
        {"acquisition_reference": None},
        {"portfolio_id": "secop1:26-13-99999999"},
        {"portfolio_id": "licitaciones_info:730001:1"},
    ],
)
def test_secop1_source_document_requires_verifiable_identity(changes):
    with pytest.raises(ValueError, match="verificable"):
        source(**changes)


def test_secop2_source_document_contract_is_unchanged():
    document = SourceDocument("123", "CO1.NTC.1", "a.pdf", None, "https://x")
    assert document.dataset_id == DOCUMENT_DATASET
    assert document.acquisition_reference is None
    with pytest.raises(ValueError, match="SECOP II"):
        SourceDocument("123", "CO1.NTC.1", "a.pdf", None, None, DOCUMENT_DATASET, "/x/y.pdf")
    with pytest.raises(ValueError, match="no soportado"):
        SourceDocument("123", "CO1.NTC.1", "a.pdf", None, None, "otro")
