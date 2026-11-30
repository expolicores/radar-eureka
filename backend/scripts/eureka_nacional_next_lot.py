"""Propose the next EN-01 lots from the national panel (offline; never executes anything).

Reads the consolidated panel (every stored run plus the human review registry) and proposes,
separately, SECOP II inventories, SECOP I inventories and governing-document acquisitions.
Each lot carries exact identities, operational limits, an estimated budget and the same
hash the existing executors verify, so it can be reviewed and authorized before any real
operation. Generating a proposal makes no request and creates no run directory; only the
proposal file ``panel/next_lot.json`` is written.

Order: open processes with the nearest closing day first; within a day, human interest,
favorable or uncertain signals before indications of required experience, commercial
priority A before B, clear goods before mixed. Processes with experience confirmed as
required are kept in the list but never proposed.
"""

import argparse
import json
import os
from datetime import timedelta

import eureka_nacional_en01 as runner
import eureka_nacional_inventory_batch as inventory_batch
import eureka_nacional_panel as panel_module
import eureka_nacional_targeted_documents as targeted
from spike_licitaciones_info import SpikeError

PROPOSAL_FILE = "next_lot.json"
SECOP2_INVENTORY_MAX = 8
SECOP2_INVENTORY_CREDITS = 25
SECOP2_INVENTORY_SECONDS = 300
SECOP1_INVENTORY_MAX = 5
DOCUMENT_MAX = 8
MIN_LEAD = timedelta(hours=6)
NOT_PROPOSED_GROUPS = {"experience_required", "human_requirement"}
CANDIDATE_VIEWS = {"open", "validity_review"}
UNCONFIRMED = "_vigencia_por_confirmar"
LOW_GROUPS = {"experience_indications"}


def rank(record):
    human = record["human"]
    return (
        (record.get("deadline_at") or "9999")[:10],
        0 if human["commercial"] == "interesting" else 1,
        2 if record["group"] in LOW_GROUPS else 0 if record["group"] != "not_analyzed" else 1,
        {"A": 0, "B": 1}.get(record["commercial"]["priority"], 2),
        record["commercial"]["confidence"] == "mixed_review",
        record.get("deadline_at") or "9999",
        record["key"],
    )


def screen(record, now):
    """Reason a record is not proposed, or None."""
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    if record["view"] not in CANDIDATE_VIEWS:
        return f"vista_{record['view']}"
    if (record.get("budget") or {}).get("status") == "over_limit":
        return "cuantia_igual_o_superior_al_limite"
    if record["procedure"]["nature"] == "preparatory":
        return "procedimiento_preparatorio"
    if record["procedure"]["nature"] == "undetermined":
        return "naturaleza_por_confirmar"
    if deadline is not None and deadline - now < MIN_LEAD:
        return "cierre_inminente"
    if record["human"]["commercial"] == "not_interesting":
        return "descartado_comercialmente_por_el_titular"
    if record["human"]["experience"]:
        return "ya_revisado_por_el_titular"
    if record["group"] in NOT_PROPOSED_GROUPS:
        return "experiencia_exigida"
    if record["source"] not in {"secop1", "secop2"}:
        return "fuente_no_secop"
    return None


def window_files(root, run):
    return sorted((root / run).glob("window_reevaluation_*d.json"))


