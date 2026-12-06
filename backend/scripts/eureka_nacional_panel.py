"""EN-01 national panel: offline consolidation of every stored run by real SECOP identity.

Reads only local artifacts under ``.local/eureka-nacional-spike`` (discovery, inventory,
acquisition and analysis runs) plus the human review registry. No network, no IA, no rule
changes: the classifier's formal status, the visible finding and the human review are shown
side by side and never merged. Writes ``panel/panel.json`` and a self-contained
``panel/panel.html`` (search, filters and sorting in the browser, no external resources).

Nothing is dropped: closed or expired processes go to the history view, commercially
excluded ones to their own view, and every uncertain finding stays visible.
"""

import argparse
import hashlib
import html
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

from eureka_nacional_budget import OVER_LIMIT, assess_budget, load_budget_policy
from eureka_nacional_commercial import assess_commercial, load_commercial_profile
from eureka_nacional_experience import NON_GOVERNING_TITLE, document_title
from eureka_nacional_findings import load_human_reviews
from eureka_nacional_procedure import offers_closed_by_status, procedure_nature
from licitaciones_freshness import BOGOTA

PANEL_DIR = "panel"
REVIEW_ENTRIES_FILE = "review_entries.json"
FLOWS_DIR = "ui_document_flows"
NEXT_LOT_FILE = "next_lot.json"
REFRESH_DIR = "findings_refresh"
URGENT = timedelta(hours=6)
MIB = 1024 * 1024
DOCUMENT_LIMIT = 10 * MIB
SECOP1_PUBLIC = "https://www.contratos.gov.co/consultas/detalleProceso.do?numConstancia="
SECOP2_IDENTITY = re.compile(r"^CO1\.NTC\.\d+$")
SECOP1_IDENTITY = re.compile(r"^secop1:(\d{2}-\d{1,2}-\d{4,12})$")
EXPERIENCE_CONCLUSIONS = {
    "no_experience_requirement_found": "Sin exigencia de experiencia (revisión humana)",
    "experience_requirement_found": "Exige experiencia (revisión humana)",
    "undetermined": "Sin determinar (revisión humana)",
}
COMMERCIAL_ASSESSMENTS = {
    "interesting": "Interesante",
    "not_interesting": "No interesante",
    "pending": "Pendiente",
}
# Visible group: human review first (it never changes the formal status), then the finding.
GROUPS = {
    "human_favorable": (0, "Favorable — confirmado por revisión humana"),
    "confirmed": (1, "Hallazgo confirmado"),
    "priority_review": (2, "Prioritario para revisión humana"),
    "uncertain": (3, "Hallazgo con incertidumbre"),
    "human_undetermined": (3, "Incertidumbre confirmada por revisión humana"),
    "not_analyzed": (4, "Pendiente de análisis documental"),
    "experience_indications": (5, "Indicios de experiencia exigida"),
    "experience_required": (6, "Experiencia exigida"),
    "human_requirement": (7, "Experiencia exigida — confirmada por revisión humana"),
}


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def identity_key(process):
    """Real SECOP identity; other portals keyed by source and contract id (no profile id)."""
    identity = str(process.get("source_identity") or "")
    if SECOP2_IDENTITY.match(identity) or SECOP1_IDENTITY.match(identity):
        return identity
    source = process.get("source") or "otro"
    contract = process.get("id_contrato") or process.get("codigo_proceso") or ""
    if contract:
        return f"{source}:{contract}"
    digest = hashlib.sha256(identity.encode()).hexdigest()[:12]
    return f"{source}:sin_id:{digest}"


def public_url(key, process):
    if SECOP2_IDENTITY.match(key):
        url = process.get("source_url")
        if url and "noticeUID=" in url:
            return url
        return f"https://community.secop.gov.co/Public/Tendering/OpportunityDetail/Index?noticeUID={key}"
    if match := SECOP1_IDENTITY.match(key):
        return SECOP1_PUBLIC + match[1]
    return None


def review_keys(key):
    """Identifiers under which a human review may be registered for this process."""
    keys = {key}
    if match := SECOP1_IDENTITY.match(key):
        keys.add(match[1])
    return keys


def parse_deadline(value):
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=BOGOTA)


