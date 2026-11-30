"""Offline comparison of governing-document reading strategies on stored binaries.

For every process with a stored analysis (and every human-reviewed process), the governing
documents already held (SHA-256 verified on open) are extracted twice with local OCR only:

* ``anterior``: the previous plan (cover/index, then pages in order, 12 OCR pages);
* ``estructura-v2``: structural probes, section follow-up and one progressive extension.

Both readings are classified with the unchanged classifier and assessed with the unchanged
finding rules, without human reviews, so only the reading strategy differs. Nothing is
downloaded, no provider or SECOP request is made, stored results and reviews are untouched.
The report is written to ``panel/reading_comparison/<timestamp>.json``.
"""

import argparse
import json
import re
import time
from contextlib import contextmanager
from datetime import datetime

import eureka_nacional_en01 as runner
import eureka_nacional_findings_recompute as recompute
import eureka_nacional_secop1_flow as flow
from eureka_nacional_experience import classify_experience
from eureka_nacional_findings import assess_finding
from eureka_nacional_panel import PANEL_DIR, read_json
from licitaciones_freshness import BOGOTA

OUTPUT_DIR = "reading_comparison"
GOVERNING_BYTES = 16 * 1024 * 1024  # same ceiling the targeted analysis grants governing PDFs
LEGACY_TOPIC = re.compile(r"\b(?:experiencia|requisitos? habilitantes?|acreditacion)\b")
ANALYSED_GROUPS = {
    "uncertain",
    "priority_review",
    "experience_indications",
    "confirmed",
    "experience_required",
}


def legacy_targets(fragments, total_pages):
    """The page-location rule before ``estructura-v2`` (kept verbatim for the comparison)."""
    ranked = {}

    def prefer(page, rank):
        if 1 <= page <= total_pages and rank < ranked.get(page, 10):
            ranked[page] = rank

    for fragment in fragments:
        page = fragment.source_locator.get("page_number") or 0
        for raw in fragment.text.splitlines():
            line = flow.normalized(raw).strip()
            if not LEGACY_TOPIC.search(line):
                continue
            if target := flow.PAGE_REFERENCE.search(line) or flow.INDEX_ENTRY.search(line):
                prefer(int(target[1]), 0)
                prefer(int(target[1]) + 1, 1)
            elif len(line) <= 110 and page:
                prefer(page + 1, 1)
                prefer(page + 2, 2)
    return [page for page, _ in sorted(ranked.items(), key=lambda item: (item[1], item[0]))]


@contextmanager
def legacy_strategy():
    saved = (flow.PROBE_FRACTIONS, flow.MAX_EXTENSIONS, flow.ocr_targets)
    flow.PROBE_FRACTIONS, flow.MAX_EXTENSIONS, flow.ocr_targets = (), 0, legacy_targets
    try:
        yield
    finally:
        flow.PROBE_FRACTIONS, flow.MAX_EXTENSIONS, flow.ocr_targets = saved


def governing(documents):
    return [
        d
        for d in documents
        if d.get("role") in {"primary", "amendment"} or d.get("role_hint") == "primary"
    ]


def selected_records(panel):
    return [
        r
        for r in panel["records"]
        if governing(r.get("documents") or [])
        and (
            (r.get("analysis") and (r["analysis"].get("finding") in ANALYSED_GROUPS))
            or (r.get("human") or {}).get("reviewed")
        )
    ]


def read_documents(record, receipts, settings):
    documents, gaps = [], []
    for held_doc in governing(record.get("documents") or []):
        extension = held_doc.get("extension") or "pdf"
        held = receipts.get(f"{held_doc['document_id']}:{extension}")
        if extension not in {"pdf", "docx"} or held is None:
            gaps.append(held_doc.get("name"))
            continue
        run, receipt = held
        storage = runner.spike.LocalBinaryStorage(run / "binaries")
        spike_document = runner.spike.SpikeDocument(
            held_doc.get("name") or "", extension, "", str(held_doc["document_id"])
        )
        stored = runner.StoredBinary(**receipt)
        entry = {
            "document_id": str(held_doc["document_id"]),
            "name": held_doc.get("name") or "",
            "extension": extension,
            "role": held_doc.get("role") or "unknown",
            "role_hint": held_doc.get("role_hint"),
            "role_source": "inventory",
            "complete": False,
        }
        try:
            runner.verify_document_type(storage, stored, spike_document, GOVERNING_BYTES)
            flow.extract_with_ocr_plan(
                runner.extract_document,
                spike_document,
                stored,
                storage,
                settings,
                entry,
                flow.OcrBudget(),
                per_document=flow.GOVERNING_OCR_PAGES,
            )
        except Exception as error:
            gaps.append(f"{held_doc.get('name')}: {type(error).__name__}")
            continue
        documents.append(entry)
    return documents, gaps