def secop2_inventory_lots(root, candidates, skipped):
    groups = {}
    for record in candidates:
        if record["source"] != "secop2" or record.get("inventory"):
            continue
        chosen, detail = None, "sin_reevaluacion_de_ventana"
        for entry in record["runs"]:
            for path in window_files(root, entry["run"]):
                days = int(path.stem.split("_")[-1][:-1])
                try:
                    inventory_batch.build_plan(root, entry["run"], days, [record["key"]])
                except ValueError as error:
                    detail = str(error)
                    continue
                chosen = (entry["run"], days)
                break
            if chosen:
                break
        if chosen is None:
            skipped.append(
                {"identity": record["key"], "reason": "sin_corrida_inventariable", "detail": detail}
            )
            continue
        groups.setdefault(chosen, []).append(record)
    lots = []
    for (run, days), records in groups.items():
        identities = [r["key"] for r in records[:SECOP2_INVENTORY_MAX]]
        plan = inventory_batch.build_plan(
            root,
            run,
            days,
            identities,
            credit_limit=SECOP2_INVENTORY_CREDITS,
            duration_seconds=SECOP2_INVENTORY_SECONDS,
        )
        lots.append(
            {
                "kind": "secop2_inventory",
                "source_run": run,
                "batch_sha256": plan["batch_sha256"],
                "items": [summary(r) for r in records[:SECOP2_INVENTORY_MAX]],
                "deferred": [r["key"] for r in records[SECOP2_INVENTORY_MAX:]],
                "limits": plan["limits"],
                "budget": plan["budget"],
                "prior_attempts": {k: v for k, v in plan["prior_attempts"].items() if v},
                "commands": [
                    f"eureka_nacional_inventory_batch.py plan {run} --recent-days {days} "
                    + " ".join(f"--identity {i}" for i in identities)
                    + f" --credit-limit {SECOP2_INVENTORY_CREDITS}"
                    f" --duration-seconds {SECOP2_INVENTORY_SECONDS}",
                    "eureka_nacional_inventory_batch.py preflight <corrida_del_plan>",
                    f"eureka_nacional_inventory_batch.py run <corrida_del_plan> "
                    f"--expect-sha256 {plan['batch_sha256']}",
                ],
            }
        )
    return lots


def secop1_inventory_lots(root, candidates, skipped):
    groups = {}
    for record in candidates:
        if record["source"] != "secop1" or record.get("inventory"):
            continue
        constancia = record["key"].removeprefix("secop1:")
        chosen = None
        for entry in record["runs"]:
            source = root / entry["run"]
            for from_queue in (False, True):
                if from_queue and not (source / runner.SECOP1_QUEUE_FILE).is_file():
                    continue
                try:
                    runner.secop1_recovery_digest(
                        source, [constancia], from_queue=from_queue, root=root
                    )
                except (SpikeError, OSError, ValueError, KeyError):
                    continue
                chosen = (entry["run"], from_queue)
                break
            if chosen:
                break
        if chosen is None:
            skipped.append({"identity": record["key"], "reason": "sin_corrida_inventariable"})
            continue
        groups.setdefault(chosen, []).append(record)
    lots = []
    for (run, from_queue), records in groups.items():
        constancias = [r["key"].removeprefix("secop1:") for r in records[:SECOP1_INVENTORY_MAX]]
        digest, core = runner.secop1_recovery_digest(
            root / run, constancias, from_queue=from_queue, root=root
        )
        flags = " ".join(f"--secop1-constancia {c}" for c in constancias)
        lots.append(
            {
                "kind": "secop1_inventory",
                "source_run": run,
                "selection": "candidate_queue" if from_queue else "original_selection",
                "batch_sha256": digest,
                "items": [summary(r) for r in records[:SECOP1_INVENTORY_MAX]],
                "deferred": [r["key"] for r in records[SECOP1_INVENTORY_MAX:]],
                "limits": {
                    "request_credit_limit": core["request_credit_limit"],
                    "duration_seconds": runner.DURATION_SECONDS,
                    "posts": 0,
                    "downloads": 0,
                    "feed_requests": 0,
                },
                "budget": {"expected_credits": len(constancias)},
                "commands": [
                    f"eureka_nacional_en01.py --secop1-inventory-from {run} "
                    + ("--secop1-from-queue " if from_queue else "")
                    + f"{flags} --secop1-expect-sha256 {digest}"
                ],
            }
        )
    return lots


