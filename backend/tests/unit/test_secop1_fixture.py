"""Fixture SECOP I real (Betéitiva) y herramienta de preparación; sin red ni base de datos."""

import hashlib
import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest

from public_procurement.documents.adapters.local_storage import LocalBinaryStorage
from public_procurement.documents.adapters.secop1_verified import (
    Secop1VerifiedCatalog,
    VerifiedSecop1Downloader,
)
from public_procurement.documents.domain.document import SECOP1_DOCUMENT_DATASET, SourceDocument
from public_procurement.extraction.adapters.pdf import extract_pdf
from public_procurement.extraction.domain.content import ExtractionLimits
from public_procurement.licitaciones_cdp import secop1_inventory
from public_procurement.shared import secop1

BACKEND = Path(__file__).resolve().parents[2]
SCRIPTS = BACKEND / "scripts"
FIXTURE = BACKEND / "tests/fixtures/secop1/beteitiva"
CONSTANCIA = "26-13-14851414"
SHA256 = "48547ead869cce1cada616c42fd82e2e2899d50a4dfe7d40987032dbafd2c311"
PATH = (
    "/2020/2020Q2/2026/DA/21509215/26-13-14851414/DA_PROCESO_26-13-14851414_21509215_140899271.pdf"
)
DOCUMENT_ID = secop1.document_identity(CONSTANCIA, PATH)

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def tool():
    return importlib.import_module("secop1_fixture_manifest")


def test_versioned_binary_matches_manifest_hash_and_size():
    content = (FIXTURE / "sha256" / SHA256[:2] / SHA256).read_bytes()
    assert hashlib.sha256(content).hexdigest() == SHA256
    assert len(content) == 255_827
    assert content.startswith(b"%PDF-")
    assert b"%%EOF" in content[-1024:]


def test_versioned_catalog_is_ingested_by_the_existing_storage(tmp_path):
    # Arrange
    catalog = Secop1VerifiedCatalog(FIXTURE)
    source = SourceDocument(
        DOCUMENT_ID,
        f"secop1:{CONSTANCIA}",
        "ESTUDIOS PREVIOS.pdf",
        None,
        None,
        SECOP1_DOCUMENT_DATASET,
        PATH,
    )
    # Act
    stored = VerifiedSecop1Downloader(catalog, 20 * 1024 * 1024).download(
        source, LocalBinaryStorage(tmp_path)
    )
    # Assert
    assert (stored.sha256, stored.observed_size) == (SHA256, 255_827)
    assert catalog.entries[DOCUMENT_ID].provenance["acquisition_run"] == "en01-target_uc9h1l8y"


def test_versioned_pdf_has_native_text_pages(tmp_path):
    pdf = tmp_path / "estudios_previos.pdf"
    shutil.copyfile(FIXTURE / "sha256" / SHA256[:2] / SHA256, pdf)
    parsed = extract_pdf(pdf, ExtractionLimits())
    assert parsed.page_count == 8
    assert sum(len(f.text) for f in parsed.fragments) > 0


def test_replay_inventory_selects_the_same_documents_as_the_regional_rule():
    replay = json.loads((FIXTURE / "replay.json").read_text(encoding="utf-8"))
    comparison = importlib.import_module("secop1_flag_comparison")
    client = comparison.ReplayClient(replay["inventories"], {12351893: CONSTANCIA})
    inventory = secop1_inventory.fetch_inventory(
        client.post, id_contrato=12351893, id_fuente_contract=2, constancia=CONSTANCIA
    )
    select = importlib.import_module("spike_licitaciones_info").select_documents
    selected = select(inventory.documents, 2)
    assert inventory.issues == []
    assert len(inventory.documents) == 4
    assert [d.original_name for d in selected] == ["Invitación", "ESTUDIOS PREVIOS"]
    assert len(client.requests) == 1
    assert client.requests[0]["idUltimaFase"] is None


