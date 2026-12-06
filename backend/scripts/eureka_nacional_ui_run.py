"""National discovery launched from the local interface (one confirmed run at a time).

The browser never sends commands, paths or budgets: the server builds a fixed argument list
for the validated national runner (``eureka_nacional_en01.py --exploratory --discovery-only``,
3-day window read until its start; the 80-page ceiling only guards against a runaway loop).
Modes: ``full`` (search, then the document analysis of the run is offered for authorization),
``discovery`` (search only) and ``continue`` (next pages of the last search, same window, when
its coverage stayed incomplete). Flow:

1. ``readiness()`` runs the zero-credit readiness script; only when everything is ready it
   issues a single-use confirmation id bound to the fixed configuration (10 minutes).
2. ``start(confirmation_id)`` consumes the id, takes an exclusive lock and starts the runner.
   A second click, a page reload or a parallel tab cannot start another run.
3. A monitor thread reads the runner's progress lines, waits for it to finish (hard stop at
   480 s), stores a run record, and on success rebuilds the panel offline and reports new
   candidates, duplicates and the coverage actually reached.

Never retries automatically. Records keep start, end, status, credits, pages, coverage and
error codes only: no cookies, tokens, profile identifiers or provider content.
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import eureka_nacional_feed_freshness as freshness
import eureka_nacional_panel as panel_module
from eureka_nacional_budget import OVER_LIMIT, assess_budget, load_budget_policy
from licitaciones_freshness import BOGOTA

RUNS_DIR = "ui_runs"
LOCK_FILE = "ui_run.lock"
CONFIRMATION_SECONDS = 600
HARD_STOP_SECONDS = 1080
CONFIGURATION = {
    "scope": "nacional",
    "sources": ["SECOP I", "SECOP II"],
    "recent_days": 3,
    "discovery_pages": 80,
    "request_credits": 90,
    "duration_seconds": 900,
    "mode": "discovery_only",
    "stops_at": "inicio_de_la_ventana",
    "processes": 15,
}
MODES = {"full", "discovery", "continue"}
SCRIPTS = Path(__file__).resolve().parent


def runner_argv(continuation=None):
    """Fixed command: the browser cannot influence it (a continuation names a stored run
    validated by the server, never a browser value)."""
    extra = ["--continue-discovery", continuation] if continuation else []
    return [
        sys.executable,
        str(SCRIPTS / "eureka_nacional_en01.py"),
        "--exploratory",
        "--discovery-only",
        "--include-secop1",
        "--processes",
        str(CONFIGURATION["processes"]),
        "--discovery-pages",
        str(CONFIGURATION["discovery_pages"]),
        "--recent-days",
        str(CONFIGURATION["recent_days"]),
        *extra,
    ]


def readiness_argv():
    return [sys.executable, str(SCRIPTS / "eureka_nacional_ui_readiness.py")]


def configuration_digest():
    return hashlib.sha256(json.dumps(CONFIGURATION, sort_keys=True).encode()).hexdigest()


def now_iso():
    return datetime.now(BOGOTA).isoformat(timespec="seconds")


class RunController:
    def __init__(self, root, *, spawn=subprocess.Popen, check=None, refresh=None, clock=time):
        self.root = Path(root)
        self.dir = self.root / panel_module.PANEL_DIR / RUNS_DIR
        self.spawn = spawn
        self.check = check or self._check_readiness
        self.refresh = refresh or self._refresh_panel
        self.clock = clock
        self.lock = threading.Lock()
        self.confirmations = {}
        self.active = None

    # ------------------------------------------------------------ readiness and confirmation

    def _check_readiness(self):
        result = subprocess.run(  # noqa: S603 - fixed local script
            readiness_argv(), capture_output=True, text=True, timeout=180, check=False
        )
        for line in reversed(result.stdout.splitlines()):
            if line.startswith("{"):
                return json.loads(line)
        return {
            "ready": False,
            "checks": [
                {
                    "name": "edge",
                    "ok": False,
                    "detail": "Sin respuesta de la comprobación",
                    "instruction": "Revise el Edge dedicado.",
                }
            ],
        }

    def continuable(self):
        """Stored run whose window stayed partly uncovered, or None."""
        last = self.status().get("run") or {}
        coverage = last.get("coverage") or {}
        if last.get("status") == "finalizada" and coverage.get("continuable"):
            return last.get("output_run")
        return None

    def readiness(self, mode="full"):
        mode = mode if mode in MODES else "full"
        busy = self.status().get("active")
        configuration = {**CONFIGURATION, "intent": mode}
        if busy:
            return {"ready": False, "busy": True, "checks": [], "configuration": configuration}
        continuation = None
        if mode == "continue":
            continuation = self.continuable()
            if continuation is None:
                return {
                    "ready": False,
                    "busy": False,
                    "checks": [],
                    "configuration": configuration,
                    "reason": "sin_descubrimiento_para_continuar",
                }
            last = self.status()["run"]
            configuration.update(
                continuation_of=continuation,
                start_page=(last.get("coverage") or {}).get("next_page"),
                uncovered_hours=(last.get("coverage") or {}).get("uncovered_hours"),
            )
        result = self.check()
        payload = {
            "ready": bool(result.get("ready")),
            "checks": result.get("checks", []),
            "configuration": configuration,
            "busy": False,
        }
        if payload["ready"]:
            token = secrets.token_urlsafe(18)
            with self.lock:
                # One pending at a time, bound to the mode and run it was shown for.
                self.confirmations = {token: (self.clock.time(), mode, continuation)}
            payload["confirmation_id"] = token
            payload["confirmation_expires_seconds"] = CONFIRMATION_SECONDS
        return payload

    # ------------------------------------------------------------ start

    def start(self, confirmation_id):
        # Read outside the lock (status() takes it); re-checked against the issued run below.
        current = self.continuable()
        with self.lock:
            issued = self.confirmations.pop(str(confirmation_id or ""), None)
            if issued is None or self.clock.time() - issued[0] > CONFIRMATION_SECONDS:
                return {"started": False, "reason": "confirmacion_invalida_o_vencida"}
            _, mode, continuation = issued
            if mode == "continue" and current != continuation:
                return {"started": False, "reason": "el_descubrimiento_cambio"}
            lock = self._lock_path()
            # A lock left by a stopped service expires after the hard stop plus margin.
            stale = lock.exists() and time.time() - lock.stat().st_mtime > HARD_STOP_SECONDS + 120
            if self.active is None and stale:
                lock.unlink(missing_ok=True)
            if self.active is not None or lock.exists():
                return {"started": False, "reason": "corrida_activa"}
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                with self._lock_path().open("x", encoding="utf-8") as handle:
                    handle.write(now_iso())
            except FileExistsError:
                return {"started": False, "reason": "corrida_activa"}
            run_id = datetime.now(BOGOTA).strftime("%Y%m%dT%H%M%S")
            record = {
                "run_id": run_id,
                "status": "preparando",
                "started_at": now_iso(),
                "configuration": {**CONFIGURATION, "intent": mode},
                "configuration_sha256": configuration_digest(),
                "intent": mode,
                "continuation_of": continuation,
                "pages": [],
                "notices_received": 0,
                "known_before": sorted(self._known_keys()),
            }
            self.active = record
            self._save(record)
        threading.Thread(target=self._monitor, args=(record,), daemon=True).start()
        return {"started": True, "run_id": run_id}

    # ------------------------------------------------------------ monitor

    def _monitor(self, record):
        try:
            process = self.spawn(
                runner_argv(record.get("continuation_of")),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                cwd=str(SCRIPTS.parent),
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
            record["status"] = "ejecutando"
            deadline = self.clock.time() + HARD_STOP_SECONDS
            watchdog = threading.Timer(HARD_STOP_SECONDS, self._stop, args=(process, record))
            watchdog.daemon = True
            watchdog.start()
            for line in process.stdout:
                self._read_line(record, line)
            exit_code = process.wait()
            watchdog.cancel()
            if self.clock.time() > deadline:
                record["stopped_by"] = "tiempo_maximo"
            record["exit_code"] = exit_code
            self._finish(record)
        except Exception as error:
            record.update(status="detenida", error=type(error).__name__)
        finally:
            record["finished_at"] = now_iso()
            record.pop("known_before", None)
            self._save(record)
            with self.lock:
                self.active = None
                self._lock_path().unlink(missing_ok=True)

    def _stop(self, process, record):
        record["stopped_by"] = "tiempo_maximo"
        process.kill()

    def _read_line(self, record, line):
        try:
            data = json.loads(line)
        except ValueError:
            return
        if "output" in data:
            record["output_run"] = Path(data["output"]).name
        elif "progress" in data:
            progress = data["progress"]
            record["pages"].append(
                {"page": progress.get("page"), "received": progress.get("received")}
            )
            record["notices_received"] += int(progress.get("received") or 0)
        self._save(record)

    def _finish(self, record):
        run = self.root / record["output_run"] if record.get("output_run") else None
        metrics = panel_module.read_json(run / "metrics.json", {}) if run else {}
        discovery = panel_module.read_json(run / "processes.json", {}) if run else {}
        errors = panel_module.read_json(run / "errors.json", []) if run else []
        record["credits_used"] = (metrics or {}).get("request_credits_used")
        record["runner_status"] = (metrics or {}).get("status")
        record["error_codes"] = sorted({str(e.get("code")) for e in errors or [] if e.get("code")})
        record["coverage"] = (discovery or {}).get("coverage")
        record["stop_reason"] = (discovery or {}).get("stop_reason")
        # Never claim the window: only the runner's own depth verdict counts.
        record["window_covered"] = bool(
            (record["coverage"] or {}).get("pagination_depth_reached_window_start")
        )
        processes = (discovery or {}).get("processes", [])
        policy = load_budget_policy()
        if processes:
            known = set(record.get("known_before", []))
            keys = list(dict.fromkeys(panel_module.identity_key(p) for p in processes))
            new = [k for k in keys if k not in known]
            record.update(
                notices_discovered=len(keys),
                new_identities=len(new),
                duplicates_known=len(keys) - len(new),
                new_eligible=sorted(
                    {
                        panel_module.identity_key(p)
                        for p in processes
                        if not p.get("excluded_reason")
                        and assess_budget(policy, p.get("amount"))["status"] != OVER_LIMIT
                        and panel_module.identity_key(p) not in known
                    }
                ),
            )
            # Offline rebuild from stored runs (also keeps a partial run's evidence visible).
            self.refresh()
            record["panel_refreshed"] = True
        ok = record.get("exit_code") == 0 and record["runner_status"] == "discovery_completed"
        record["status"] = "finalizada" if ok else "detenida"

    # ------------------------------------------------------------ helpers

    def _recomputed_coverage(self, run_name):
        """Coverage of an older stored run with the current rules (offline)."""
        import eureka_nacional_en01 as runner

        data = panel_module.read_json(self.root / run_name / "processes.json", {}) or {}
        try:
            cutoff = datetime.fromisoformat(data["cutoff"])
            return runner.coverage_summary(data, cutoff, int(data.get("recent_days") or 3))
        except (KeyError, TypeError, ValueError):
            return None

    def _known_keys(self):
        panel = panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {}) or {}
        return {r["key"] for r in panel.get("records", [])}

    def _refresh_panel(self):
        panel = panel_module.consolidate(self.root, now=datetime.now(BOGOTA))
        panel_module.write_panel(self.root, panel)

    def _lock_path(self):
        return self.root / panel_module.PANEL_DIR / LOCK_FILE

    def _save(self, record):
        self.dir.mkdir(parents=True, exist_ok=True)
        public = {k: v for k, v in record.items() if k != "known_before"}
        path = self.dir / f"{record['run_id']}.json"
        temp = self.dir / f".{record['run_id']}.tmp"
        temp.write_text(json.dumps(public, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)

    def status(self):
        with self.lock:
            if self.active is not None:
                return {
                    "active": True,
                    "run": {k: v for k, v in self.active.items() if k != "known_before"},
                }
        files = sorted(self.dir.glob("[0-9]*.json")) if self.dir.exists() else []
        last = panel_module.read_json(files[-1], None) if files else None
        if last and last.get("coverage"):
            # Computed from stored metadata only (no request).
            if "uncovered_hours" not in last["coverage"] and last.get("output_run"):
                last["coverage"] = self._recomputed_coverage(last["output_run"]) or last["coverage"]
                last["window_covered"] = bool(
                    last["coverage"].get("pagination_depth_reached_window_start")
                )
            coverage = last["coverage"]
            last["freshness"] = freshness.assess(
                coverage.get("newest_published_seen"),
                coverage.get("window_end") or last.get("started_at"),
            )
        return {"active": False, "run": last, "stale_lock": self._lock_path().exists()}