def governing_candidate(record):
    """The governing document to acquire, or (None, reason)."""
    rectors = [
        d
        for d in record.get("documents", [])
        if d.get("role") == "primary" or d.get("role_hint") == "primary"
    ]
    if not rectors:
        return None, "sin_rector_identificado"
    # A document governing by its name comes before one that is only hinted as governing.
    rectors.sort(key=lambda d: d.get("role") != "primary")
    for doc in rectors:
        if doc.get("held"):
            return None, "rector_ya_descargado"
        if doc.get("size_blocked"):
            continue
        if doc.get("attempts") or any(
            (e.get("status") or "").startswith("download") for e in doc.get("events", [])
        ):
            continue
        if doc.get("extension") not in (None, "pdf"):
            continue
        return doc, None
    if any(d.get("size_blocked") for d in rectors):
        return None, "bloqueado_por_tamano"
    return None, "intento_ya_consumido"


def document_lots(root, candidates, skipped):
    groups, secop1_queues = {}, {}
    for record in candidates:
        if record.get("inventory") != "complete" or record.get("analysis"):
            continue
        doc, reason = governing_candidate(record)
        if doc is None:
            skipped.append({"identity": record["key"], "reason": reason})
            continue
        if record["source"] == "secop1":
            secop1_queues.setdefault(record["key"], doc)
            continue
        chosen = None
        for entry in reversed(record["runs"]):
            try:
                targeted.preview_plan(root / entry["run"], [doc["document_id"]])
            except (ValueError, KeyError, TypeError, OSError):
                continue
            chosen = entry["run"]
            break
        if chosen is None:
            skipped.append({"identity": record["key"], "reason": "documento_no_planificable"})
            continue
        groups.setdefault(chosen, []).append((record, doc))
    lots = []
    for run, pairs in groups.items():
        pairs = pairs[:DOCUMENT_MAX]
        ids = [doc["document_id"] for _, doc in pairs]
        items, digest, *_ = targeted.preview_plan(root / run, ids)
        lots.append(
            {
                "kind": "secop2_documents",
                "source_run": run,
                "batch_sha256": digest,
                "items": [
                    {
                        **summary(record),
                        "document_id": doc["document_id"],
                        "document": doc["name"],
                        "displayed_size": doc.get("displayed_size"),
                    }
                    for record, doc in pairs
                ],
                "limits": {
                    "documents": len(items),
                    "max_bytes_per_document": targeted.DEFAULT_MAX_BYTES,
                    "seconds_per_document": 12,
                    "retries": 0,
                    "fallback": "Edge streaming solo tras HTTP 403 directo, si se autoriza",
                },
                "budget": {
                    "max_downloads": len(items),
                    "max_bytes": len(items) * targeted.DEFAULT_MAX_BYTES,
                    "licitaciones_credits": 0,
                },
                "commands": [
                    f"eureka_nacional_targeted_documents.py plan {run} "
                    + " ".join(f"--document {i}" for i in ids)
                    + f" --expect-sha256 {digest}",
                    f"eureka_nacional_targeted_documents.py acquire-secop2 <plan> "
                    f"--expect-sha256 {digest}",
                ],
            }
        )
    for key, doc in secop1_queues.items():
        skipped.append(
            {
                "identity": key,
                "reason": "secop1_requiere_cola_de_adquisicion",
                "detail": doc["name"],
            }
        )
    return lots + pending_secop1_queues(root)


def pending_secop1_queues(root):
    """Existing SECOP I acquisition queues with no recorded attempt (already hash-bound)."""
    lots = []
    for path in sorted(root.glob("en01-*/secop1_queue.json")):
        queue = panel_module.read_json(path, {}) or {}
        if not queue.get("items") or (path.parent / "secop1_attempts").exists():
            continue
        lots.append(
            {
                "kind": "secop1_documents_existing_queue",
                "source_run": path.parent.name,
                "batch_sha256": queue.get("batch_sha256"),
                "items": [
                    {
                        "identity": f"secop1:{i.get('constancia')}",
                        "document": i.get("name"),
                        "displayed_size": i.get("displayed_size"),
                    }
                    for i in queue["items"]
                ],
                "limits": {"posts": queue.get("max_posts"), "retries": 0},
                "commands": [f"eureka_nacional_secop1_acquire.py {path.parent.name}"],
            }
        )
    return lots