def iso_minutes(moment):
    return moment.astimezone(BOGOTA).isoformat(timespec="minutes") if moment else None


def discovery_moment(data):
    """Start of a discovery run: the runner stores its own clock as ``cutoff``.

    Derived runs (inventories, targeted validations, recoveries) have no cutoff: they reuse
    processes found earlier and never count as an observation in the provider feed."""
    if not isinstance(data, dict) or not data.get("cutoff"):
        return None
    return parse_deadline(data["cutoff"])


def run_dirs(root):
    runs = [p for p in root.iterdir() if p.is_dir() and p.name.startswith("en01-")]
    # Oldest first: later runs refine descriptive fields of the same identity.
    return sorted(runs, key=lambda p: (p.stat().st_mtime, p.name))


def _results(data):
    if isinstance(data, dict):
        return data.get("results", [])
    return data if isinstance(data, list) else []


def derived_category(result):
    status, review = result.get("status"), result.get("review_category")
    if status == "no_experience_required":
        return "confirmed"
    if status == "experience_required":
        return "experience_required"
    if review == "explicit_favorable":
        return "priority_review"
    if review == "explicit_requirement":
        return "experience_indications"
    return "uncertain"


def consolidate(
    root, *, now=None, reviews=None, profile=None, apply_refresh=True, budget_policy=None
):
    """One record per identity across every stored run. Pure: reads files only."""
    now = now or datetime.now(BOGOTA)
    profile = profile or load_commercial_profile()
    budget_policy = budget_policy or load_budget_policy()
    reviews = load_human_reviews() if reviews is None else reviews
    runs = run_dirs(root)
    records, ref_to_key, warnings = {}, {}, []
    discoveries = []  # (moment, run name, {key: commercially eligible in that run})

    # 1. Processes (discovery, inventory batches, recoveries, targeted plans).
    for run in runs:
        data = read_json(run / "processes.json")
        if data is None:
            continue
        processes = data.get("processes", []) if isinstance(data, dict) else data
        scope = (data.get("scope") if isinstance(data, dict) else None) or "discovery"
        moment = discovery_moment(data)
        observed = ("discovery", moment) if moment else ("file", _file_moment(run))
        eligible = {}
        # «New in the latest run» follows national searches only: a department-scoped check
        # (for instance a coverage probe) still contributes dates, but never becomes "latest".
        national = (data.get("geography") or {}).get("scope") != "departments"
        # A continuation of a discovery (same window, next pages) is the same discovery.
        alias = (data.get("continuation_of") if isinstance(data, dict) else None) or run.name
        if moment and processes and national:
            existing = next((d for d in discoveries if d[1] == alias), None)
            if existing is not None:
                eligible = existing[2]
            else:
                discoveries.append((moment, alias, eligible))
        for process in processes:
            if not isinstance(process, dict) or not process.get("process_reference"):
                continue
            key = identity_key(process)
            ref_to_key[process["process_reference"]] = key
            record = records.setdefault(
                key,
                {
                    "key": key,
                    "source": process.get("source"),
                    "runs": [],
                    "selected": False,
                    "origin": "autonomous",
                    "inventory_capable": False,
                },
            )
            record["runs"].append({"run": run.name, "scope": scope})
            record.setdefault("_seen", []).append((observed[1], alias, observed[0], run.name))
            if moment:
                eligible[key] = eligible.get(key, False) or process.get("excluded_reason") is None
            record["selected"] |= bool(process.get("sampled"))
            if "manual" in run.name:
                record["origin"] = "manual_import"
            record["inventory_capable"] |= bool(process.get("inventory_capable"))
            for field in (
                "entity_name",
                "department",
                "municipality",
                "object",
                "amount",
                "modality",
                "published_at",
                "deadline_at",
                "provider_status",
                "codigo_proceso",
                "unspsc",
                "source_url",
            ):
                if process.get(field) not in (None, "", []):
                    record[field] = process[field]

    # 1b. Traceability: first discovery is kept on rediscovery; "new" means new to Eureka,
    # never "published today".
    latest = max(discoveries, key=lambda d: (d[0], d[1])) if discoveries else None
    new_identities, new_candidates = [], []
    for key, record in records.items():
        seen = sorted(record.pop("_seen"), key=lambda s: (s[0], s[1]))
        feed = [s for s in seen if s[2] == "discovery"]
        first = seen[0]
        record["first_seen_at"] = iso_minutes(first[0])
        record["first_seen_run"] = first[1]
        record["first_seen_basis"] = (
            "corrida_de_descubrimiento" if first[2] == "discovery" else ("fecha_de_archivo")
        )
        record["last_seen_at"] = iso_minutes(feed[-1][0]) if feed else None
        # The concrete run that holds the process (a continuation keeps its own file).
        record["last_seen_run"] = feed[-1][3] if feed else None
        first_in_latest = latest is not None and first[1] == latest[1]
        record["budget"] = assess_budget(budget_policy, record.get("amount"))
        record["new_in_latest_run"] = bool(
            first_in_latest and latest[2].get(key) and record["budget"]["status"] != OVER_LIMIT
        )
        if first_in_latest:
            new_identities.append(key)
        if record["new_in_latest_run"]:
            new_candidates.append(key)

    # 2. Inventories and per-document state.
    receipts = {}
    for run in runs:
        for key_ext, receipt in (read_json(run / "download_receipts.json", {}) or {}).items():
            receipts.setdefault(key_ext, receipt)
    attempts = {}
    for path in sorted(root.glob("en01-*/targeted_attempts*/*.json")) + sorted(
        root.glob("en01-*/secop1_attempts/*.json")
    ):
        record = read_json(path, {}) or {}
        if record.get("document_id"):
            attempts.setdefault(str(record["document_id"]), []).append(
                {
                    "run": path.parents[1].name,
                    "outcome": record.get("outcome"),
                    "reason": record.get("reason") or record.get("error_code"),
                    "declared_bytes": record.get("declared_bytes"),
                }
            )
    inventory_failures = {}
    for run in runs:
        attempts_file = read_json(run / "inventory_attempts.json", {}) or {}
        for reference, item in (attempts_file.get("items") or {}).items():
            key = ref_to_key.get(reference)
            if key and item.get("outcome") in {"failed", "incomplete"}:
                inventory_failures[key] = item.get("error_code") or item["outcome"]
            elif key and item.get("outcome") == "inventoried":
                inventory_failures.pop(key, None)
    for run in runs:
        flagged = {
            e.get("process_reference")
            for e in (read_json(run / "errors.json", []) or [])
            if isinstance(e, dict) and e.get("stage") == "inventory"
        }
        for case in _results(read_json(run / "documents.json", [])):
            key = ref_to_key.get(case.get("process_reference"))
            if key is None or key not in records:
                continue
            record = records[key]
            documents = case.get("documents") or []
            if not documents:
                continue
            complete = (
                case.get("inventory_complete", True) is not False
                and case.get("process_reference") not in flagged
            )
            if complete or record.get("inventory") != "complete":
                record["inventory"] = "complete" if complete else "incomplete"
            held = record.setdefault("documents", {})
            for doc in documents:
                document_id = str(doc.get("document_id"))
                entry = held.setdefault(
                    document_id,
                    {
                        "document_id": document_id,
                        "name": doc.get("name"),
                        "role": doc.get("role"),
                        "role_hint": doc.get("role_hint"),
                        "extension": doc.get("extension"),
                        "displayed_size": doc.get("displayed_size"),
                        "displayed_size_bytes": doc.get("displayed_size_bytes"),
                        "events": [],
                    },
                )
                if doc.get("status") and doc.get("status") not in {"not_selected"}:
                    entry["events"].append(
                        {
                            "run": run.name,
                            "status": doc.get("status"),
                            "error": doc.get("error_code"),
                        }
                    )
                diagnostics = doc.get("download_diagnostics") or {}
                declared = (diagnostics.get("edge") or {}).get("declared_bytes")
                if declared:
                    entry["declared_bytes"] = declared

    # 3. Analyses (latest file wins; every file kept as history).
    analysis_files = []
    for run in runs:
        for path in [run / "experience_requirements.json", *run.glob("validation_results*.json")]:
            if path.is_file():
                analysis_files.append(path)
    analysis_files.sort(key=lambda p: (p.stat().st_mtime, str(p)))
    for path in analysis_files:
        # Page coverage of the analysed documents, when the result itself does not carry it.
        analysed_documents = {
            case.get("process_reference"): case.get("documents") or []
            for case in _results(read_json(path.parent / "documents.json", []))
            if isinstance(case, dict)
        }
        for result in _results(read_json(path)):
            if not isinstance(result, dict):
                continue
            key = ref_to_key.get(result.get("process_reference"))
            if key is None and result.get("constancia"):
                key = f"secop1:{result['constancia']}"
            if key is None and result.get("source_identity"):
                key = result["source_identity"]
            if key not in records:
                continue
            finding = result.get("finding") or {}
            records[key]["analysis"] = {
                "file": f"{path.parent.name}/{path.name}",
                "status": result.get("status"),
                "reason": result.get("reason"),
                "review_category": result.get("review_category"),
                "method": result.get("classification_method"),
                "finding": finding.get("category") or derived_category(result),
                "finding_derived": not finding,
                "finding_basis": finding.get("basis"),
                "complete_primary": (result.get("document_coverage") or {}).get("complete_primary"),
                "reading_policy": result.get("reading_policy"),
                "primary_coverage": primary_coverage(
                    result.get("documents")
                    or analysed_documents.get(result.get("process_reference"), [])
                ),
                "conditional": [
                    {
                        "page": e.get("page"),
                        "document": e.get("document"),
                        "excerpt": " ".join(str(e.get("excerpt", "")).split())[:300],
                    }
                    for e in (result.get("evidence") or [])
                    if e.get("assertion_type") == "NORMATIVA_CONDICIONAL"
                    and e.get("role") in {"primary", "amendment"}
                ][:2],
                "warnings": finding.get("warnings", []),
                "indications": [
                    {
                        "page": i.get("page"),
                        "document": i.get("document"),
                        "excerpt": str(i.get("excerpt", ""))[:300],
                    }
                    for i in (finding.get("requirement_indications") or [])[:3]
                ],
                "waivers": [
                    {
                        "page": e.get("page"),
                        "document": e.get("document"),
                        "excerpt": " ".join(str(e.get("excerpt", "")).split())[:300],
                    }
                    for e in (result.get("evidence") or [])
                    if e.get("assertion_type") == "NEG_CONCLUSIVA"
                ][:3],
            }
            records[key].setdefault("analysis_history", []).append(
                {"file": f"{path.parent.name}/{path.name}", "status": result.get("status")}
            )

    # 3b. Latest refresh with the current rules (versioned file; previous result kept).
    refresh_file = latest_refresh(root) if apply_refresh else None
    if refresh_file is not None:
        refreshed = read_json(refresh_file, {}) or {}
        for row in refreshed.get("rows", []):
            record = records.get(row.get("key"))
            if record is None or "analysis" not in record:
                continue
            note = {
                "file": f"{PANEL_DIR}/{REFRESH_DIR}/{refresh_file.name}",
                "decision": row["decision"],
            }
            current = root / str(record["analysis"].get("file") or "")
            if (
                row["decision"] == "aplicado"
                and current.is_file()
                and current.stat().st_mtime > refresh_file.stat().st_mtime
            ):
                # A later documentary analysis supersedes the refresh; the refresh stays as history.
                record["analysis"]["refresh"] = {
                    **note,
                    "decision": "superado_por_analisis_posterior",
                }
            elif row["decision"] == "aplicado":
                record["analysis_previous"] = record["analysis"]
                record["analysis"] = {
                    **{k: v for k, v in row["new"].items() if k != "documents"},
                    "primary_coverage": primary_coverage(row["new"].get("documents") or []),
                    "file": note["file"],
                    "finding_derived": False,
                    "refresh": note,
                }
            else:
                record["analysis"]["refresh"] = note

    # 3c. Focused OCR of selected pages (separate files; never changes the classification).
    focused = {}
    for path in sorted(root.glob("en01-*/focused_ocr_*.json")):
        data = read_json(path, {}) or {}
        for page, info in (data.get("pages") or {}).items():
            for found in info.get("experience_assertions", []):
                focused.setdefault(str(data.get("document_id")), []).append(
                    {"file": f"{path.parent.name}/{path.name}", "page": int(page), **found}
                )

    # 4. Derived fields.
    deferrals = lot_deferrals(root)
    for key, record in records.items():
        commercial = assess_commercial(
            profile, record.get("object", ""), "", record.get("unspsc") or []
        )
        record["commercial"] = {
            "category": commercial["primary_category"],
            "priority": commercial["commercial_priority"],
            "confidence": commercial["commercial_confidence"],
            "exclusion": commercial["commercial_exclusion"],
            "profile": profile.version,
        }
        deadline = parse_deadline(record.get("deadline_at"))
        record["validity"] = (
            "closed"
            if offers_closed_by_status(record)
            else "unknown"
            if deadline is None
            else "open"
            if deadline > now
            else "closed"
        )
        record["procedure"] = procedure_nature(record)
        record["url"] = public_url(key, record)
        record["documents_status"] = documents_status(record, receipts, attempts)
        own = [r for r in reviews if review_keys(key) & set(map(str, r.get("identifiers", [])))]
        record["human_reviews"] = own
        record["human"] = latest_human(own)
        record["group"] = visible_group(record)
        # Why it is not an operational opportunity (kept visible; nothing is deleted).
        reasons = []
        if record["procedure"]["nature"] == "preparatory":
            reasons.append("procedimiento_preparatorio")
        if record["commercial"]["exclusion"] and "analysis" not in record:
            reasons.append("filtro_comercial")
        if record["budget"]["status"] == OVER_LIMIT:
            reasons.append("cuantia_igual_o_superior_al_limite")
        record["exclusion_reasons"] = reasons
        # A human review keeps the process where the operator left it, except for the budget
        # limit: a process at or above it is never an operational opportunity. Labels and
        # human conclusions are untouched either way.
        record["view"] = (
            "history"
            if record["validity"] == "closed"
            else "excluded"
            if (not own and reasons) or record["budget"]["status"] == OVER_LIMIT
            else "validity_review"
            if record["validity"] == "unknown"
            else "open"
        )
        # Closing soon: always shown as urgent for a human decision, never hidden.
        record["urgent"] = bool(
            record["validity"] == "open" and deadline is not None and deadline - now < URGENT
        )
        record["mpne_control"] = any(r.get("mpne_observation") for r in own)
        record["documents"] = sorted(
            (record.get("documents") or {}).values(), key=lambda d: d["document_id"]
        )
        record["focused_ocr"] = [
            item for d in record["documents"] for item in focused.get(d["document_id"], [])
        ]
        record["attention"] = attention(record)
        record["deferred_by_lot"] = deferrals.get(key)
        record["pending_reason"] = pending_reason(record, inventory_failures.get(key))
        record.pop("source_url", None)
    return {
        "generated_for": now.isoformat(timespec="minutes"),
        "network_requests": 0,
        "runs": len(runs),
        "commercial_profile": profile.version,
        "warnings": warnings,
        "budget_policy": {"version": budget_policy.version, "limit_cop": budget_policy.limit_cop},
        "latest_discovery": {
            "run": latest[1],
            "started_at": iso_minutes(latest[0]),
            "new_identities": len(new_identities),
            "new_candidates": sorted(new_candidates),
        }
        if latest
        else None,
        "records": sorted(records.values(), key=order_key),
    }