def summarize(documents, record):
    if not documents:
        return None
    classification = classify_experience(
        documents, inventory_complete=record.get("inventory") == "complete"
    )
    finding = assess_finding(classification, documents, identifiers=[], human_reviews=[])
    return {
        "status": classification["status"],
        "review_category": classification["review_category"],
        "finding": finding.get("category"),
        "documents": [
            {
                "name": d["name"],
                "total_pages": d.get("total_pages"),
                "pages_seen": len(d.get("pages_seen") or []),
                "ocr_pages": len(d.get("ocr_pages") or []),
                "complete": d.get("complete"),
                "ocr_stop_reason": d.get("ocr_stop_reason"),
                "extensions": (d.get("ocr_policy") or {}).get("extensions", 0),
            }
            for d in documents
        ],
        "evidence": [
            {"page": e.get("page"), "type": e.get("assertion_type"), "excerpt": e.get("excerpt")}
            for e in classification.get("evidence", [])
            if e.get("assertion_type") in {"EXIGENCIA", "NEG_CONCLUSIVA"}
        ][:3],
    }


def compare(root, *, tesseract, tessdata=None, only=None):
    panel = read_json(root / PANEL_DIR / "panel.json", {}) or {}
    receipts = recompute.held_receipts(root)
    target = root / PANEL_DIR / OUTPUT_DIR
    target.mkdir(parents=True, exist_ok=True)
    work = target / "work"
    work.mkdir(exist_ok=True)
    settings = runner.settings_for_run(work, tesseract, tessdata, flow.GOVERNING_OCR_PAGES)
    settings = settings.model_copy(
        update={"document_max_bytes": GOVERNING_BYTES, "extraction_max_bytes": GOVERNING_BYTES}
    )
    rows = []
    for record in selected_records(panel):
        if only and record["key"] not in only:
            continue
        started = time.monotonic()
        with legacy_strategy():
            before_docs, gaps = read_documents(record, receipts, settings)
        after_docs, _ = read_documents(record, receipts, settings)
        rows.append(
            {
                "key": record["key"],
                "panel_group": record.get("group"),
                "human_experience": (record.get("human") or {}).get("experience"),
                "budget": (record.get("budget") or {}).get("status"),
                "not_held": gaps,
                "anterior": summarize(before_docs, record),
                "estructura_v2": summarize(after_docs, record),
                "seconds": round(time.monotonic() - started, 1),
            }
        )
    report = {
        "generated_at": datetime.now(BOGOTA).isoformat(timespec="seconds"),
        "network_requests": 0,
        "strategy": flow.READING_STRATEGY,
        "limits": {
            "governing_ocr_pages": flow.GOVERNING_OCR_PAGES,
            "extension_pages": flow.EXTENSION_PAGES,
            "max_extensions": flow.MAX_EXTENSIONS,
            "run_ocr_pages": flow.RUN_OCR_PAGES,
            "run_ocr_seconds": flow.RUN_OCR_SECONDS,
        },
        "rows": rows,
    }
    path = target / f"{datetime.now(BOGOTA).strftime('%Y%m%dT%H%M%S')}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return path, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tesseract", default=r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    parser.add_argument("--tessdata")
    parser.add_argument("--only", action="append", help="Identidad SECOP (repetible).")
    args = parser.parse_args(argv)
    path, report = compare(
        runner.OUTPUT_ROOT, tesseract=args.tesseract, tessdata=args.tessdata, only=args.only
    )
    changed = [
        r
        for r in report["rows"]
        if r["anterior"]
        and r["estructura_v2"]
        and (r["anterior"]["finding"], r["anterior"]["status"])
        != (r["estructura_v2"]["finding"], r["estructura_v2"]["status"])
    ]
    print(
        json.dumps(
            {"report": str(path), "processes": len(report["rows"]), "changed": len(changed)},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
