"""Identidad SECOP I única, centrada en la constancia; pura, sin I/O.

La constancia (numConstancia) es la identidad estable de un proceso SECOP I. Los
identificadores del agregador (``licitaciones_info:<perfil>:<idContrato>``) cambian con el
perfil comercial y nunca sustituyen a la constancia.
"""

import hashlib
import re
from urllib.parse import parse_qs, urlsplit

# Formato observado en SECOP I: AA-T-NNNNNNNN (p. ej. 26-13-14824613).
CONSTANCIA_PATTERN = r"[0-9]{2}-[0-9]{1,3}-[0-9]{1,14}"
CONSTANCIA = re.compile(CONSTANCIA_PATTERN)
IDENTITY_PREFIX = "secop1:"
PROCESS_IDENTITY = re.compile(re.escape(IDENTITY_PREFIX) + "(" + CONSTANCIA_PATTERN + ")")
OFFICIAL_HOSTS = frozenset({"contratos.gov.co", "www.contratos.gov.co"})
# Ruta relativa publicada por el inventario del proveedor; es un dato, nunca una URL.
RELATIVE_PATH = re.compile(r"/(?:[A-Za-z0-9_-]+/)+[A-Za-z0-9_-][A-Za-z0-9_.-]*")
DOCUMENT_IDENTITY = re.compile(
    re.escape(IDENTITY_PREFIX) + "(" + CONSTANCIA_PATTERN + "):([0-9a-f]{64})"
)


def valid_constancia(value: object) -> str | None:
    """La constancia exacta o None; nunca normaliza ni completa valores."""
    if isinstance(value, str) and CONSTANCIA.fullmatch(value):
        return value
    return None


def process_identity(constancia: str) -> str:
    if valid_constancia(constancia) is None:
        raise ValueError("Constancia SECOP I inválida.")
    return IDENTITY_PREFIX + constancia


def constancia_from_identity(identity: object) -> str | None:
    match = PROCESS_IDENTITY.fullmatch(identity) if isinstance(identity, str) else None
    return match[1] if match else None


def constancia_from_url(url: object) -> str | None:
    """numConstancia de una ficha pública de contratos.gov.co; otros hosts no cuentan."""
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if (parsed.hostname or "").lower() not in OFFICIAL_HOSTS:
        return None
    values = parse_qs(parsed.query).get("numConstancia", [])
    return valid_constancia(values[0]) if len(values) == 1 else None


def validate_relative_path(path: object, constancia: str) -> str:
    """La ruta debe pertenecer exactamente a la constancia, en directorio y en nombre."""
    if not isinstance(path, str) or len(path) > 512 or not RELATIVE_PATH.fullmatch(path):
        raise ValueError("invalid_relative_path")
    *directories, filename = path.split("/")
    identities = [part for part in directories if CONSTANCIA.fullmatch(part)]
    declared = re.search(r"_PROCESO_([0-9]+-[0-9]+-[0-9]+)_", filename, re.IGNORECASE)
    if identities != [constancia] or (declared and declared[1] != constancia):
        raise ValueError("constancia_mismatch")
    return path


def document_identity(constancia: str, relative_path: str) -> str:
    """Identidad documental determinística: constancia + SHA-256 de la ruta publicada."""
    validate_relative_path(relative_path, constancia)
    digest = hashlib.sha256(relative_path.encode("ascii")).hexdigest()
    return f"{IDENTITY_PREFIX}{constancia}:{digest}"


def document_matches_reference(document_id: str, relative_path: str) -> bool:
    match = DOCUMENT_IDENTITY.fullmatch(document_id)
    if not match:
        return False
    try:
        return document_identity(match[1], relative_path) == document_id
    except (ValueError, UnicodeEncodeError):
        return False
