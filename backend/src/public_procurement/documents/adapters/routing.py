"""Despacho de adquisición por dataset documental; cada fuente conserva su adaptador."""

from collections.abc import Mapping

from ..domain.document import AcquisitionError, SourceDocument, StoredBinary
from ..ports import BinaryStorage, DocumentDownloader


class DatasetRoutingDownloader:
    def __init__(self, routes: Mapping[str, DocumentDownloader]) -> None:
        self.routes = dict(routes)

    def download(self, source: SourceDocument, storage: BinaryStorage) -> StoredBinary:
        route = self.routes.get(source.dataset_id)
        if route is None:
            raise AcquisitionError(
                "unsupported_source", "No hay adaptador de adquisición para este dataset."
            )
        return route.download(source, storage)
