"""Document analysis of the latest run's new eligible processes, from the local interface.

Discovery -> commercial filter -> inventory -> governing-document acquisition -> analysis ->
finding -> human review. This module only chains the EXISTING validated commands with fixed
arguments; the browser sends nothing but a single-use confirmation bound to the plan it was
shown. One flow at a time, sharing the national lock with the search (never both at once).

Scope and limits (unchanged from the existing stages):

* SECOP II only. SECOP I acquisition needs the operator's manual login in a disposable
  context, so SECOP I processes are listed as pending with that reason.
* At most ``MAX_PROCESSES`` processes per flow, operational budget (< configured limit),
  open first and closest deadline first; human-reviewed or already analysed processes and
  closings within 6 h are left out with their reason.
* Inventory: ``eureka_nacional_inventory_batch`` (passive preflight, 1 + 2 credits per process
  expected, hard limit 30 credits / 360 s). Acquisition: ``eureka_nacional_targeted_documents``
  (direct GET, Edge only after HTTP 403, 10 MiB / 12 s per document, no retry, one attempt per
  document ever). Analysis: local OCR with the shared reader (12 pages per governing document
  plus one progressive extension, 60 pages / 360 s per run).

Credits are internal processing-control units. Nothing is retried automatically; a failed
step stops the flow and keeps its result. Documents already held or attempted are never
downloaded again, so a later flow resumes only what is still pending.
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import eureka_nacional_en01 as runner
import eureka_nacional_inventory_batch as inventory_batch
import eureka_nacional_next_lot as next_lot
import eureka_nacional_panel as panel_module
import eureka_nacional_targeted_documents as targeted
import eureka_nacional_ui_run as ui_run
from eureka_nacional_budget import OVER_LIMIT
from licitaciones_freshness import BOGOTA

FLOWS_DIR = panel_module.FLOWS_DIR
MAX_PROCESSES = 8
MIN_LEAD = timedelta(hours=6)
CONFIRMATION_SECONDS = 600
SCRIPTS = Path(__file__).resolve().parent
TESSERACT = os.environ.get("EUREKA_TESSERACT", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
STEP_TIMEOUTS = {
    "cola_secop1": 180,
    "inventario_secop1": 420,
    "reevaluacion": 180,
    "inventario_plan": 120,
    "inventario_preflight": 180,
    "inventario": 480,
    "rectores_plan": 120,
    "descarga": 420,
    "analisis": 600,
}
LABELS = {
    "cola_secop1": "Preparar la cola SECOP I de la corrida (sin conexión)",
    "inventario_secop1": "Inventariar SECOP I en Licitaciones.info (máximo 5)",
    "reevaluacion": "Preparar la ventana de la corrida (sin conexión)",
    "inventario_plan": "Planear el inventario de documentos",
    "inventario_preflight": "Comprobar la sesión antes del inventario (pasiva)",
    "inventario": "Inventariar documentos en Licitaciones.info",
    "panel": "Actualizar el panel (sin conexión)",
    "rectores_plan": "Planear la descarga de documentos rectores",
    "descarga": "Descargar documentos rectores desde SECOP II",
    "analisis": "Analizar los documentos rectores (OCR local)",
}


def now_iso():
    return datetime.now(BOGOTA).isoformat(timespec="seconds")


def python(script, *args):
    return [sys.executable, str(SCRIPTS / script), *map(str, args)]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


# Pending reasons that need a person (never retried automatically) and those the flow can
# advance with the existing commands.
MANUAL_REASONS = {
    "secop1_inventario_pendiente",
    "requiere_adquisicion_asistida",
    "bloqueado_por_tamano",
    "inventario_incompleto",
    "inventario_fallido",
    "documento_inaccesible",
    "sin_rector_identificado",
    "analisis_pendiente",
    "lectura_parcial",
}
AUTOMATIC_REASONS = {"no_iniciado", "diferido_por_limite_del_lote", "rector_no_descargado"}
URGENT = timedelta(hours=48)
# Reasons that cover hundreds of stored records: counted, not listed in the preview.
BULK_REASONS = {"cuantia_igual_o_superior_al_limite", "fuera_del_alcance_comercial"}
OPERATIONAL_VIEWS = {"open", "validity_review"}


def exclusion(record, now):
    """Why a pending process does not enter the document work, or None."""
    human = record.get("human") or {}
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    if (record.get("budget") or {}).get("status") == OVER_LIMIT:
        return "cuantia_igual_o_superior_al_limite"
    if record.get("view") not in OPERATIONAL_VIEWS or record.get("exclusion_reasons"):
        return "fuera_del_alcance_comercial"
    if human.get("reviewed"):
        return "revision_humana_registrada"
    if record.get("analysis") and record.get("pending_reason") != "lectura_parcial":
        return "evidencia_documental_ya_disponible"
    if deadline is not None and deadline - now < MIN_LEAD:
        return "cierre_inminente"
    if record.get("source") not in {"secop1", "secop2"}:
        return "fuente_no_secop"
    if hidden_old_pending(record):
        return "pendiente_antiguo_oculto"
    return None


def hidden_old_pending(record):
    """The reversible cleanup of old document pendings stays in force here too."""
    from eureka_nacional_api import hide_old_document_pending

    return hide_old_document_pending(record, record.get("view"), True)


def stage(record):
    """Next automatic step, or (None, reason a person must act)."""
    reason = record.get("pending_reason")
    if reason in MANUAL_REASONS or record.get("source") == "secop1":
        return None, reason if reason in MANUAL_REASONS else "requiere_adquisicion_asistida"
    if record.get("inventory") != "complete":
        return "inventario", None
    doc, why = next_lot.governing_candidate(record)
    if doc is not None:
        return "rector", None
    return None, {
        "rector_ya_descargado": "analisis_pendiente",
        "intento_ya_consumido": "documento_inaccesible",
    }.get(why, why)


def priority(record, now):
    """Deterministic order: urgent (closing within 48 h) first, then previously deferred
    processes so they never stay behind new ones, then the rest; inside each tier closest
    deadline, then earliest discovery."""
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    if record.get("validity") != "open" or deadline is None:
        tier = 3
    elif deadline - now < URGENT:
        tier = 0
    elif record.get("deferred_by_lot"):
        tier = 1
    else:
        tier = 2
    return (
        tier,
        record.get("deadline_at") or "9999",
        record.get("first_seen_at") or "",
        record["key"],
    )


def source_run(record):
    """Latest discovery run that observed the process (inventory plans start from it)."""
    return record.get("last_seen_run") or record.get("first_seen_run")


def summary(record, **extra):
    return {
        "key": record["key"],
        "source": record.get("source"),
        "entity_name": record.get("entity_name"),
        "object": (record.get("object") or "")[:160],
        "department": record.get("department"),
        "amount_cop": (record.get("budget") or {}).get("amount_cop"),
        "budget_status": (record.get("budget") or {}).get("status"),
        "deadline_at": record.get("deadline_at"),
        "validity": record.get("validity"),
        "first_seen_at": record.get("first_seen_at"),
        "pending_reason": record.get("pending_reason"),
        "previously_deferred": bool(record.get("deferred_by_lot")),
        **extra,
    }


MAX_BATCHES = 3  # SECOP II batches per confirmation of a run
SECOP1_LOT = 5  # SECOP I inventory: existing maximum per lot
MAX_SECOP1_LOTS = 3
SCOPES = {"pending", "run"}


def run_priority(record, now):
    """Run scope: open with time to bid, closing day first; within the same closing day,
    commercial priority A before B; then closing time."""
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    tier = 1 if record.get("validity") != "open" or deadline is None else 0
    day = deadline.astimezone(BOGOTA).date().isoformat() if deadline else "9999"
    commercial = {"A": 0, "B": 1}.get((record.get("commercial") or {}).get("priority"), 2)
    return (tier, day, commercial, record.get("deadline_at") or "9999", record["key"])


def secop1_inventory_ready(record):
    """SECOP I process whose documents have not been inventoried yet (no assisted step)."""
    return record.get("source") == "secop1" and record.get("documents_status") == "sin_inventario"


def build_plan(panel, now, scope="pending"):
    """Document work for every eligible pending process («pending», one batch) or for the
    latest national run («run»: up to three SECOP II batches and up to three SECOP I
    inventory lots under a single confirmation that lists every operation)."""
    if scope not in SCOPES:
        raise ValueError("Alcance de plan desconocido.")
    records = panel.get("records", [])
    if scope == "run":
        latest = panel.get("latest_discovery") or {}
        wanted = set(latest.get("new_candidates") or [])
        universe = [r for r in records if r["key"] in wanted]
        order = run_priority
        batches_allowed = MAX_BATCHES
    else:
        latest = {}
        universe = [r for r in records if r.get("pending_reason") and r.get("validity") != "closed"]
        order = priority
        batches_allowed = 1
    candidates, secop1, manual, excluded = [], [], [], []
    for record in sorted(universe, key=lambda r: order(r, now)):
        reason = exclusion(record, now)
        if reason is None and record.get("validity") == "closed":
            reason = "cerrado"
        if reason is not None:
            excluded.append(summary(record, reason=reason))
            continue
        if scope == "run" and secop1_inventory_ready(record):
            secop1.append(record)
            continue
        step, why = stage(record)
        if step is None:
            manual.append(summary(record, reason=why))
        else:
            candidates.append((record, step))
    capacity = MAX_PROCESSES * batches_allowed
    items = [
        summary(
            record,
            stage=step,
            source_run=source_run(record),
            batch=index // MAX_PROCESSES + 1,
            commercial_priority=(record.get("commercial") or {}).get("priority"),
        )
        for index, (record, step) in enumerate(candidates[:capacity])
    ]
    deferred = [
        summary(record, stage=step, reason="limite_operativo_del_lote")
        for record, step in candidates[capacity:]
    ]
    lots = {}
    for record in secop1:
        lots.setdefault(source_run(record), []).append(record)
    secop1_lots, secop1_deferred = [], []
    for run, group in lots.items():
        for start in range(0, len(group), SECOP1_LOT):
            chunk = group[start : start + SECOP1_LOT]
            if len(secop1_lots) < MAX_SECOP1_LOTS:
                secop1_lots.append(
                    {
                        "source_run": run,
                        "constancias": [r["key"].removeprefix("secop1:") for r in chunk],
                        "items": [summary(r, stage="inventario_secop1") for r in chunk],
                    }
                )
            else:
                secop1_deferred.extend(
                    summary(r, stage="inventario_secop1", reason="limite_operativo_del_lote")
                    for r in chunk
                )
    batches = max((i["batch"] for i in items), default=0)
    secop1_count = sum(len(lot["constancias"]) for lot in secop1_lots)
    plan = {
        "scope": scope,
        "run": latest.get("run"),
        "items": items,
        "batches": batches,
        "secop1_lots": secop1_lots,
        "deferred": deferred + secop1_deferred,
        "manual": manual,
        "excluded": excluded,
        "counts": {
            "pending_eligible": len(candidates) + len(manual) + len(secop1),
            "automatic": len(candidates),
            "next_batch": len(items),
            "deferred": len(deferred) + len(secop1_deferred),
            "manual": len(manual),
            "excluded": len(excluded),
            "batches": batches,
            "secop1_inventory": secop1_count,
        },
        "excluded_by_reason": dict(sorted(Counter(e["reason"] for e in excluded).items())),
        # Every operation this confirmation can authorize; nothing beyond it is executed.
        "authorized": {
            "secop2_processes": len(items),
            "secop2_batches": batches,
            "secop2_inventory_credits_max": inventory_batch.CREDIT_LIMIT
            * len({(i["batch"], i["source_run"]) for i in items if i["stage"] == "inventario"}),
            # Usual cost of an inventory: one bootstrap plus about two credits per process.
            "secop2_inventory_credits_expected": sum(
                1 + 2 * sum(1 for i in items if i["batch"] == batch and i["stage"] == "inventario")
                for batch in {i["batch"] for i in items if i["stage"] == "inventario"}
            ),
            "secop2_document_downloads_max": len(items),
            "secop1_inventory_processes": secop1_count,
            "secop1_inventory_lots": len(secop1_lots),
            "secop1_inventory_credits_max": secop1_count,
            "secop1_document_downloads": 0,
        },
        "limits": {
            "processes": MAX_PROCESSES,
            "batches": batches_allowed,
            "secop1_lot": SECOP1_LOT,
            "inventory_credits": inventory_batch.CREDIT_LIMIT,
            "inventory_seconds": inventory_batch.DURATION_SECONDS,
            "document_max_mib": targeted.DEFAULT_MAX_BYTES // (1024 * 1024),
            "document_seconds": 12,
            "ocr_pages_per_governing_document": 12,
            "ocr_extension_pages": 12,
            "ocr_run_pages": 60,
            "ocr_run_seconds": 360,
            "retries": 0,
        },
        "needs_session": bool(secop1_lots) or any(i["stage"] == "inventario" for i in items),
    }
    plan["plan_sha256"] = digest(
        {
            "scope": scope,
            "items": [(i["key"], i["stage"], i.get("source_run"), i["batch"]) for i in items],
            "secop1": [(lot["source_run"], lot["constancias"]) for lot in secop1_lots],
        }
    )
    return plan


def default_execute(argv, timeout):
    result = subprocess.run(  # noqa: S603 - fixed local scripts, no browser input
        argv,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        cwd=str(SCRIPTS.parent),
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    return result.returncode


class DocumentFlow:
    def __init__(
        self,
        root,
        *,
        execute=default_execute,
        check=None,
        refresh=None,
        consolidate=None,
        clock=time,
        now=None,
    ):
        self.root = Path(root)
        self.dir = self.root / panel_module.PANEL_DIR / FLOWS_DIR
        self.execute = execute
        self.check = check or ui_run.RunController(self.root)._check_readiness
        self.refresh = refresh or self._refresh_panel
        self.consolidate = consolidate or (lambda: panel_module.consolidate(self.root))
        self.clock = clock
        self.now = now or (lambda: datetime.now(BOGOTA))
        self.lock = threading.Lock()
        self.confirmations = {}
        self.active = None

    # ------------------------------------------------------------ plan and confirmation

    def plan(self, scope="pending"):
        panel = panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {})
        return build_plan(panel or {"records": []}, self.now(), scope)

    def _busy(self):
        return self.active is not None or self._lock_path().exists()

    def readiness(self, scope="pending"):
        plan = self.plan(scope if scope in SCOPES else "pending")
        public = {
            **plan,
            "excluded": [e for e in plan["excluded"] if e["reason"] not in BULK_REASONS],
        }
        payload = {"plan": public, "busy": self._busy(), "ready": False, "checks": []}
        if payload["busy"] or not (plan["items"] or plan["secop1_lots"]):
            return payload
        if plan["needs_session"]:
            result = self.check()
            payload["checks"] = result.get("checks", [])
            payload["ready"] = bool(result.get("ready"))
        else:
            payload["ready"] = True
        if payload["ready"]:
            token = secrets.token_urlsafe(18)
            with self.lock:
                self.confirmations = {
                    token: (self.clock.time(), plan["plan_sha256"], plan["scope"])
                }
            payload["confirmation_id"] = token
        return payload

    def start(self, confirmation_id):
        with self.lock:
            issued = self.confirmations.pop(str(confirmation_id or ""), None)
            if issued is None or self.clock.time() - issued[0] > CONFIRMATION_SECONDS:
                return {"started": False, "reason": "confirmacion_invalida_o_vencida"}
            plan = self.plan(issued[2])
            if plan["plan_sha256"] != issued[1]:
                return {"started": False, "reason": "el_plan_cambio_vuelva_a_revisarlo"}
            if self._busy():
                return {"started": False, "reason": "corrida_activa"}
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                with self._lock_path().open("x", encoding="utf-8") as handle:
                    handle.write(now_iso())
            except FileExistsError:
                return {"started": False, "reason": "corrida_activa"}
            flow_id = datetime.now(BOGOTA).strftime("%Y%m%dT%H%M%S")
            record = {
                "flow_id": flow_id,
                "status": "ejecutando",
                "started_at": now_iso(),
                "plan": plan,
                "steps": [],
            }
            self.active = record
            self._save(record)
        threading.Thread(target=self._run, args=(record,), daemon=True).start()
        return {"started": True, "flow_id": flow_id}

    # ------------------------------------------------------------ execution

    def _step(self, record, name, argv=None, action=None, accept=(0,)):
        step = {
            "name": name,
            "label": LABELS[name],
            "status": "ejecutando",
            "started_at": now_iso(),
        }
        record["steps"].append(step)
        self._save(record)
        try:
            if argv is not None:
                code = self.execute(argv, STEP_TIMEOUTS.get(name, 300))
                step["exit_code"] = code
                ok = code in accept
            else:
                step["detail"] = action()
                ok = True
        except subprocess.TimeoutExpired:
            step["error"], ok = "tiempo_maximo", False
        except Exception as error:
            step["error"], ok = type(error).__name__, False
        step.update(status="ok" if ok else "fallido", finished_at=now_iso())
        self._save(record)
        if not ok:
            raise StepFailedError(name)
        return step.get("exit_code")

    def _run(self, record):
        plan = record["plan"]
        suffix = "ui" + record["flow_id"][2:8] + record["flow_id"][9:13]
        record["batch_results"] = []
        try:
            if plan.get("secop1_lots"):
                self._secop1_inventory(record, plan, suffix)
            for batch in range(1, (plan.get("batches") or 1) + 1):
                items = [i for i in plan["items"] if i.get("batch", 1) == batch]
                if not items:
                    continue
                record["current_batch"] = batch
                self._save(record)
                self._batch(record, items, f"{suffix}b{batch}")
                self._step(record, "panel", action=self._refresh_detail)
                record["batch_results"].append({"batch": batch, "outcomes": self._outcomes(items)})
                self._save(record)
            record["status"] = "finalizada"
        except PausedError as paused:
            record.update(status="pausada", pause_reason=paused.reason)
        except StepFailedError as failed:
            record.update(status="detenida", failed_step=failed.name)
        except Exception as error:
            record.update(status="detenida", error=type(error).__name__)
        finally:
            try:
                self.refresh()
                record["outcomes"] = self._outcomes(
                    plan["items"] + [i for lot in plan.get("secop1_lots", []) for i in lot["items"]]
                )
                record["panel_refreshed"] = True
            except Exception as error:
                record["refresh_error"] = type(error).__name__
            record["finished_at"] = now_iso()
            self._save(record)
            with self.lock:
                self.active = None
                self._lock_path().unlink(missing_ok=True)

    def _secop1_inventory(self, record, plan, suffix):
        """SECOP I inventory through the existing recovery, from the run's candidate queue
        (processes the original run did not select). Inventory only: no acquisition."""
        prepared = set()
        for lot in plan["secop1_lots"]:
            source = lot["source_run"]
            if source not in prepared:
                self._step(
                    record,
                    "cola_secop1",
                    python(
                        "eureka_nacional_candidate_queue.py",
                        source,
                        "--recent-days",
                        self._recent_days(source),
                    ),
                )
                prepared.add(source)
            expected, _ = runner.secop1_recovery_digest(
                self.root / source, lot["constancias"], from_queue=True, root=self.root
            )
            flags = [a for c in lot["constancias"] for a in ("--secop1-constancia", c)]
            code = self._step(
                record,
                "inventario_secop1",
                python(
                    "eureka_nacional_en01.py",
                    "--secop1-inventory-from",
                    source,
                    "--secop1-from-queue",
                    *flags,
                    "--secop1-expect-sha256",
                    expected,
                ),
                accept=(0, 2),
            )
            if code == 2:  # stopped by session or budget: safe pause, never retried
                raise PausedError("inventario_secop1_detenido_por_sesion_o_presupuesto")
        self._step(record, "panel", action=self._refresh_detail)

    def _batch(self, record, items, suffix):
        groups = {}
        for item in items:
            if item["stage"] == "inventario":
                groups.setdefault(item["source_run"], []).append(item["key"])
        for index, (source, keys) in enumerate(sorted(groups.items())):
            days = self._recent_days(source)
            if not (self.root / source / f"window_reevaluation_{days}d.json").is_file():
                self._step(
                    record,
                    "reevaluacion",
                    python("eureka_nacional_window_reevaluation.py", source, "--recent-days", days),
                )
            group_suffix = f"{suffix}i{index}"
            identities = [a for key in keys for a in ("--identity", key)]
            self._step(
                record,
                "inventario_plan",
                python(
                    "eureka_nacional_inventory_batch.py",
                    "plan",
                    source,
                    "--recent-days",
                    days,
                    *identities,
                    "--suffix",
                    group_suffix,
                ),
            )
            target = f"{inventory_batch.PREFIX}{source[5:]}_{group_suffix}"
            expected = panel_module.read_json(self.root / target / inventory_batch.PLAN_FILE, {})[
                "batch_sha256"
            ]
            # Revalidation before every inventory: the passive preflight (no feed request).
            self._step(
                record,
                "inventario_preflight",
                python("eureka_nacional_inventory_batch.py", "preflight", target),
                accept=(0, 1),
            )
            ok, why = inventory_batch.preflight_ok(self.root / target)
            if not ok:
                raise PausedError(f"sesion_requiere_intervencion:{why}")
            self._step(
                record,
                "inventario",
                python(
                    "eureka_nacional_inventory_batch.py", "run", target, "--expect-sha256", expected
                ),
            )
            stop = (
                panel_module.read_json(self.root / target / "inventory_summary.json", {}) or {}
            ).get("stop_reason")
            if stop in {"session_expired", "invalid_tab"}:
                self._step(record, "panel", action=self._refresh_detail)
                raise PausedError(f"sesion_requiere_intervencion:{stop}")
            record.setdefault("inventory_runs", []).append(target)
        if groups:
            self._step(record, "panel", action=self._refresh_detail)
        documents = self._governing_lots(items)
        record.setdefault("document_lots", []).extend(
            {"run": run, "documents": len(ids)} for run, ids, _ in documents
        )
        for index, (run, ids, expected) in enumerate(documents):
            target_suffix = f"{suffix}d{index}"
            docs = [a for doc in ids for a in ("--document", doc)]
            self._step(
                record,
                "rectores_plan",
                python(
                    "eureka_nacional_targeted_documents.py",
                    "plan",
                    run,
                    *docs,
                    "--expect-sha256",
                    expected,
                    "--target-suffix",
                    target_suffix,
                ),
            )
            target = f"{targeted.TARGET_PREFIX}{run[5:]}_{target_suffix}"
            self._step(
                record,
                "descarga",
                python(
                    "eureka_nacional_targeted_documents.py",
                    "acquire-secop2",
                    target,
                    "--expect-sha256",
                    expected,
                ),
            )
            self._step(
                record,
                "analisis",
                python(
                    "eureka_nacional_targeted_documents.py",
                    "analyze",
                    target,
                    "--expect-sha256",
                    expected,
                    "--tesseract",
                    TESSERACT,
                ),
            )

    def _recent_days(self, source):
        data = panel_module.read_json(self.root / source / "processes.json", {}) or {}
        return int(data.get("recent_days") or 3)

    def _refresh_detail(self):
        self.refresh()
        return "panel regenerado"

    def _governing_lots(self, items):
        """Governing documents of the planned processes, grouped by the run that holds their
        inventory (computed after a fresh offline consolidation)."""
        wanted = {i["key"] for i in items}
        groups = {}
        for record in self.consolidate()["records"]:
            if record["key"] not in wanted or record.get("inventory") != "complete":
                continue
            if record.get("analysis"):
                continue
            doc, _ = next_lot.governing_candidate(record)
            if doc is None:
                continue
            for entry in reversed(record["runs"]):
                try:
                    targeted.preview_plan(self.root / entry["run"], [doc["document_id"]])
                except (ValueError, KeyError, TypeError, OSError):
                    continue
                groups.setdefault(entry["run"], []).append(str(doc["document_id"]))
                break
        lots = []
        for run, ids in groups.items():
            ids = ids[:MAX_PROCESSES]
            _, expected, *_ = targeted.preview_plan(self.root / run, ids)
            lots.append((run, ids, expected))
        return lots

    def _outcomes(self, items):
        records = {
            r["key"]: r
            for r in (
                panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {}) or {}
            ).get("records", [])
        }
        rows = []
        for item in items:
            record = records.get(item["key"]) or {}
            rows.append(
                {
                    "key": item["key"],
                    "group": record.get("group"),
                    "documents_status": record.get("documents_status"),
                    "pending_reason": record.get("pending_reason"),
                    "batch": item.get("batch"),
                    "stage": item.get("stage"),
                }
            )
        return rows

    def _refresh_panel(self):
        panel = panel_module.consolidate(self.root, now=datetime.now(BOGOTA))
        panel_module.write_panel(self.root, panel)

    # ------------------------------------------------------------ helpers

    def _lock_path(self):
        return self.root / panel_module.PANEL_DIR / ui_run.LOCK_FILE

    def _save(self, record):
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{record['flow_id']}.json"
        temp = self.dir / f".{record['flow_id']}.tmp"
        temp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)

    def status(self):
        with self.lock:
            if self.active is not None:
                return {"active": True, "flow": json.loads(json.dumps(self.active))}
        files = sorted(self.dir.glob("[0-9]*.json")) if self.dir.exists() else []
        last = panel_module.read_json(files[-1], None) if files else None
        return {"active": False, "flow": last}


class StepFailedError(Exception):
    def __init__(self, name):
        super().__init__(name)
        self.name = name


class PausedError(Exception):
    """A safe pause: the session needs the operator; nothing is retried automatically."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason
