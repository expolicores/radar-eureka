"""Ingesta de binarios SECOP I verificados previamente; nunca realiza llamadas de red.

El catálogo local (``manifest.json`` + binarios ``sha256/<aa>/<sha256>``) asocia cada
identidad documental SECOP I con su ruta publicada y su hash. El adaptador solo entrega un
binario cuando identidad, ruta, hash, tamaño y firma PDF coinciden; si no existe, el estado
es explícito (``secop1_verified_binary_unavailable``), nunca un documento vacío.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from public_procurement.shared import secop1

from ..domain.document import (
    SECOP1_DOCUMENT_DATASET,
    AcquisitionError,
    SourceDocument,
    StoredBinary,
)
from ..ports import BinaryStorage
from .local_storage import LocalBinaryStorage

MANIFEST = "manifest.json"
MANIFEST_FORMAT = "secop1-verified-binaries/v1"
SUPPORTED_CONTENT_TYPES = frozenset({"application/pdf"})
CHUNK = 65536


class Secop1CatalogError(ValueError):
    """Catálogo local inválido: se rechaza completo, nunca se usa parcialmente."""


@dataclass(frozen=True)
class VerifiedSecop1Binary:
    document_id: str
    constancia: str
    relative_path: str
    sha256: str
    observed_size: int
    content_type: str
    provenance: dict[str, str]

    @property
    def storage_path(self) -> str:
        return f"sha256/{self.sha256[:2]}/{self.sha256}"


def _entry(raw: Any) -> VerifiedSecop1Binary:
    if not isinstance(raw, dict):
        raise Secop1CatalogError("Entrada de catálogo inválida.")
    document_id, path = raw.get("document_id"), raw.get("relative_path")
    constancia = secop1.valid_constancia(raw.get("constancia"))
    sha256, size = raw.get("sha256"), raw.get("observed_size")
    content_type, provenance = raw.get("content_type"), raw.get("provenance", {})
    if (
        constancia is None
        or not isinstance(document_id, str)
        or not isinstance(path, str)
        or not secop1.document_matches_reference(document_id, path)
        or secop1.constancia_from_identity(document_id.rsplit(":", 1)[0]) != constancia
    ):
        raise Secop1CatalogError("Identidad SECOP I inconsistente con su ruta publicada.")
    if (
        not isinstance(sha256, str)
        or len(sha256) != 64
        or any(c not in "0123456789abcdef" for c in sha256)
        or type(size) is not int
        or size <= 0
    ):
        raise Secop1CatalogError("Hash o tamaño inválido en el catálogo.")
    if content_type not in SUPPORTED_CONTENT_TYPES or not path.lower().endswith(".pdf"):
        raise Secop1CatalogError("Solo se admiten PDF SECOP I verificados.")
    if not isinstance(provenance, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in provenance.items()
    ):
        raise Secop1CatalogError("Procedencia inválida en el catálogo.")
    return VerifiedSecop1Binary(
        document_id, constancia, path, sha256, size, content_type, dict(provenance)
    )


class Secop1VerifiedCatalog:
    """Índice en memoria del catálogo; vacío si no hay ruta configurada."""

    def __init__(self, root: Path | None) -> None:
        self.root = root.resolve() if root is not None else None
        self.entries: dict[str, VerifiedSecop1Binary] = {}
        if self.root is None:
            return
        try:
            data = json.loads((self.root / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise Secop1CatalogError("No fue posible leer el catálogo SECOP I local.") from exc
        if not isinstance(data, dict) or data.get("format") != MANIFEST_FORMAT:
            raise Secop1CatalogError("Formato de catálogo SECOP I desconocido.")
        documents = data.get("documents")
        if not isinstance(documents, list):
            raise Secop1CatalogError("El catálogo SECOP I no tiene documentos.")
        for raw in documents:
            entry = _entry(raw)
            known = self.entries.get(entry.document_id)
            if known is not None and known != entry:
                raise Secop1CatalogError("Catálogo SECOP I contradictorio.")
            self.entries[entry.document_id] = entry

    def find(self, document_id: str, relative_path: str) -> VerifiedSecop1Binary | None:
        entry = self.entries.get(document_id)
        return entry if entry is not None and entry.relative_path == relative_path else None


class VerifiedSecop1Downloader:
    def __init__(self, catalog: Secop1VerifiedCatalog, max_bytes: int) -> None:
        self.catalog, self.max_bytes = catalog, max_bytes

    def download(self, source: SourceDocument, storage: BinaryStorage) -> StoredBinary:
        reference = source.acquisition_reference
        if source.dataset_id != SECOP1_DOCUMENT_DATASET or reference is None:
            raise AcquisitionError("unsupported_source", "Documento fuera del alcance SECOP I.")
        if not secop1.document_matches_reference(source.id_documento, reference):
            raise AcquisitionError(
                "secop1_reference_mismatch",
                "La identidad documental no corresponde a la ruta publicada.",
            )
        entry = self.catalog.find(source.id_documento, reference)
        if entry is None or self.catalog.root is None:
            raise AcquisitionError(
                "secop1_verified_binary_unavailable",
                "No hay binario SECOP I verificado para este documento.",
            )
        verified = LocalBinaryStorage(self.catalog.root)
        with verified.open_verified(
            entry.storage_path, entry.sha256, entry.observed_size, self.max_bytes
        ) as file:
            if file.read(5) != b"%PDF-":
                raise AcquisitionError("invalid_content", "El binario verificado no es un PDF.")
            file.seek(0)
            stored = storage.store(
                iter(lambda: file.read(CHUNK), b""),
                original_name=source.original_name,
                content_type=entry.content_type,
                expected_size=entry.observed_size,
                max_bytes=self.max_bytes,
            )
        if stored.sha256 != entry.sha256 or stored.observed_size != entry.observed_size:
            raise AcquisitionError(
                "integrity_mismatch", "El binario almacenado no coincide con el verificado."
            )
        return stored