def summary(record):
    return {
        "identity": record["key"],
        "deadline_at": record.get("deadline_at"),
        "department": record.get("department"),
        "entity": record.get("entity_name"),
        "object": (record.get("object") or "")[:160],
        "finding": record["group"],
        "commercial_priority": record["commercial"]["priority"],
        "commercial_confidence": record["commercial"]["confidence"],
        "human_commercial": record["human"]["commercial"],
    }


def propose(root, *, now=None, panel=None):
    """Pure proposal: reads stored artifacts only."""
    panel = panel or panel_module.consolidate(root, now=now)
    now = panel_module.parse_deadline(panel["generated_for"])
    dated, unconfirmed, skipped = [], [], []
    for record in panel["records"]:
        reason = screen(record, now)
        if reason is None:
            (dated if record["validity"] == "open" else unconfirmed).append(record)
        elif record["view"] in CANDIDATE_VIEWS:
            skipped.append({"identity": record["key"], "reason": reason})
    dated.sort(key=rank)
    # No closing date: most recently published first, in their own lots, never recommended.
    unconfirmed.sort(key=lambda r: r.get("published_at") or "", reverse=True)
    unconfirmed.sort(key=lambda r: {"A": 0, "B": 1}.get(r["commercial"]["priority"], 2))

    def build(candidates):
        return (
            secop2_inventory_lots(root, candidates, skipped)
            + secop1_inventory_lots(root, candidates, skipped)
            + document_lots(root, candidates, skipped)
        )

    lots = build(dated)
    lots.sort(
        key=lambda lot: (
            min((i.get("deadline_at") or "9999") for i in lot["items"]),
            lot["kind"],
            lot["source_run"],
        )
    )
    later = [
        {**lot, "kind": lot["kind"] + UNCONFIRMED, "validity": "por_confirmar"}
        for lot in build(unconfirmed)
        if not lot["kind"].endswith("existing_queue")
    ]
    later.sort(key=lambda lot: (lot["kind"], lot["source_run"]))
    lots += later
    seen = set()
    for position, lot in enumerate(lots, start=1):
        lot["position"] = position
        # One recommended lot per kind among dated lots: the one with the nearest closing.
        lot["recommended"] = not lot["kind"].endswith(UNCONFIRMED) and lot["kind"] not in seen
        seen.add(lot["kind"])
    reasons = {}
    for item in skipped:
        reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
    return {
        "generated_for": panel["generated_for"],
        "network_requests": 0,
        "executes_nothing": True,
        "lots": lots,
        "not_proposed_by_reason": reasons,
        "not_proposed": skipped,
        "urgent_for_human_decision": [
            {
                "identity": r["key"],
                "deadline_at": r.get("deadline_at"),
                "url": r["url"],
                "finding": r["group"],
                "object": (r.get("object") or "")[:160],
            }
            for r in panel["records"]
            if r.get("urgent")
        ],
        "size_blocked_for_human_review": [
            {"identity": r["key"], "url": r["url"], "deadline_at": r.get("deadline_at")}
            for r in panel["records"]
            if r["view"] in CANDIDATE_VIEWS and r["documents_status"] == "bloqueado_por_tamano"
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--now", help="Reloj de referencia ISO (por defecto, ahora en Bogotá).")
    args = parser.parse_args(argv)
    now = panel_module.parse_deadline(args.now) if args.now else None
    root = runner.OUTPUT_ROOT
    proposal = propose(root, now=now)
    target = root / panel_module.PANEL_DIR
    target.mkdir(exist_ok=True)
    temp = target / f".{PROPOSAL_FILE}.tmp"
    temp.write_text(json.dumps(proposal, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, target / PROPOSAL_FILE)
    for lot in proposal["lots"]:
        print(
            json.dumps(
                {
                    "position": lot["position"],
                    "recommended": lot["recommended"],
                    "kind": lot["kind"],
                    "source_run": lot["source_run"],
                    "batch_sha256": lot["batch_sha256"],
                    "items": [i["identity"] for i in lot["items"]],
                },
                ensure_ascii=False,
            )
        )
    print(json.dumps({"not_proposed_by_reason": proposal["not_proposed_by_reason"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
