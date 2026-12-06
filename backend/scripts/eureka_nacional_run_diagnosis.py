"""Offline diagnosis of a stored national discovery run: what was executed, the coverage it
really reached, and what the document flow can advance now. No provider request.

    python scripts/eureka_nacional_run_diagnosis.py en01-xxxxxxxx
"""

import argparse
import json
import sys
from collections import Counter
from datetime import datetime

import eureka_nacional_en01 as runner
import eureka_nacional_panel as panel_module
import eureka_nacional_ui_documents as flows
from licitaciones_freshness import BOGOTA


def diagnose(root, run_name, now=None):
    now = now or datetime.now(BOGOTA)
    run = root / run_name
    discovery = panel_module.read_json(run / "processes.json", {}) or {}
    metrics = panel_module.read_json(run / "metrics.json", {}) or {}
    cutoff = datetime.fromisoformat(discovery["cutoff"])
    coverage = runner.coverage_summary(discovery, cutoff, int(discovery.get("recent_days") or 3))
    panel = panel_module.consolidate(root, now=now)
    latest = panel.get("latest_discovery") or {}
    by_key = {r["key"]: r for r in panel["records"]}
    new = [by_key[k] for k in latest.get("new_candidates") or [] if k in by_key]
    plan = flows.build_plan(panel, now, "run")
    per_source = {}
    for source in ("secop2", "secop1"):
        rows = [r for r in new if r.get("source") == source]
        per_source[source] = {
            "new_eligible": len(rows),
            "documents_status": dict(Counter(r.get("documents_status") for r in rows)),
            "pending_reason": dict(Counter(r.get("pending_reason") for r in rows)),
            "with_inventory": sum(r.get("inventory") == "complete" for r in rows),
            "governing_held": sum(flows.held_rector(r) is not None for r in rows),
            "analysed": sum(bool(r.get("analysis")) for r in rows),
        }
    stages = Counter(i["stage"] for i in plan["items"])
    return {
        "run": run_name,
        "latest_discovery": latest.get("run"),
        "mode": discovery.get("mode"),
        "runner_status": metrics.get("status"),
        "executed": {
            "feed_pages": len(discovery.get("pages") or []),
            "notices": len(discovery.get("processes") or []),
            "credits_used": metrics.get("request_credits_used"),
            "inventories": metrics.get("with_inventory"),
            "documents_attempted": metrics.get("documents_attempted"),
            "documents_downloaded": metrics.get("documents_downloaded"),
            "ocr_pages": metrics.get("ocr_pages_reported"),
        },
        "limits_then": metrics.get("limits"),
        "stop_reason": discovery.get("stop_reason"),
        "coverage_stored": discovery.get("coverage"),
        "coverage_current_rules": coverage,
        "new_eligible": per_source,
        "plan_now": {
            "secop2_items": len(plan["items"]),
            "secop2_by_stage": dict(stages),
            "secop2_batches": plan["batches"],
            "secop1_inventory": plan["counts"]["secop1_inventory"],
            "secop1_lots": len(plan["secop1_lots"]),
            "manual": dict(Counter(m["reason"] for m in plan["manual"])),
            "excluded": plan["excluded_by_reason"],
            "urgent": [(u["key"], u["deadline_at"], u["reason"]) for u in plan["urgent"]],
            "deferred": len(plan["deferred"]),
            "authorized": plan["authorized"],
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--now", help="Momento de referencia ISO (por defecto, ahora).")
    args = parser.parse_args(argv)
    now = datetime.fromisoformat(args.now) if args.now else None
    result = diagnose(runner.OUTPUT_ROOT, args.run, now)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