def _file_moment(run):
    """Approximate moment of a derived run (no own clock): its processes file time."""
    return datetime.fromtimestamp((run / "processes.json").stat().st_mtime, BOGOTA)


def record_review_entries(root, panel, *, clock=None):
    """Insert-only ledger of the first moment each process required human attention.

    History cannot be rebuilt: processes already in attention when the ledger starts are
    stored as not available. From then on each new entry keeps the wall clock of the first
    panel that showed it; later panels never overwrite it."""
    path = root / PANEL_DIR / REVIEW_ENTRIES_FILE
    now = iso_minutes(clock or datetime.now(BOGOTA))
    ledger = read_json(path, None)
    first_time = ledger is None
    ledger = ledger or {
        "schema": "eureka-nacional-review-entries/v1",
        "purpose": "Primera vez que cada proceso pasó a requerir atención humana (solo inserción).",
        "started_at": now,
        "entries": {},
    }
    entries = ledger["entries"]
    changed = first_time
    for record in panel["records"]:
        if record.get("attention") and record["key"] not in entries:
            entries[record["key"]] = (
                {"entered_at": None, "basis": "anterior_al_registro"}
                if first_time
                else {"entered_at": now, "basis": "observado"}
            )
            changed = True
        entry = entries.get(record["key"]) or {}
        record["review_entered_at"] = entry.get("entered_at")
        record["review_entry_basis"] = entry.get("basis")
    panel["review_entries_since"] = ledger["started_at"]
    if changed:
        temp = path.with_name(f".{path.name}.tmp")
        temp.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)
    return ledger


