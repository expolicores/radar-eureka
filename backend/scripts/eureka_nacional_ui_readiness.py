"""Zero-credit readiness of the dedicated Edge before a national discovery from the interface.

Checks, in order, and stops at the first failure:

1. the dedicated Edge answers on 127.0.0.1:9232 (local DevTools endpoint);
2. exactly one page tab is open and it is Contratos;
3. no preventive marker is present;
4. the passive profile preflight (temporary tab, provider feed blocked, no POST): valid
   session, only the configured profile, a single profile, no profile change;
5. the zero-request session readiness of the Contratos tab: a recent accepted feed request
   of the configured profile (the operator paginated the list by hand).

No step sends a paid feed request. The output is one JSON object with booleans, reasons and
instructions; it never contains cookies, tokens, profile identifiers or page content.
"""

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import eureka_nacional_cdp_stream as streaming
import eureka_nacional_en01 as runner

CDP = "http://127.0.0.1:9232"
INSTRUCTIONS = {
    "edge": "Abra el Edge dedicado de Eureka Nacional (perfil EurekaNacional\\EdgeCDP, puerto "
    "9232) con el script de siempre.",
    "tabs": "Deje una sola pestaña abierta, en col.licitaciones.info/cliente/contratos.",
    "marker": "Hay un marcador preventivo de una descarga anterior: no se puede buscar hasta "
    "revisarlo.",
    "preflight": "Inicie sesión en Licitaciones.info y verifique que esté seleccionado sólo el "
    "perfil configurado.",
    "session": "Pase a mano el listado de Contratos a la página 2 (como mucho 15 minutos antes) "
    "y vuelva a comprobar.",
}


def check(name, ok, detail=None):
    return {
        "name": name,
        "ok": bool(ok),
        "detail": detail,
        "instruction": None if ok else INSTRUCTIONS[name],
    }


def local_json(path):
    with urllib.request.urlopen(CDP + path, timeout=3) as response:  # noqa: S310 - fixed local
        return json.loads(response.read())


def readiness():
    checks = []
    try:
        local_json("/json/version")
        checks.append(check("edge", True))
    except OSError:
        checks.append(check("edge", False, "El puerto 9232 no responde"))
        return checks
    pages = [t for t in local_json("/json/list") if t.get("type") == "page"]
    contracts = [t for t in pages if "licitaciones.info/cliente/contratos" in t.get("url", "")]
    checks.append(
        check(
            "tabs",
            len(pages) == 1 and len(contracts) == 1,
            f"{len(pages)} pestañas abiertas, {len(contracts)} de Contratos",
        )
    )
    if not checks[-1]["ok"]:
        return checks
    marker = (runner.OUTPUT_ROOT / streaming.MARKER_NAME).exists()
    checks.append(check("marker", not marker, "Marcador presente" if marker else None))
    if marker:
        return checks
    script = Path(__file__).with_name("eureka_nacional_profile_preflight.py")
    result = subprocess.run(  # noqa: S603 - fixed local script, no browser input
        [sys.executable, str(script)], capture_output=True, text=True, timeout=120, check=False
    )
    verdict = {}
    for line in reversed(result.stdout.splitlines()):
        if line.startswith("{"):
            verdict = json.loads(line).get("verdict", {})
            break
    preflight_ok = (
        verdict.get("session") == "valid"
        and verdict.get("profile") == "only_configured"
        and verdict.get("profile_count") == 1
        and verdict.get("profile_changed") is False
    )
    checks.append(
        check(
            "preflight",
            preflight_ok,
            {k: verdict.get(k) for k in ("session", "profile", "profile_count", "profile_changed")},
        )
    )
    if not preflight_ok:
        return checks
    from licitaciones_cdp_runtime import connect_browser, find_page
    from playwright.sync_api import sync_playwright

    from public_procurement.licitaciones_cdp.configuration import resolve_profile_id

    with sync_playwright() as playwright:
        page = find_page(connect_browser(playwright, CDP))
        state = page.evaluate(runner.READINESS_SCRIPT, {"profile": str(resolve_profile_id(None))})
    verdict = runner.session_readiness(state)
    checks.append(
        check(
            "session",
            verdict["ready"],
            {
                "reason": verdict["reason"],
                "last_feed": verdict["last_feed"],
            },
        )
    )
    return checks


def main():
    try:
        checks = readiness()
    except Exception as error:
        checks = [
            {
                "name": "edge",
                "ok": False,
                "detail": type(error).__name__,
                "instruction": INSTRUCTIONS["edge"],
            }
        ]
    print(
        json.dumps(
            {
                "ready": all(c["ok"] for c in checks) and len(checks) == 5,
                "checks": checks,
                "network_requests_paid": 0,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
