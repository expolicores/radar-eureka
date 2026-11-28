"""Refresh stored EN-01 findings with the current rules, from held binaries only (offline).

For every process of the national panel that has a stored analysis, the held binaries of its
inventory (union of every run) are re-extracted with the same selective OCR plan as stage 3
and the targeted analysis, then classified and assessed with the current rules. Nothing is
forced: a refresh is applied only when a governing document is held, and a stored result
with a complete governing document is kept when the refresh would read less of it. Human
reviews stay separate and never change the outcome.

Each refresh is a new file ``panel/findings_refresh/<UTC timestamp>.json`` holding, per
process, the previous result (file, method, status, finding), the new one and the decision,
so every conclusion keeps its version and provenance. Earlier files are never overwritten.
No network, no downloads, no POST, no IA.
"""

import argparse
import json
import os
from datetime import UTC, datetime

import eureka_nacional_findings_recompute as recompute
import eureka_nacional_panel as panel_module
import eureka_nacional_secop1_flow as secop1
from eureka_nacional_experience import classify_experience
from eureka_nacional_findings import assess_finding

REFRESH_DIR = "findings_refresh"
GOVERNING_ROLES = {"primary", "amendment"}


def governing_held(documents, receipts):
    return [
        d
        for d in documents
        if (d.get("role") in GOVERNING_ROLES or d.get("role_hint") == "primary")
        and f"{d['document_id']}:{d.get('extension') or 'pdf'}" in receipts
    ]


def analysis_view(classification, finding, documents):
    return {
        "status": classification["status"],
        "reason": classification["reason"],
        "review_category": classification["review_category"],
        "method": classification["classification_method"],
        "finding": finding["category"],
        "finding_basis": finding["basis"],
        "warnings": finding["warnings"],
        "complete_primary": classification["document_coverage"]["complete_primary"],
        "indications": [
            {
                "page": i.get("page"),
                "document": i.get("document"),
                "excerpt": str(i.get("excerpt", ""))[:300],
            }
            for i in finding["requirement_indications"][:3]
        ],
        "waivers": [
            {
                "page": e.get("page"),
                "document": e.get("document"),
                "excerpt": " ".join(str(e.get("excerpt", "")).split())[:300],
            }
            for e in classification["evidence"]
            if e["assertion_type"] == "NEG_CONCLUSIVA"
        ][:3],
        "documents": [
            {
                k: d.get(k)
                for k in (
                    "name",
                    "role",
                    "complete",
                    "total_pages",
                    "pending_pages",
                    "receipt_run",
                    "validation_gap",
                )
            }
            for d in documents
        ],
    }


def refresh(root, *, runner, settings, panel=None):
    panel = panel or panel_module.consolidate(root, apply_refresh=False)
    receipts = recompute.held_receipts(root)
    rows = []
    for record in panel["records"]:
        previous = record.get("analysis")
        if not previous or record["source"] not in {"secop1", "secop2"}:
            continue
        inventory = [
            {k: d.get(k) for k in ("document_id", "name", "role", "role_hint", "extension")}
            for d in record.get("documents", [])
        ]
        row = {
            "key": record["key"],
            "previous": {
                k: previous.get(k)
                for k in (
                    "file",
                    "method",
                    "status",
                    "finding",
                    "finding_derived",
                    "complete_primary",
                )
            },
        }
        if not governing_held(inventory, receipts):
            rows.append({**row, "decision": "sin_evidencia_documental_suficiente"})
            continue
        documents = recompute.extract_documents(
            inventory, receipts, runner=runner, settings=settings
        )
        classification = classify_experience(
            documents, inventory_complete=record.get("inventory") == "complete"
        )
        finding = assess_finding(classification, documents)
        new = analysis_view(classification, finding, documents)
        lower = previous.get("complete_primary") is True and not new["complete_primary"]
        rows.append(
            {
                **row,
                "new": new,
                "decision": "conservado_previo_menor_cobertura" if lower else "aplicado",
            }
        )
    return rows


def write_refresh(root, rows, *, now=None):
    target = root / panel_module.PANEL_DIR / REFRESH_DIR
    target.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    path = target / f"{stamp}.json"
    if path.exists():
        raise FileExistsError(f"{path.name} ya existe; no se sobrescribe.")
    temp = target / f".{path.name}.tmp"
    data = {"refreshed_at": stamp, "network_requests": 0, "ai_calls": 0, "rows": rows}
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, path)
    return path


def main(argv=None):
    import eureka_nacional_en01 as runner

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tesseract", default="tesseract")
    args = parser.parse_args(argv)
    root = runner.OUTPUT_ROOT
    settings = runner.settings_for_run(
        root / panel_module.PANEL_DIR, args.tesseract, None, secop1.PASS_PAGES
    )
    rows = refresh(root, runner=runner, settings=settings)
    path = write_refresh(root, rows)
    decisions = {}
    for row in rows:
        decisions[row["decision"]] = decisions.get(row["decision"], 0) + 1
    print(json.dumps({"file": str(path), "decisions": decisions}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