def latest_refresh(root):
    files = sorted((root / PANEL_DIR / REFRESH_DIR).glob("*.json"))
    return files[-1] if files else None


def primary_coverage(documents):
    """«seen/total» pages of the governing documents read by the analysis, when recorded."""
    parts = []
    for doc in documents:
        if doc.get("role") not in {"primary", "amendment"} or not doc.get("total_pages"):
            continue
        total = doc["total_pages"]
        pending = len(doc.get("pending_pages") or [])
        part = {"document": doc.get("name"), "seen": total - pending, "total": total}
        if pending:
            # Which pages are missing and why the reading stopped (never read as absence).
            part["pending_pages"] = sorted(doc.get("pending_pages") or [])[:40]
            part["stop_reason"] = doc.get("ocr_stop_reason")
        parts.append(part)
    return parts


ATTENTION_GROUPS = {
    "confirmed": "Señal favorable",
    "priority_review": "Señal favorable",
    "uncertain": "Incertidumbre",
}


def attention(record):
    """Why a process deserves the operator's review now, or None (never hides anything)."""
    analysis = record.get("analysis")
    if (
        record["view"] not in {"open", "validity_review"}
        or record["human"]["reviewed"]
        or record["group"] not in ATTENTION_GROUPS
        or not analysis
    ):
        return None
    coverage = analysis.get("primary_coverage") or []
    partial = [c for c in coverage if c["seen"] < c["total"]]
    missing = [
        d["name"]
        for d in record["documents"]
        if not d.get("held")
        and d.get("role") != "excluded"
        and not NON_GOVERNING_TITLE.search(document_title(d.get("name") or ""))
    ]
    clauses = [
        {"page": w.get("page"), "text": w.get("excerpt"), "kind": "favorable"}
        for w in analysis.get("waivers", [])
    ] + [
        {"page": f["page"], "text": f["clause"], "kind": "ocr_focalizado"}
        for f in record.get("focused_ocr", [])
    ]
    if not clauses:
        clauses = [
            {"page": c.get("page"), "text": c.get("excerpt"), "kind": "condicional"}
            for c in analysis.get("conditional", [])
        ]
    if record["group"] in {"confirmed", "priority_review"}:
        reason = (
            "Declaración favorable en el documento rector; confirmar con los documentos faltantes."
        )
    elif record.get("focused_ocr"):
        reason = (
            "El OCR focalizado encontró una mención de experiencia como requisito habilitante; "
            "el detalle puede estar en un anexo pendiente."
        )
    elif partial:
        reason = (
            "Lectura parcial del rector: "
            + ", ".join(f"{c['seen']} de {c['total']} páginas" for c in partial)
            + "; sin cláusula decisiva en lo leído."
        )
    else:
        reason = (
            "Sin cláusula decisiva en el rector leído; revisar anexos y requisitos habilitantes."
        )
    return {
        "signal": ATTENTION_GROUPS[record["group"]],
        "clauses": clauses,
        "coverage": coverage,
        "missing_documents": missing,
        "reason": reason,
    }


