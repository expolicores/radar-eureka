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
    "reevaluacion": 180,
    "inventario_plan": 120,
    "inventario_preflight": 180,
    "inventario": 480,
    "rectores_plan": 120,
    "descarga": 420,
    "analisis": 600,
}
LABELS = {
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


def build_plan(panel, now):
    """Every eligible document pending, not only the latest run's new processes."""
    pending = [
        r
        for r in panel.get("records", [])
        if r.get("pending_reason") and r.get("validity") != "closed"
    ]
    candidates, manual, excluded = [], [], []
    for record in sorted(pending, key=lambda r: priority(r, now)):
        reason = exclusion(record, now)
        if reason is not None:
            excluded.append(summary(record, reason=reason))
            continue
        step, why = stage(record)
        if step is None:
            manual.append(summary(record, reason=why))
        else:
            candidates.append((record, step))
    items = [
        summary(record, stage=step, source_run=source_run(record))
        for record, step in candidates[:MAX_PROCESSES]
    ]
    deferred = [
        summary(record, stage=step, reason="limite_operativo_del_lote")
        for record, step in candidates[MAX_PROCESSES:]
    ]
    plan = {
        "items": items,
        "deferred": deferred,
        "manual": manual,
        "excluded": excluded,
        "counts": {
            "pending_eligible": len(candidates) + len(manual),
            "automatic": len(candidates),
            "next_batch": len(items),
            "deferred": len(deferred),
            "manual": len(manual),
            "excluded": len(excluded),
        },
        "excluded_by_reason": dict(sorted(Counter(e["reason"] for e in excluded).items())),
        "limits": {
            "processes": MAX_PROCESSES,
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
        "needs_session": any(i["stage"] == "inventario" for i in items),
    }
    plan["plan_sha256"] = digest([(i["key"], i["stage"], i.get("source_run")) for i in items])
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

    def plan(self):
        panel = panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {})
        return build_plan(panel or {"records": []}, self.now())

    def _busy(self):
        return self.active is not None or self._lock_path().exists()

    def readiness(self):
        plan = self.plan()
        public = {
            **plan,
            "excluded": [e for e in plan["excluded"] if e["reason"] not in BULK_REASONS],
        }
        payload = {"plan": public, "busy": self._busy(), "ready": False, "checks": []}
        if payload["busy"] or not plan["items"]:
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
                self.confirmations = {token: (self.clock.time(), plan["plan_sha256"])}
            payload["confirmation_id"] = token
        return payload

    def start(self, confirmation_id):
        with self.lock:
            issued = self.confirmations.pop(str(confirmation_id or ""), None)
            if issued is None or self.clock.time() - issued[0] > CONFIRMATION_SECONDS:
                return {"started": False, "reason": "confirmacion_invalida_o_vencida"}
            plan = self.plan()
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

    def _step(self, record, name, argv=None, action=None):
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
                ok = code == 0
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

    def _run(self, record):
        plan = record["plan"]
        suffix = "ui" + record["flow_id"][2:8] + record["flow_id"][9:13]
        try:
            groups = {}
            for item in plan["items"]:
                if item["stage"] == "inventario":
                    groups.setdefault(item["source_run"], []).append(item["key"])
            inventory_runs = []
            for index, (source, keys) in enumerate(sorted(groups.items())):
                days = self._recent_days(source)
                if not (self.root / source / f"window_reevaluation_{days}d.json").is_file():
                    self._step(
                        record,
                        "reevaluacion",
                        python(
                            "eureka_nacional_window_reevaluation.py", source, "--recent-days", days
                        ),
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
                expected = panel_module.read_json(
                    self.root / target / inventory_batch.PLAN_FILE, {}
                )["batch_sha256"]
                self._step(
                    record,
                    "inventario_preflight",
                    python("eureka_nacional_inventory_batch.py", "preflight", target),
                )
                self._step(
                    record,
                    "inventario",
                    python(
                        "eureka_nacional_inventory_batch.py",
                        "run",
                        target,
                        "--expect-sha256",
                        expected,
                    ),
                )
                inventory_runs.append(target)
            if inventory_runs:
                record["inventory_runs"] = inventory_runs
                self._step(record, "panel", action=self._refresh_detail)
            documents = self._governing_lots(plan)
            record["document_lots"] = [
                {"run": run, "documents": len(ids)} for run, ids, _ in documents
            ]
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
            record["status"] = "finalizada"
        except StepFailedError as failed:
            record.update(status="detenida", failed_step=failed.name)
        except Exception as error:
            record.update(status="detenida", error=type(error).__name__)
        finally:
            try:
                self.refresh()
                record["outcomes"] = self._outcomes(plan)
                record["panel_refreshed"] = True
            except Exception as error:
                record["refresh_error"] = type(error).__name__
            record["finished_at"] = now_iso()
            self._save(record)
            with self.lock:
                self.active = None
                self._lock_path().unlink(missing_ok=True)

    def _recent_days(self, source):
        data = panel_module.read_json(self.root / source / "processes.json", {}) or {}
        return int(data.get("recent_days") or 3)

    def _refresh_detail(self):
        self.refresh()
        return "panel regenerado"

    def _governing_lots(self, plan):
        """Governing documents of the planned processes, grouped by the run that holds their
        inventory (computed after a fresh offline consolidation)."""
        wanted = {i["key"] for i in plan["items"]}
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

    def _outcomes(self, plan):
        records = {
            r["key"]: r
            for r in (
                panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {}) or {}
            ).get("records", [])
        }
        rows = []
        for item in plan["items"]:
            record = records.get(item["key"]) or {}
            rows.append(
                {
                    "key": item["key"],
                    "group": record.get("group"),
                    "documents_status": record.get("documents_status"),
                    "pending_reason": record.get("pending_reason"),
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
