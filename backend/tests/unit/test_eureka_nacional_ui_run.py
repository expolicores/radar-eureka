"""Simulated national run from the interface: no browser, no provider, no paid request."""

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_api as api
import eureka_nacional_panel as panel
import eureka_nacional_ui_readiness as readiness_module
import eureka_nacional_ui_run as ui_run

READY = {
    "ready": True,
    "checks": [{"name": n, "ok": True} for n in ("edge", "tabs", "marker", "preflight", "session")],
}
NOT_READY = {
    "ready": False,
    "checks": [
        {"name": "edge", "ok": True},
        {"name": "tabs", "ok": True},
        {"name": "marker", "ok": True},
        {"name": "preflight", "ok": True},
        {
            "name": "session",
            "ok": False,
            "detail": {"reason": "no_recent_feed_request"},
            "instruction": "Pase a mano el listado de Contratos a la página 2",
        },
    ],
}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def notice(number, *, excluded=None):
    return {
        "process_reference": f"ref:{number}",
        "source": "secop2",
        "source_identity": f"CO1.NTC.{number}",
        "object": "Papelería",
        "published_at": "2026-11-27T10:00:00",
        "excluded_reason": excluded,
    }


class FakeProcess:
    """Imitates the national runner: progress lines on stdout, files in its run folder."""

    def __init__(
        self, root, *, status="discovery_completed", exit_code=0, depth=True, errors=(), gate=None
    ):
        self.root, self.status, self.exit_code = root, status, exit_code
        self.depth, self.errors, self.gate = depth, list(errors), gate
        self.killed = False

    @property
    def stdout(self):
        run = self.root / "en01-sim"
        yield json.dumps({"output": str(run)}) + "\n"
        yield json.dumps({"progress": {"page": 1, "received": 50}}) + "\n"
        if self.gate is not None:
            self.gate.wait(5)
        yield json.dumps({"progress": {"page": 2, "received": 50}}) + "\n"
        write(
            run / "processes.json",
            {
                "processes": [notice(1), notice(9), notice(10, excluded="supply_mismatch")],
                "stop_reason": "window_start_reached" if self.depth else "page_budget",
                "coverage": {
                    "pagination_depth_reached_window_start": self.depth,
                    "window_start": "2026-11-25T10:00-05:00",
                },
            },
        )
        write(run / "metrics.json", {"status": self.status, "request_credits_used": 2})
        write(run / "errors.json", self.errors)

    def wait(self):
        return self.exit_code

    def kill(self):
        self.killed = True


@pytest.fixture
def root(tmp_path):
    base = tmp_path / "runs"
    write(base / "en01-old" / "processes.json", {"processes": [notice(1)]})
    panel.write_panel(base, panel.consolidate(base, reviews=[]))
    return base


def controller(root, process_factory, check=READY, refreshed=None):
    calls = []

    def spawn(argv, **kwargs):
        calls.append(argv)
        return process_factory()

    def refresh():
        (refreshed if refreshed is not None else []).append(True)

    runs = ui_run.RunController(root, spawn=spawn, check=lambda: check, refresh=refresh)
    return runs, calls