STORED_OUTCOMES = {"stored", "already_present", "reused_receipt"}


def lot_deferrals(root):
    """Processes left out of a document lot only because of its size limit.

    Derived from the persistent records that already exist (no parallel queue):

    * an executed inventory lot of a discovery run: the run's selected, eligible SECOP II
      processes that the lot did not include;
    * the lot proposal (``panel/next_lot.json``): its ``deferred`` lists;
    * document flows started from the interface: processes the plan left out with
      ``limite_operativo_del_lote``.

    Deferred is neither failed nor discarded: it only says why the work has not started.
    """
    deferred = {}
    planned = {}
    for path in sorted(root.glob("en01-inv_*/inventory_plan.json")):
        plan = read_json(path, {}) or {}
        if plan.get("source_run"):
            planned.setdefault(plan["source_run"], set()).update(
                item.get("source_identity") for item in plan.get("items", [])
            )
    for source, identities in sorted(planned.items()):
        data = read_json(root / source / "processes.json", {}) or {}
        for process in data.get("processes", []) if isinstance(data, dict) else []:
            if (
                process.get("sampled")
                and process.get("source") == "secop2"
                and not process.get("excluded_reason")
                and identity_key(process) not in identities
            ):
                deferred.setdefault(identity_key(process), f"lote_de_inventario:{source}")
    proposal = read_json(root / PANEL_DIR / NEXT_LOT_FILE, {}) or {}
    for lot in proposal.get("lots", []):
        for key in lot.get("deferred") or []:
            deferred.setdefault(key, "propuesta_de_lote")
    for path in sorted((root / PANEL_DIR / FLOWS_DIR).glob("[0-9]*.json")):
        flow = read_json(path, {}) or {}
        plan = flow.get("plan") or {}
        for entry in [*plan.get("deferred", []), *plan.get("excluded", [])]:
            if entry.get("reason") == "limite_operativo_del_lote":
                deferred.setdefault(entry["key"], f"lote_documental:{flow.get('flow_id')}")
    return deferred


