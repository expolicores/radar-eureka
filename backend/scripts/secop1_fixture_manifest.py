"""Preparación de fixtures SECOP I desde artefactos locales de Eureka Nacional.

Herramienta offline de preparación, nunca dependencia runtime de Regional:
- solo lee directorios ``en01-*`` existentes (recibos, colas, inventarios, procesos);
- verifica identidad documental, ruta publicada, SHA-256, tamaño, ``%PDF-`` y ``%%EOF``;
- escribe un catálogo ``secop1-verified-binaries/v1`` y un ``replay.json`` determinísticos.

No hace solicitudes de red, no abre Edge/CDP y no modifica Nacional.

Uso:
    python scripts/secop1_fixture_manifest.py \
        --nacional-root "<EUREKA NACIONAL>/.local/eureka-nacional-spike" \
        --source-run en01-uc9h1l8y --constancia 26-13-14851414 \
        --document-id secop1:26-13-14851414:<sha256 de la ruta> --output <directorio>
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND / "src") not in sys.path:
    sys.path.insert(0, str(BACKEND / "src"))

from public_procurement.shared import secop1  # noqa: E402

CATALOG_FORMAT = "secop1-verified-binaries/v1"
REPLAY_FORMAT = "secop1-replay/v1"
OFFICIAL_RECORD = "https://www.contratos.gov.co/consultas/detalleProceso.do?numConstancia="
# Contrato de proceso de Regional (CandidateProcess); campos nacionales quedan fuera.
PROCESS_FIELDS = (
    "process_reference",
    "external_source",
    "profile_id",
    "codigo_proceso",
    "entity_name",
    "object",
    "department",
    "municipality",
    "published_at",
    "amount",
    "id_contrato",
    "id_fuente_contract",
    "id_ultima_fase",
    "key_config",
    "deadline_at",
    "deadline_timezone",
    "provider_status",
)


class FixtureError(RuntimeError):
    """Evidencia insuficiente o contradictoria: nunca se genera un fixture parcial."""


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def runs(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("en01-"))


def published_paths(run: Path) -> dict[str, str]:
    """document_id -> ruta publicada según colas (incluidas superseded) e inventarios."""
    found: dict[str, str] = {}
    sources = [*sorted(run.glob("secop1_queue*.json"))]
    if (run / "documents.json").exists():
        sources.append(run / "documents.json")
    for source in sources:
        data = load(source)
        entries = data.get("items", []) if isinstance(data, dict) else []
        if isinstance(data, list):
            entries = [d for process in data for d in process.get("documents", [])]
        for entry in entries:
            document_id, path = entry.get("document_id"), entry.get("relative_path")
            if not isinstance(document_id, str) or not document_id.startswith("secop1:"):
                continue
            if found.get(document_id, path) != path:
                raise FixtureError(f"Ruta contradictoria para {document_id} en {run.name}.")
            found[document_id] = path
    return found


def verified_binary(document_id: str, root: Path) -> tuple[dict[str, Any], bytes]:
    candidates = []
    for run in runs(root):
        receipts_file = run / "download_receipts.json"
        if not receipts_file.exists():
            continue
        receipt = load(receipts_file).get(f"{document_id}:pdf")
        if receipt is None:
            continue
        path = published_paths(run).get(document_id)
        if path is None or not secop1.document_matches_reference(document_id, path):
            raise FixtureError(f"{run.name}: recibo sin ruta publicada verificable.")
        binary_path = run / "binaries" / receipt["storage_path"]
        content = binary_path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if (
            digest != receipt["sha256"]
            or len(content) != receipt["observed_size"]
            or receipt["storage_path"] != f"sha256/{digest[:2]}/{digest}"
            or receipt.get("content_type") != "application/pdf"
            or not content.startswith(b"%PDF-")
            or b"%%EOF" not in content[-1024:]
        ):
            raise FixtureError(f"{run.name}: binario no verificable para {document_id}.")
        attempt = (
            run
            / "secop1_attempts"
            / (hashlib.sha256(document_id.encode()).hexdigest()[:32] + ".json")
        )
        outcome = load(attempt).get("outcome") if attempt.exists() else None
        candidates.append((run.name, path, digest, len(content), outcome, content))
    if not candidates:
        raise FixtureError(f"No hay recibo SECOP I para {document_id}.")
    if len({(c[1], c[2], c[3]) for c in candidates}) != 1:
        raise FixtureError(f"Recibos contradictorios para {document_id}.")
    acquired = [c for c in candidates if c[4] == "stored"]
    origin = (acquired or candidates)[0]
    run_name, path, digest, size, outcome, content = origin
    constancia = secop1.constancia_from_identity(document_id.rsplit(":", 1)[0])
    entry = {
        "document_id": document_id,
        "constancia": constancia,
        "relative_path": path,
        "sha256": digest,
        "observed_size": size,
        "content_type": "application/pdf",
        "provenance": {
            "origin": "eureka-nacional",
            "acquisition_run": run_name,
            "acquisition_outcome": outcome or "receipt_without_attempt_record",
            "receipt_key": f"{document_id}:pdf",
            "receipt_runs": ",".join(sorted(c[0] for c in candidates)),
        },
    }
    return entry, content


def replay_process(row: dict[str, Any], constancia: str) -> dict[str, Any]:
    process = {key: row.get(key) for key in PROCESS_FIELDS}
    process["raw_source_reference"] = {
        "idContrato": row.get("id_contrato"),
        "CodigoProceso": row.get("codigo_proceso"),
        # Reconstruido: Nacional derivó source_identity de este numConstancia.
        "Link": OFFICIAL_RECORD + constancia,
    }
    process["reconstructed_fields"] = ["raw_source_reference"]
    return process


def replay(root: Path, source_run: str, constancias: list[str]) -> dict[str, Any]:
    run = root / source_run
    processes_file = load(run / "processes.json")
    rows = {p.get("source_identity"): p for p in processes_file["processes"]}
    inventories = {d["process_reference"]: d["documents"] for d in load(run / "documents.json")}
    processes, documents = [], {}
    for constancia in sorted(constancias):
        row = rows.get(secop1.process_identity(constancia))
        if row is None:
            raise FixtureError(f"{source_run} no contiene secop1:{constancia}.")
        inventory = inventories.get(row["process_reference"])
        if inventory is None:
            raise FixtureError(f"{source_run} no contiene inventario de {constancia}.")
        processes.append(replay_process(row, constancia))
        documents[constancia] = sorted(
            (
                {
                    "document_id": d["document_id"],
                    "name": d["name"],
                    "extension": d["extension"],
                    "relative_path": d["relative_path"],
                    "displayed_size": d.get("displayed_size") or "",
                }
                for d in inventory
            ),
            key=lambda d: d["relative_path"],
        )
        for document in documents[constancia]:
            expected = secop1.document_identity(constancia, document["relative_path"])
            if document["document_id"] != expected:
                raise FixtureError(f"Identidad inconsistente en inventario de {constancia}.")
    return {
        "format": REPLAY_FORMAT,
        "source_run": source_run,
        "cutoff": processes_file["cutoff"],
        "processes": processes,
        "inventories": documents,
        "notes": [
            "Inventario reconstruido desde el inventario normalizado de Nacional; "
            "el HTML original del proveedor no se conservó.",
            "raw_source_reference.Link reconstruido desde la constancia (source_identity).",
            "Campos comerciales/nacionales excluidos: solo contrato CandidateProcess.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--nacional-root", type=Path, required=True)
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--constancia", action="append", required=True)
    parser.add_argument("--document-id", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        root = args.nacional_root.resolve()
        output = args.output.resolve()
        if output.is_relative_to(root):
            raise FixtureError("La salida no puede escribirse dentro de Nacional.")
        data = replay(root, args.source_run, args.constancia)
        entries = []
        output.mkdir(parents=True, exist_ok=True)
        for document_id in sorted(set(args.document_id)):
            constancia = secop1.constancia_from_identity(document_id.rsplit(":", 1)[0])
            if constancia not in args.constancia:
                raise FixtureError(f"{document_id} no pertenece a las constancias pedidas.")
            entry, content = verified_binary(document_id, root)
            target = output / "sha256" / entry["sha256"][:2] / entry["sha256"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            entries.append(entry)
        wanted = {e["sha256"] for e in entries}
        for stale in (output / "sha256").glob("*/*"):
            if stale.name not in wanted:
                stale.unlink()
        dump(output / "manifest.json", {"format": CATALOG_FORMAT, "documents": entries})
        dump(output / "replay.json", data)
    except (FixtureError, OSError, KeyError, ValueError) as error:
        print(f"Fixture no generado: {error}")
        return 1
    print(f"Fixture SECOP I: {len(entries)} binarios verificados -> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