def wait_finished(runs, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = runs.status()
        if not state["active"] and state["run"] and state["run"].get("finished_at"):
            return state["run"]
        time.sleep(0.02)
    raise AssertionError("la corrida simulada no terminó")


def test_session_not_ready_blocks_without_confirmation_or_spawn(root):
    runs, calls = controller(root, lambda: FakeProcess(root), check=NOT_READY)

    result = runs.readiness()

    assert result["ready"] is False
    assert "confirmation_id" not in result
    assert result["checks"][-1]["instruction"]
    assert runs.start("cualquiera") == {
        "started": False,
        "reason": "confirmacion_invalida_o_vencida",
    }
    assert calls == []


def test_ready_session_runs_once_with_the_fixed_discovery_only_command(root):
    refreshed = []
    runs, calls = controller(root, lambda: FakeProcess(root), refreshed=refreshed)
    ready = runs.readiness()

    assert ready["ready"]
    assert ready["configuration"]["recent_days"] == 3
    assert runs.start(ready["confirmation_id"])["started"] is True
    run = wait_finished(runs)

    argv = calls[0]
    assert argv[1].endswith("eureka_nacional_en01.py")
    assert argv[2:] == [
        "--exploratory",
        "--discovery-only",
        "--include-secop1",
        "--processes",
        "15",
        "--discovery-pages",
        "80",
        "--recent-days",
        "3",
    ]
    assert not any("inventor" in a or "download" in a or "stream" in a for a in argv)
    assert run["status"] == "finalizada"
    assert run["credits_used"] == 2
    assert [p["page"] for p in run["pages"]] == [1, 2]
    assert run["notices_received"] == 100
    assert run["new_identities"] == 2
    assert run["duplicates_known"] == 1
    assert run["new_eligible"] == ["CO1.NTC.9"]
    assert run["window_covered"] is True
    assert run["panel_refreshed"] is True
    assert refreshed == [True]
    assert "known_before" not in run
    assert not (root / panel.PANEL_DIR / ui_run.LOCK_FILE).exists()


def test_confirmation_is_single_use_double_click_starts_one_run(root):
    gate = threading.Event()
    runs, calls = controller(root, lambda: FakeProcess(root, gate=gate))
    token = runs.readiness()["confirmation_id"]

    first = runs.start(token)
    second = runs.start(token)
    gate.set()
    wait_finished(runs)

    assert first["started"] is True
    assert second == {"started": False, "reason": "confirmacion_invalida_o_vencida"}
    assert len(calls) == 1


def test_active_run_blocks_readiness_and_a_new_confirmation(root):
    gate = threading.Event()
    runs, calls = controller(root, lambda: FakeProcess(root, gate=gate))
    runs.start(runs.readiness()["confirmation_id"])
    time.sleep(0.1)

    busy = runs.readiness()
    assert busy["busy"] is True
    assert "confirmation_id" not in busy
    assert runs.status()["active"] is True
    gate.set()
    wait_finished(runs)
    assert len(calls) == 1


def test_lock_from_another_process_prevents_concurrent_runs(root):
    runs, calls = controller(root, lambda: FakeProcess(root))
    lock = root / panel.PANEL_DIR / ui_run.LOCK_FILE
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("x", encoding="utf-8")

    assert runs.start(runs.readiness()["confirmation_id"]) == {
        "started": False,
        "reason": "corrida_activa",
    }
    assert calls == []


def test_expired_confirmation_is_refused(root):
    clock = SimpleNamespace(now=1000.0)
    clock.time = lambda: clock.now
    runs = ui_run.RunController(
        root, spawn=lambda *a, **k: None, check=lambda: READY, refresh=lambda: None, clock=clock
    )
    token = runs.readiness()["confirmation_id"]
    clock.now += ui_run.CONFIRMATION_SECONDS + 1

    assert runs.start(token)["reason"] == "confirmacion_invalida_o_vencida"


def test_executor_error_keeps_the_result_and_never_retries(root):
    process = lambda: FakeProcess(  # noqa: E731
        root,
        status="partial",
        exit_code=12,
        depth=False,
        errors=[{"stage": "cdp", "code": "session_not_ready"}],
    )
    runs, calls = controller(root, process)
    runs.start(runs.readiness()["confirmation_id"])
    run = wait_finished(runs)

    assert run["status"] == "detenida"
    assert run["exit_code"] == 12
    assert run["error_codes"] == ["session_not_ready"]
    assert run["window_covered"] is False
    assert len(calls) == 1
    assert runs.status()["run"]["run_id"] == run["run_id"]  # stored for the interface


def test_spawn_failure_is_recorded_safely(root):
    def boom():
        raise OSError("no python")

    runs, _ = controller(root, boom)
    runs.start(runs.readiness()["confirmation_id"])
    run = wait_finished(runs)

    assert run["status"] == "detenida"
    assert run["error"] == "OSError"
    assert "no python" not in json.dumps(run)


def test_watchdog_kills_a_runner_that_exceeds_the_hard_stop(root, monkeypatch):
    process = FakeProcess(root)
    runs, _ = controller(root, lambda: process)
    runs._stop(process, {})
    assert process.killed is True


# ------------------------------------------------------------ HTTP layer


@pytest.fixture
def http(root):
    gate = threading.Event()
    runs, calls = controller(root, lambda: FakeProcess(root, gate=gate))
    store = api.Store(root, root / "reviews.json")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(store, [], runs))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/api/nacional", runs, calls, gate
    gate.set()
    httpd.shutdown()
    httpd.server_close()


def call(base, path, body=None, *, header=True, method="POST"):
    request = urllib.request.Request(  # noqa: S310 - local test server
        base + path,
        data=json.dumps(body or {}).encode() if method == "POST" else None,
        method=method,
        headers={
            "Content-Type": "application/json",
            **({"X-Eureka-Nacional": "1"} if header else {}),
        },
    )
    try:
        with urllib.request.urlopen(request) as response:  # noqa: S310 - local test server
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_http_flow_ignores_browser_parameters_and_blocks_duplicates(http):
    base, runs, calls, gate = http

    assert call(base, "/run/readiness", header=False)[0] == 403
    status, ready = call(base, "/run/readiness")
    assert status == 200
    assert ready["ready"]
    body = {
        "confirmation_id": ready["confirmation_id"],
        "argv": ["calc.exe"],
        "pages": 999,
        "recent_days": 30,
    }
    assert call(base, "/run/start", body)[0] == 202
    assert call(base, "/run/start", body)[0] == 409
    gate.set()
    wait_finished(runs)
    assert len(calls) == 1
    assert "calc.exe" not in calls[0]
    assert "999" not in calls[0]
    status, state = call(base, "/run/status", method="GET")
    assert status == 200
    assert state["run"]["status"] == "finalizada"
    text = json.dumps(state).lower()
    assert "cookie" not in text
    assert "token" not in text
    assert "csrf" not in text