def pending_reason(record, inventory_failure=None):
    """Why a process still lacks a conclusive documentary reading, or None.

    Separates "never attempted" from "attempted and failed" so silence is never shown as an
    access problem (or the reverse)."""
    analysis = record.get("analysis")
    state = record["documents_status"]
    if analysis:
        partial = any(c["seen"] < c["total"] for c in analysis.get("primary_coverage") or [])
        if partial and record["group"] in {"uncertain", "priority_review"}:
            return "lectura_parcial"
        return None
    if state == "sin_inventario":
        if inventory_failure:
            return "inventario_fallido"
        if record.get("source") == "secop1":
            # Not inventoried yet: the run analysis can inventory it (Licitaciones session);
            # only after that does it need the operator's assisted acquisition.
            return "secop1_inventario_pendiente"
        return "diferido_por_limite_del_lote" if record.get("deferred_by_lot") else "no_iniciado"
    if state == "inventario_incompleto":
        return "inventario_incompleto"
    if state == "bloqueado_por_tamano":
        return "bloqueado_por_tamano"
    if state == "sin_rector_identificado":
        return "sin_rector_identificado"
    rectors = [
        d
        for d in record.get("documents") or []
        if d.get("role") == "primary" or d.get("role_hint") == "primary"
    ]
    if any(d.get("held") for d in rectors):
        return "analisis_pendiente"
    failed = any(
        a.get("outcome") not in STORED_OUTCOMES for d in rectors for a in d.get("attempts", [])
    ) or any(e.get("error") for d in rectors for e in d.get("events", []))
    if failed:
        return "documento_inaccesible"
    return (
        "requiere_adquisicion_asistida"
        if record.get("source") == "secop1"
        else ("rector_no_descargado")
    )


