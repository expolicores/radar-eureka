"""Targeted analysis finds governing PDFs that early runs stored by content without a receipt
file, only when the content-addressed binary exists. Offline, synthetic runs."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_targeted_documents as targeted

SHA = "ab" + "0" * 62


def stage1_run(root, *, with_binary):
    run = root / "en01-early"
    run.mkdir(parents=True)
    documents = [{"document_id": "895847880", "extension": "pdf", "sha256": SHA}]
    (run / "documents.json").write_text(
        json.dumps([{"process_reference": "ref:1", "documents": documents}]), encoding="utf-8"
    )
    if with_binary:
        path = run / "binaries" / "sha256" / SHA[:2] / SHA
        path.parent.mkdir(parents=True)
        path.write_bytes(b"%PDF-1.4\n%%EOF\n")
    return run


def test_a_content_addressed_binary_without_receipt_file_is_found(tmp_path):
    source = stage1_run(tmp_path, with_binary=True)
    target = tmp_path / f"{targeted.TARGET_PREFIX}early_x"
    target.mkdir()

    receipts = targeted._held_receipts({}, source, target)

    run, record = receipts["895847880:pdf"]
    assert run == source
    assert record["storage_path"] == f"sha256/{SHA[:2]}/{SHA}"
    assert record["sha256"] == SHA


def test_no_binary_means_no_receipt(tmp_path):
    source = stage1_run(tmp_path, with_binary=False)
    target = tmp_path / f"{targeted.TARGET_PREFIX}early_x"
    target.mkdir()
    assert "895847880:pdf" not in targeted._held_receipts({}, source, target)