def test_run_module_never_touches_the_regional_backend_or_the_provider():
    source = Path(ui_run.__file__).read_text(encoding="utf-8")

    assert "8000" not in source
    assert "playwright" not in source
    assert "urllib" not in source
    assert "licitaciones.info" not in source.lower().replace("licitaciones.info,", "")
    assert "--download" not in source
    assert "inventory" not in source


# ------------------------------------------------------------ readiness script


def test_readiness_stops_when_edge_is_closed(monkeypatch):
    def refuse(path):
        raise OSError("refused")

    monkeypatch.setattr(readiness_module, "local_json", refuse)
    checks = readiness_module.readiness()

    assert [c["name"] for c in checks] == ["edge"]
    assert checks[0]["ok"] is False
    assert "Edge" in checks[0]["instruction"]


def test_readiness_requires_a_single_contracts_tab(monkeypatch):
    tabs = [
        {"type": "page", "url": "https://col.licitaciones.info/cliente/contratos"},
        {"type": "page", "url": "https://example.org"},
    ]
    monkeypatch.setattr(
        readiness_module, "local_json", lambda path: {} if path == "/json/version" else tabs
    )
    checks = readiness_module.readiness()

    assert [c["name"] for c in checks] == ["edge", "tabs"]
    assert checks[-1]["ok"] is False


def test_readiness_refuses_a_preflight_with_two_profiles(monkeypatch, tmp_path):
    tabs = [{"type": "page", "url": "https://col.licitaciones.info/cliente/contratos"}]
    monkeypatch.setattr(
        readiness_module, "local_json", lambda path: {} if path == "/json/version" else tabs
    )
    monkeypatch.setattr(readiness_module.runner, "OUTPUT_ROOT", tmp_path)
    verdict = {
        "verdict": {
            "session": "valid",
            "profile": "multiple",
            "profile_count": 2,
            "profile_changed": False,
        }
    }
    monkeypatch.setattr(
        readiness_module.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(stdout=json.dumps(verdict) + "\n"),
    )
    checks = readiness_module.readiness()

    assert [c["name"] for c in checks] == ["edge", "tabs", "marker", "preflight"]
    assert checks[-1]["ok"] is False


def test_readiness_output_has_no_secrets(monkeypatch, capsys):
    monkeypatch.setattr(
        readiness_module,
        "readiness",
        lambda: [{"name": "edge", "ok": False, "detail": None, "instruction": "x"}],
    )
    readiness_module.main()
    output = json.loads(capsys.readouterr().out)

    assert output["ready"] is False
    assert output["network_requests_paid"] == 0
    assert set(output) == {"ready", "checks", "network_requests_paid"}


class PartialProcess(FakeProcess):
    """A search that stopped on its page ceiling with part of the window uncovered."""

    @property
    def stdout(self):
        yield from super().stdout
        data = json.loads((self.root / "en01-sim" / "processes.json").read_text(encoding="utf-8"))
        data["coverage"] = {
            "pagination_depth_reached_window_start": False,
            "uncovered_hours": 2.9,
            "uncovered_fraction": 0.041,
            "next_page": 81,
            "continuable": True,
        }
        write(self.root / "en01-sim" / "processes.json", data)


def test_continue_mode_resumes_the_stored_search_from_its_next_page(root):
    runs, calls = controller(root, lambda: PartialProcess(root, depth=False))
    first = runs.readiness("discovery")
    assert first["configuration"]["intent"] == "discovery"
    assert runs.start(first["confirmation_id"])["started"] is True
    partial = wait_finished(runs)
    assert partial["window_covered"] is False
    assert partial["intent"] == "discovery"

    ready = runs.readiness("continue")

    assert ready["configuration"]["continuation_of"] == "en01-sim"
    assert ready["configuration"]["start_page"] == 81
    assert ready["configuration"]["uncovered_hours"] == 2.9
    assert runs.start(ready["confirmation_id"])["started"] is True
    wait_finished(runs)
    assert calls[1][-2:] == ["--continue-discovery", "en01-sim"]
    assert "--continue-discovery" not in calls[0]


def test_continue_is_refused_when_the_last_search_covered_its_window(root):
    runs, calls = controller(root, lambda: FakeProcess(root))
    ready = runs.readiness()
    runs.start(ready["confirmation_id"])
    wait_finished(runs)

    result = runs.readiness("continue")

    assert result["ready"] is False
    assert result["reason"] == "sin_descubrimiento_para_continuar"
    assert "confirmation_id" not in result
    assert len(calls) == 1
