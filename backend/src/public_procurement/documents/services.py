"""Servicios compartidos: inventario y adquisición, sin HTTP dentro de transacciones."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any, BinaryIO, Protocol

from sqlalchemy.orm import Session, sessionmaker

from public_procurement.ingestion.services import ProcessReference, build_process_query_service
from public_procurement.shared.config import Settings

from .adapters.local_storage import LocalBinaryStorage
from .adapters.routing import DatasetRoutingDownloader
from .adapters.secop import SecopDownloader
from .adapters.secop1_verified import (
    Secop1CatalogError,
    Secop1VerifiedCatalog,
    VerifiedSecop1Downloader,
)
from .adapters.socrata import SocrataDocumentSource
from .domain.document import (
    DOCUMENT_DATASET,
    SECOP1_DOCUMENT_DATASET,
    AcquisitionError,
    Document,
    DocumentVersion,
    DownloadSummary,
    SourceDocument,
)
from .ports import BinaryStorage, DocumentDownloader, DocumentInventorySource
from .repositories import SqlDocumentRepository

__all__ = [
    "SECOP1_DOCUMENT_DATASET",
    "AcquisitionError",
    "Document",
    "DocumentService",
    "DocumentVersion",
    "DownloadSummary",
    "Secop1CatalogError",
    "Secop1VerifiedCatalog",
    "SourceDocument",
    "build_document_service",
    "load_secop1_verified_catalog",
]


class ProcessLookup(Protocol):
    def get_process(self, reference: str) -> ProcessReference | None: ...


class DocumentService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        processes: ProcessLookup,
        inventory: DocumentInventorySource,
        downloader: DocumentDownloader,
        storage: BinaryStorage,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        limit_to_synced: bool = False,
    ) -> None:
        self.sessions, self.processes = sessions, processes
        self.inventory, self.downloader, self.storage = inventory, downloader, storage
        self.clock = clock
        self.limit_to_synced = limit_to_synced
        self.active_source_ids: dict[str, set[str]] = {}

    def _resolve_process(self, reference: str) -> ProcessReference:
        process = self.processes.get_process(reference)
        if process is None:
            raise ValueError("Proceso persistido no encontrado.")
        return process

    def _process(self, reference: str) -> ProcessReference:
        process = self._resolve_process(reference)
        if not process.portfolio_id:
            raise ValueError("El proceso no tiene portafolio publicado.")
        return process

    def list_documents(self, reference: str) -> list[Document]:
        process = self._resolve_process(reference)
        if not process.portfolio_id:
            return []
        with self.sessions() as session:
            documents = SqlDocumentRepository(session).list_for(
                process.id, process.portfolio_id or ""
            )
        if self.limit_to_synced:
            selected = self.active_source_ids.get(reference, set())
            return [d for d in documents if d.source.id_documento in selected]
        return documents

    def versions(self, document_id: uuid.UUID) -> list[DocumentVersion]:
        with self.sessions() as session:
            return SqlDocumentRepository(session).versions(document_id)

    def get_document(self, reference: str) -> Document:
        with self.sessions() as session:
            document = SqlDocumentRepository(session).find_document(reference)
        if document is None:
            raise ValueError("Documento registrado no encontrado.")
        return document

    def process_id(self, reference: str) -> uuid.UUID:
        return self._resolve_process(reference).id

    def latest_version(self, document_id: uuid.UUID) -> DocumentVersion | None:
        with self.sessions() as session:
            return SqlDocumentRepository(session).latest_version(document_id)

    def open_version(
        self, version_id: uuid.UUID, max_bytes: int
    ) -> AbstractContextManager[BinaryIO]:
        with self.sessions() as session:
            version = SqlDocumentRepository(session).get_version(version_id)
        if version is None:
            raise ValueError("Versión documental no encontrada.")
        return self.storage.open_verified(
            version.storage_path, version.sha256, version.observed_size, max_bytes
        )

    def sync(self, reference: str, dry_run: bool = False) -> list[SourceDocument]:
        process = self._process(reference)
        portfolio = process.portfolio_id
        if portfolio is None:
            raise ValueError("Portafolio ausente.")
        received = self.inventory.fetch(portfolio)
        unique: dict[tuple[str, str], SourceDocument] = {}
        for source in received:
            if source.portfolio_id != portfolio:
                raise ValueError("Documento de otro portafolio.")
            key = source.dataset_id, source.id_documento
            if key in unique and unique[key] != source:
                raise ValueError("Inventario documental contradictorio.")
            unique[key] = source
        documents = list(unique.values())
        if self.limit_to_synced:
            self.active_source_ids[reference] = {d.id_documento for d in documents}
        if not dry_run:
            with self.sessions.begin() as session:
                repository = SqlDocumentRepository(session)
                for document in documents:
                    repository.sync(process.id, document, self.clock())
        return documents

    def download(self, reference: str, *, only_missing: bool = False) -> DownloadSummary:
        process = self._process(reference)
        portfolio = process.portfolio_id
        if portfolio is None:
            raise ValueError("Portafolio ausente.")
        documents = self.list_documents(reference)
        if only_missing:
            documents = [
                document for document in documents if self.latest_version(document.id) is None
            ]
        available = failed = 0
        for document in documents:
            with self.sessions.begin() as session:
                attempt = SqlDocumentRepository(session).start_attempt(document, self.clock())
            binary, error_code, message = None, None, None
            try:
                binary = self.downloader.download(document.source, self.storage)
            except AcquisitionError as error:
                error_code, message = error.code, str(error)
            except OSError:
                error_code, message = (
                    "storage_error",
                    "No fue posible completar el almacenamiento local.",
                )
            with self.sessions.begin() as session:
                succeeded = SqlDocumentRepository(session).finish(
                    document, attempt, self.clock(), binary, error_code, message
                )
            if not succeeded:
                failed += 1
            else:
                available += 1
        return DownloadSummary(available, failed)


def build_document_inventory_source() -> SocrataDocumentSource:
    """Official inventory adapter, including opt-in contract-key lookup."""
    return SocrataDocumentSource()


def load_secop1_verified_catalog(settings: Settings) -> Secop1VerifiedCatalog:
    """Catálogo local de binarios SECOP I verificados; vacío si no está configurado."""
    return Secop1VerifiedCatalog(settings.secop1_verified_binaries_path)


def build_document_service(
    sessions: sessionmaker[Session],
    settings: Settings,
    *,
    inventory: DocumentInventorySource | None = None,
    retry_once: bool = False,
    limit_to_synced: bool = False,
) -> DocumentService:
    downloader = SecopDownloader(settings.document_timeout_seconds, settings.document_max_bytes)
    if retry_once:
        from .adapters.retry import RetryOnceDownloader

        downloader = RetryOnceDownloader(downloader)  # type: ignore[assignment]
    if settings.eureka_secop1_documents_enabled:
        # SECOP II conserva exactamente su adaptador; SECOP I solo ingiere binarios verificados.
        downloader = DatasetRoutingDownloader(  # type: ignore[assignment]
            {
                DOCUMENT_DATASET: downloader,
                SECOP1_DOCUMENT_DATASET: VerifiedSecop1Downloader(
                    load_secop1_verified_catalog(settings), settings.document_max_bytes
                ),
            }
        )
    return DocumentService(
        sessions,
        build_process_query_service(sessions),
        inventory if inventory is not None else SocrataDocumentSource(),
        downloader,
        LocalBinaryStorage(settings.local_storage_path),
        limit_to_synced=limit_to_synced,
    )


def document_search_scope(process_ids: list[uuid.UUID] | None = None) -> Any:
    """Read-only SQL scope, owned by documents: current available versions only."""
    from .search_queries import scope

    return scope(process_ids)


def search_processes_for_document_versions(
    session: Session, versions: set[uuid.UUID]
) -> set[uuid.UUID]:
    from .search_queries import process_ids_for_versions

    return process_ids_for_versions(session, versions)
