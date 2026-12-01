import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from public_procurement.shared import secop1

DOCUMENT_DATASET = "dmgg-8hin"
# Inventario SECOP I publicado por Licitaciones.info; la adquisición usa la ruta publicada.
SECOP1_DOCUMENT_DATASET = "secop1-licinfo"
SUPPORTED_DOCUMENT_DATASETS = frozenset({DOCUMENT_DATASET, SECOP1_DOCUMENT_DATASET})


class AcquisitionStatus(StrEnum):
    PENDING = "pending"
    AVAILABLE = "available"
    FAILED = "failed"


class AcquisitionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SourceDocument:
    id_documento: str
    portfolio_id: str
    original_name: str
    fecha_carga: datetime | None
    source_url: str | None
    dataset_id: str = DOCUMENT_DATASET
    # Dato de adquisición propio de la fuente (SECOP I: ruta relativa publicada); no es URL.
    acquisition_reference: str | None = None

    def __post_init__(self) -> None:
        if not self.id_documento or len(self.id_documento) > 128:
            raise ValueError("Identificador documental inválido.")
        if not self.portfolio_id or len(self.portfolio_id) > 128:
            raise ValueError("Portafolio documental inválido.")
        if self.dataset_id not in SUPPORTED_DOCUMENT_DATASETS:
            raise ValueError("Dataset documental no soportado.")
        if self.dataset_id == DOCUMENT_DATASET and self.acquisition_reference is not None:
            raise ValueError("SECOP II no admite referencias de adquisición propias.")
        if self.dataset_id == SECOP1_DOCUMENT_DATASET:
            reference = self.acquisition_reference
            if (
                reference is None
                or self.source_url is not None
                or not secop1.document_matches_reference(self.id_documento, reference)
                or secop1.constancia_from_identity(self.portfolio_id) is None
                or not self.id_documento.startswith(self.portfolio_id + ":")
            ):
                raise ValueError("Documento SECOP I sin identidad o referencia verificable.")


@dataclass(frozen=True)
class StoredBinary:
    sha256: str
    storage_path: str
    observed_size: int
    content_type: str


@dataclass(frozen=True)
class Document:
    id: uuid.UUID
    source: SourceDocument
    status: AcquisitionStatus


@dataclass(frozen=True)
class DocumentVersion:
    id: uuid.UUID
    document_id: uuid.UUID
    sha256: str
    storage_path: str
    observed_size: int
    content_type: str
    original_name: str
    fecha_carga: datetime | None
    source_url: str | None
    downloaded_at: datetime


@dataclass(frozen=True)
class DownloadSummary:
    available: int
    failed: int