def test_replay_is_limited_to_the_regional_process_contract():
    replay = json.loads((FIXTURE / "replay.json").read_text(encoding="utf-8"))
    (process,) = replay["processes"]
    assert set(process) - {"raw_source_reference", "reconstructed_fields"} == set(
        tool().PROCESS_FIELDS
    )
    assert "commercial_priority" not in json.dumps(replay)
    assert process["raw_source_reference"]["Link"].endswith(f"numConstancia={CONSTANCIA}")


# --- Herramienta de preparación (artefactos sintéticos con la forma de Nacional) ----------


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
SYNTH = "26-13-12345678"
SYNTH_PATH = f"/2020/X/{SYNTH}/INVMC_PROCESO_{SYNTH}_1_2.pdf"
SYNTH_ID = secop1.document_identity(SYNTH, SYNTH_PATH)


def nacional(root: Path, content: bytes = PDF) -> Path:
    run = root / "en01-synthetic"
    digest = hashlib.sha256(content).hexdigest()
    binary = run / "binaries" / "sha256" / digest[:2] / digest
    binary.parent.mkdir(parents=True)
    binary.write_bytes(content)
    receipt = {
        "storage_path": f"sha256/{digest[:2]}/{digest}",
        "sha256": digest,
        "observed_size": len(content),
        "content_type": "application/pdf",
    }
    (run / "download_receipts.json").write_text(json.dumps({f"{SYNTH_ID}:pdf": receipt}))
    row = {field: f"x-{field}" for field in tool().PROCESS_FIELDS}
    row.update(
        source_identity=f"secop1:{SYNTH}",
        process_reference="licitaciones_info:730001:1",
        id_contrato="1",
        commercial_priority="A",
    )
    (run / "processes.json").write_text(
        json.dumps({"cutoff": "2026-11-27T00:00:00-05:00", "processes": [row]})
    )
    document = {
        "document_id": SYNTH_ID,
        "name": "Invitación",
        "extension": "pdf",
        "relative_path": SYNTH_PATH,
        "displayed_size": "1 KB",
    }
    (run / "documents.json").write_text(
        json.dumps([{"process_reference": "licitaciones_info:730001:1", "documents": [document]}])
    )
    return root


def generate(root: Path, output: Path) -> int:
    return tool().main(
        [
            "--nacional-root",
            str(root),
            "--source-run",
            "en01-synthetic",
            "--constancia",
            SYNTH,
            "--document-id",
            SYNTH_ID,
            "--output",
            str(output),
        ]
    )


def test_tool_output_is_deterministic_and_catalog_compatible(tmp_path):
    root = nacional(tmp_path / "nacional")
    assert generate(root, tmp_path / "a") == 0
    assert generate(root, tmp_path / "b") == 0
    for name in ("manifest.json", "replay.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    catalog = Secop1VerifiedCatalog(tmp_path / "a")
    assert catalog.find(SYNTH_ID, SYNTH_PATH) is not None
    replay = json.loads((tmp_path / "a" / "replay.json").read_text(encoding="utf-8"))
    assert "commercial_priority" not in replay["processes"][0]


@pytest.mark.parametrize("content", [b"<html>error</html>", b"%PDF-1.4 truncated"])
def test_tool_refuses_unverifiable_binaries(tmp_path, content, capsys):
    root = nacional(tmp_path / "nacional", content)
    assert generate(root, tmp_path / "out") == 1
    assert "no verificable" in capsys.readouterr().out
    assert not (tmp_path / "out" / "manifest.json").exists()


def test_tool_never_writes_inside_nacional(tmp_path, capsys):
    root = nacional(tmp_path / "nacional")
    assert generate(root, root / "out") == 1
    assert "dentro de Nacional" in capsys.readouterr().out


def test_fixture_tools_are_not_runtime_dependencies():
    offenders = [
        str(path.relative_to(BACKEND))
        for path in (BACKEND / "src").rglob("*.py")
        if any(
            name in path.read_text(encoding="utf-8")
            for name in ("secop1_fixture_manifest", "secop1_flag_comparison", "EUREKA NACIONAL")
        )
    ]
    assert offenders == []
