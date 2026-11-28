"""Register and list the operator's human reviews of EN-01 processes (offline).

The registry ``eureka_nacional_human_reviews.v1.json`` stays the single source of truth and
keeps its v1 shape (``identifiers``, ``observation``, ``system_verified``…). Each review is
appended, never edited: a later conclusion that contradicts an earlier one requires
``--supersede`` and records which review it replaces, so the history is preserved.

A review never changes the classifier's formal status, the finding category or MPNE weights.

Examples::

    eureka_nacional_reviews.py add CO1.NTC.11292238 --experience no_requirement \
        --commercial interesting --note "Invitación p. 2: no se exige experiencia."
    eureka_nacional_reviews.py list CO1.NTC.11292238
"""

import argparse
import hashlib
import json
import os
import re
from datetime import date, datetime
from pathlib import Path

from eureka_nacional_findings import HUMAN_REVIEWS_FILE
from licitaciones_freshness import BOGOTA

EXPERIENCE = {
    "no_requirement": "no_experience_requirement_found",
    "requirement": "experience_requirement_found",
    "undetermined": "undetermined",
}
COMMERCIAL = {"interesting", "not_interesting", "pending"}
IDENTITY = re.compile(r"^(?:CO1\.NTC\.\d+|secop1:\d{2}-\d{1,2}-\d{4,12})$")
# Provider references embed the subscriber profile; they never belong in the registry.
PROVIDER_REFERENCE = re.compile(r"licitaciones_info:|perfiles=", re.I)


class ReviewError(ValueError):
    pass