def governing(documents):
    docs = list(documents.values())
    return [d for d in docs if d.get("role") == "primary" or d.get("role_hint") == "primary"]


def documents_status(record, receipts, attempts):
    """Inventory / governing-document state shown in the panel."""
    documents = record.get("documents") or {}
    if not documents:
        return "sin_inventario"
    rectors = governing(documents)
    analysis = record.get("analysis")
    held = [
        d
        for d in rectors
        if f"{d['document_id']}:{d.get('extension') or 'pdf'}" in receipts
        or any(a["outcome"] == "stored" for a in attempts.get(d["document_id"], []))
    ]
    blocked = [
        d
        for d in rectors
        if d not in held
        and (
            (d.get("displayed_size_bytes") or 0) > DOCUMENT_LIMIT
            or (d.get("declared_bytes") or 0) > DOCUMENT_LIMIT
            or any(
                (a.get("reason") or "").endswith("size_limit")
                for a in attempts.get(d["document_id"], [])
            )
            or any((e.get("error") or "").endswith("size_limit") for e in d.get("events", []))
        )
    ]
    if record.get("inventory") == "incomplete":
        state = "inventario_incompleto"
    elif held and analysis:
        state = "analizado"
    elif blocked and not held:
        state = "bloqueado_por_tamano"
    elif analysis:
        state = "analizado_parcial"
    elif not rectors:
        state = "sin_rector_identificado"
    else:
        state = "rector_pendiente"
    for d in rectors:
        d["held"] = d in held
        d["size_blocked"] = d in blocked
        d["attempts"] = attempts.get(d["document_id"], [])
    for d in documents.values():
        d.setdefault(
            "held",
            f"{d['document_id']}:{d.get('extension') or 'pdf'}" in receipts
            or any(a["outcome"] == "stored" for a in attempts.get(d["document_id"], [])),
        )
    return state


