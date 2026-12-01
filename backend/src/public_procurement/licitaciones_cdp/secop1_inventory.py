"""Inventario SECOP I publicado por Licitaciones.info: referencias normalizadas, sin descargas.

El proveedor no publica URL para SECOP I: publica una ruta relativa dentro de un control
``window.openDocumentoSecop1("<ruta>")``. Esa ruta se conserva como referencia de adquisición
(dato verificable), nunca se convierte en URL ni se usa aquí para pedir binarios.
Sin clasificador de experiencia ni reglas comerciales: solo contrato de datos.
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from public_procurement.shared import secop1

DOCUMENT_ENDPOINT = "/cliente/contratos/obtener-documentos-proceso"
MAX_PAGES = 10
HEADERS = ["nombre", "tipo", "tamano", "fecha publicacion del documento", "documento"]
OPENER = re.compile(r"""^\s*window\.openDocumentoSecop1\(\s*"([^"\\<>]{1,512})"\s*\)\s*;?\s*$""")
EXTENSION_ICON = re.compile(r"/img/extensiones/([a-z0-9]{1,8})\.svg")
DISPLAYED_SIZE = re.compile(r"^\s*([0-9]{1,6}(?:[.,][0-9]{1,3})?)\s*(KB|MB|GB|B)\s*$", re.I)


class Secop1InventoryError(ValueError):
    """Contrato del proveedor desconocido: nunca se interpreta como inventario vacío."""


@dataclass(frozen=True)
class Secop1DocumentReference:
    document_id: str
    constancia: str
    original_name: str
    extension: str
    relative_path: str
    displayed_size: str
    displayed_size_bytes: int | None


@dataclass(frozen=True)
class Secop1Inventory:
    documents: list[Secop1DocumentReference]
    issues: list[dict[str, Any]]
    declared_count: int | None


def _plain(text: str) -> str:
    folded = unicodedata.normalize("NFD", text)
    return "".join(c for c in folded if unicodedata.category(c) != "Mn").casefold().strip()


class _Cell(HTMLParser):
    def __init__(self, markup: str) -> None:
        super().__init__(convert_charrefs=True)
        self.onclicks: list[str] = []
        self.images: list[str] = []
        self.text: list[str] = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "a":
            self.onclicks.append(values.get("onclick") or "")
        elif tag == "img":
            self.images.append(values.get("src") or "")

    def handle_data(self, data: str) -> None:
        self.text.append(data)


def displayed_size_bytes(markup: str) -> int | None:
    """Tamaño mostrado por el proveedor (unidades binarias); evidencia, no validación."""
    match = DISPLAYED_SIZE.match("".join(_Cell(markup).text))
    if not match:
        return None
    factor = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3}[match[2].lower()]
    return round(float(match[1].replace(",", ".")) * factor)


def _reference(row: list[str], constancia: str) -> Secop1DocumentReference:
    link, icon = _Cell(row[4]), _Cell(row[1])
    opener = OPENER.match(link.onclicks[0]) if len(link.onclicks) == 1 else None
    extension = EXTENSION_ICON.fullmatch(icon.images[0]) if len(icon.images) == 1 else None
    if not opener or not extension:
        raise ValueError("ambiguous_document_control")
    name = "".join(_Cell(row[0]).text).strip()
    if not name or len(name) > 250 or not name.isprintable():
        raise ValueError("invalid_document_metadata")
    path = secop1.validate_relative_path(opener[1], constancia)
    if not path.lower().endswith("." + extension[1]):
        raise ValueError("format_mismatch")
    shown = "".join(_Cell(row[2]).text).strip()[:20]
    return Secop1DocumentReference(
        document_id=secop1.document_identity(constancia, path),
        constancia=constancia,
        original_name=name,
        extension=extension[1],
        relative_path=path,
        displayed_size=shown,
        displayed_size_bytes=displayed_size_bytes(row[2]),
    )


def parse_page(body: Any, constancia: str) -> Secop1Inventory:
    if secop1.valid_constancia(constancia) is None:
        raise Secop1InventoryError("Constancia SECOP I inválida.")
    if not isinstance(body, dict) or body.get("status") != 1:
        raise Secop1InventoryError("Estado documental SECOP I desconocido.")
    declared = body.get("cantidad")
    declared_count = declared if type(declared) is int and declared >= 0 else None
    table = body.get("documentos")
    if table == []:
        return Secop1Inventory([], [], declared_count)
    if not isinstance(table, dict):
        raise Secop1InventoryError("Contrato de tabla documental SECOP I desconocido.")
    headers = table.get("encabezados")
    if (
        not isinstance(headers, list)
        or [_plain(h) if isinstance(h, str) else None for h in headers] != HEADERS
    ):
        raise Secop1InventoryError("Contrato de tabla documental SECOP I desconocido.")
    rows = table.get("campos")
    if not isinstance(rows, list):
        raise Secop1InventoryError("Filas documentales SECOP I desconocidas.")
    documents, issues = [], []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, list) or len(row) != 5 or not all(isinstance(c, str) for c in row):
            issues.append({"row": index, "code": "invalid_row"})
            continue
        try:
            documents.append(_reference(row, constancia))
        except ValueError as error:
            issues.append({"row": index, "code": str(error)})
    return Secop1Inventory(documents, issues, declared_count)


def fetch_inventory(
    post: Callable[[str, dict[str, Any]], Any],
    *,
    id_contrato: int,
    id_fuente_contract: int,
    constancia: str,
) -> Secop1Inventory:
    """Inventario completo o error; SECOP I declara idUltimaFase nulo de forma explícita."""
    if secop1.valid_constancia(constancia) is None:
        raise Secop1InventoryError("Constancia SECOP I inválida.")
    documents: dict[str, Secop1DocumentReference] = {}
    issues: list[dict[str, Any]] = []
    signatures: set[tuple[str, ...]] = set()
    declared_count: int | None = None
    payload = {"idContrato": id_contrato, "id_fuente_contract": id_fuente_contract}
    for page in range(1, MAX_PAGES + 1):
        parsed = parse_page(
            post(DOCUMENT_ENDPOINT, {**payload, "idUltimaFase": None, "page": page}), constancia
        )
        declared_count = (
            parsed.declared_count if parsed.declared_count is not None else (declared_count)
        )
        issues.extend({**issue, "page": page} for issue in parsed.issues)
        if not parsed.documents and not parsed.issues:
            return Secop1Inventory(list(documents.values()), issues, declared_count)
        signature = tuple(d.document_id for d in parsed.documents)
        if signature in signatures:
            raise Secop1InventoryError("Página documental SECOP I repetida; inventario incompleto.")
        signatures.add(signature)
        for document in parsed.documents:
            known = documents.get(document.document_id)
            if known is not None and known != document:
                raise Secop1InventoryError("Inventario SECOP I contradictorio.")
            documents[document.document_id] = document
        if declared_count is not None and len(documents) + len(issues) >= declared_count:
            return Secop1Inventory(list(documents.values()), issues, declared_count)
    raise Secop1InventoryError("Límite de diez páginas; inventario SECOP I incompleto.")