def load_registry(path=HUMAN_REVIEWS_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_registry(registry, path=HUMAN_REVIEWS_FILE):
    path = Path(path)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def identifiers_for(identity):
    identity = identity.strip()
    if re.fullmatch(r"\d{2}-\d{1,2}-\d{4,12}", identity):
        identity = f"secop1:{identity}"
    if not IDENTITY.fullmatch(identity):
        raise ReviewError("Identidad SECOP invalida (CO1.NTC.… o secop1:NN-NN-NNNN…).")
    keys = [identity]
    if identity.startswith("secop1:"):
        keys.append(identity.removeprefix("secop1:"))
    return keys


def known_identity(root, keys):
    """The process must exist in some stored run (typos never create orphan reviews)."""
    for path in Path(root).glob("en01-*/processes.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        processes = data.get("processes", []) if isinstance(data, dict) else data
        if any(p.get("source_identity") == keys[0] for p in processes if isinstance(p, dict)):
            return True
    return False


def _same_process(review, keys):
    return bool(set(keys) & set(map(str, review.get("identifiers", []))))


def active_reviews(registry, keys):
    reviews = [r for r in registry["reviews"] if _same_process(r, keys)]
    superseded = {s for r in reviews for s in r.get("supersedes", [])}
    return [r for r in reviews if r.get("review_id") not in superseded]


def review_id(entry):
    core = {k: entry.get(k) for k in sorted(entry) if k not in ("review_id", "recorded_at")}
    return hashlib.sha256(
        json.dumps(core, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]


def add_review(
    registry,
    identity,
    *,
    experience=None,
    commercial=None,
    note="",
    evidence=(),
    documents=(),
    reviewed_on=None,
    reviewer="titular EN-01",
    supersede=False,
    forbidden=(),
    now=None,
):
    """Append one review; refuse contradictions without ``supersede`` and exact repeats."""
    ensure_legacy_ids(registry)
    keys = identifiers_for(identity)
    if experience is None and commercial is None:
        raise ReviewError("Indique al menos --experience o --commercial.")
    if experience is not None and experience not in EXPERIENCE:
        raise ReviewError(f"Conclusion de experiencia invalida: {experience}")
    if commercial is not None and commercial not in COMMERCIAL:
        raise ReviewError(f"Valoracion comercial invalida: {commercial}")
    reviewed_on = reviewed_on or (now or datetime.now(BOGOTA)).date().isoformat()
    try:
        date.fromisoformat(reviewed_on)
    except ValueError as error:
        raise ReviewError("Fecha de revision invalida (AAAA-MM-DD).") from error
    texts = [note, reviewer, *evidence, *documents]
    if any(PROVIDER_REFERENCE.search(t or "") for t in texts) or any(
        value and value in (t or "") for value in forbidden for t in texts
    ):
        raise ReviewError(
            "El texto contiene referencias del proveedor o del perfil; no se registra."
        )
    observation = EXPERIENCE.get(experience) if experience else None
    previous = active_reviews(registry, keys)
    conflicts = [
        r
        for r in previous
        if (observation and r.get("observation") and r["observation"] != observation)
        or (
            commercial
            and r.get("commercial_assessment")
            and r["commercial_assessment"] != commercial
        )
    ]
    if conflicts and not supersede:
        raise ReviewError(
            "Ya hay una revision distinta para este proceso; use --supersede para reemplazarla "
            "(la anterior queda en el historial)."
        )
    entry = {
        "identifiers": keys,
        "recorded_on": reviewed_on,
        "recorded_at": (now or datetime.now(BOGOTA)).isoformat(timespec="seconds"),
        "reviewer": reviewer,
        "observation": observation,
        "commercial_assessment": commercial,
        "documents_reviewed": list(documents),
        "evidence": list(evidence),
        "note": note,
        "source": "eureka_nacional_reviews.py",
        "supersedes": [r["review_id"] for r in conflicts],
        "system_verified": False,
    }
    entry["review_id"] = review_id(entry)
    duplicate = next(
        (
            r
            for r in previous
            if r.get("observation") == observation
            and r.get("commercial_assessment") == commercial
            and r.get("note", "") == note
            and list(r.get("evidence", [])) == list(evidence)
        ),
        None,
    )
    if duplicate is not None:
        raise ReviewError("La misma revision ya esta registrada; no se duplica.")
    registry["reviews"].append(entry)
    return entry


def ensure_legacy_ids(registry):
    """Give earlier reviews a stable id so they can be superseded (compatible migration)."""
    for index, review in enumerate(registry["reviews"]):
        review.setdefault("review_id", f"legacy:{index}")
    return registry


def format_review(review):
    return " | ".join(
        str(part)
        for part in (
            review.get("review_id"),
            review.get("recorded_on"),
            review.get("observation") or "—",
            review.get("commercial_assessment") or "—",
            (review.get("note") or "")[:120],
        )
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--file", type=Path, default=HUMAN_REVIEWS_FILE, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="Registrar una revision humana.")
    add.add_argument("identity", help="CO1.NTC.… o secop1:NN-NN-NNNN (o la constancia).")
    add.add_argument("--experience", choices=sorted(EXPERIENCE))
    add.add_argument("--commercial", choices=sorted(COMMERCIAL))
    add.add_argument("--note", default="")
    add.add_argument("--evidence", action="append", default=[], help="Repetible.")
    add.add_argument("--document", action="append", default=[], help="Documento revisado.")
    add.add_argument("--date", help="Fecha de la revision (AAAA-MM-DD); por defecto, hoy.")
    add.add_argument("--reviewer", default="titular EN-01")
    add.add_argument("--supersede", action="store_true", help="Reemplazar una revision distinta.")
    add.add_argument(
        "--allow-unknown",
        action="store_true",
        help="Registrar aunque el proceso no figure en las corridas locales.",
    )
    show = sub.add_parser("list", help="Listar revisiones (todas o de un proceso).")
    show.add_argument("identity", nargs="?")
    args = parser.parse_args(argv)
    try:
        registry = ensure_legacy_ids(load_registry(args.file))
        if args.command == "list":
            keys = identifiers_for(args.identity) if args.identity else None
            for review in registry["reviews"]:
                if keys is None or _same_process(review, keys):
                    print(f"{review['identifiers'][0]} | {format_review(review)}")
            return 0
        import eureka_nacional_en01 as runner

        if not args.allow_unknown and not known_identity(
            runner.OUTPUT_ROOT, identifiers_for(args.identity)
        ):
            raise ReviewError("El proceso no figura en las corridas locales (use --allow-unknown).")
        forbidden = []
        try:
            from public_procurement.licitaciones_cdp.configuration import resolve_profile_id

            forbidden.append(resolve_profile_id(None))
        except Exception:  # noqa: S110 - sin perfil configurado es valido offline
            pass
        entry = add_review(
            registry,
            args.identity,
            experience=args.experience,
            commercial=args.commercial,
            note=args.note,
            evidence=args.evidence,
            documents=args.document,
            reviewed_on=args.date,
            reviewer=args.reviewer,
            supersede=args.supersede,
            forbidden=forbidden,
        )
        save_registry(registry, args.file)
        print(f"Registrada: {format_review(entry)}")
        if entry["supersedes"]:
            print(f"Reemplaza (queda en el historial): {', '.join(entry['supersedes'])}")
        return 0
    except ReviewError as error:
        print(f"EN-01 revisiones: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