def latest_human(reviews):
    """Latest active conclusion per aspect; superseded entries stay in the history."""
    superseded = {s for r in reviews for s in r.get("supersedes", [])}
    active = [r for r in reviews if r.get("review_id") not in superseded]
    active.sort(key=lambda r: (r.get("recorded_on") or "", r.get("recorded_at") or ""))
    experience = next(
        (r.get("observation") for r in reversed(active) if r.get("observation")), None
    )
    commercial = next(
        (
            r.get("commercial_assessment")
            for r in reversed(active)
            if r.get("commercial_assessment")
        ),
        None,
    )
    return {
        "experience": experience,
        "commercial": commercial,
        "reviewed": bool(reviews),
        "count": len(reviews),
    }


def visible_group(record):
    human = record["human"]["experience"]
    if human == "no_experience_requirement_found":
        return "human_favorable"
    if human == "experience_requirement_found":
        return "human_requirement"
    if human == "undetermined":
        # The operator could not decide either: uncertainty kept, now with a human review.
        return "human_undetermined"
    analysis = record.get("analysis")
    return analysis["finding"] if analysis else "not_analyzed"


def order_key(record):
    deadline = record.get("deadline_at") or "9999"
    validity = {"open": 0, "unknown": 1, "closed": 2}[record["validity"]]
    priority = {"A": 0, "B": 1}.get(record["commercial"]["priority"], 2)
    return (validity, GROUPS[record["group"]][0], deadline, priority, record["key"])


# ---------------------------------------------------------------- output


def write_panel(root, panel, *, clock=None):
    target = root / PANEL_DIR
    target.mkdir(exist_ok=True)
    record_review_entries(root, panel, clock=clock)
    data = json.dumps(panel, ensure_ascii=False, indent=1)
    for name, content in (("panel.json", data), ("panel.html", render_html(panel))):
        temp = target / f".{name}.tmp"
        temp.write_text(content, encoding="utf-8")
        os.replace(temp, target / name)
    return target


def render_html(panel):
    payload = json.dumps(
        {
            "records": panel["records"],
            "groups": {k: v[1] for k, v in GROUPS.items()},
            "human_experience": EXPERIENCE_CONCLUSIONS,
            "human_commercial": COMMERCIAL_ASSESSMENTS,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")
    return (
        HTML_TEMPLATE_FILE.read_text(encoding="utf-8")
        .replace("__GENERATED__", html.escape(panel["generated_for"]))
        .replace("__RUNS__", str(panel["runs"]))
        .replace("__PROFILE__", html.escape(panel["commercial_profile"]))
        .replace("__DATA__", payload)
    )


HTML_TEMPLATE_FILE = Path(__file__).with_name("eureka_nacional_panel.html")


def main(argv=None):
    import eureka_nacional_en01 as runner

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--now", help="Reloj de referencia ISO (por defecto, ahora en Bogotá).")
    args = parser.parse_args(argv)
    now = parse_deadline(args.now) if args.now else None
    panel = consolidate(runner.OUTPUT_ROOT, now=now)
    target = write_panel(runner.OUTPUT_ROOT, panel)
    views = {}
    for record in panel["records"]:
        views[record["view"]] = views.get(record["view"], 0) + 1
    print(
        json.dumps(
            {"panel": str(target / "panel.html"), "records": len(panel["records"]), "views": views}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
