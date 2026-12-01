"""Freshness of the Licitaciones.info feed for one stored discovery run (offline).

Uses only metadata already stored with the run: its start and the newest publication it
received. No request is made. The reading is based on our own history (see the calendar
config): during business hours the feed is near real time; what is published at night, on
weekends or holidays has appeared the next business morning. The result never states that
the provider failed and never promises when notices will appear.

Levels:

* ``al_dia``: business hours and the newest notice is within the usual delay.
* ``informativo``: the search ran outside business hours; the newest notice is the last
  business afternoon, as usual. Recommend repeating on a business day after 09:00.
* ``advertencia``: the newest notice is older than the last business moment by more than the
  configured abnormal delay; the source may be pending an update.
* ``sin_datos``: the run stored no dated notice.
"""

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

from licitaciones_freshness import BOGOTA

DEFAULT_CALENDAR = (
    Path(__file__).resolve().parents[1] / "config" / "eureka_nacional_business_calendar.v1.json"
)
DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def load_calendar(path=DEFAULT_CALENDAR):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        "days": set(data["business_days"]),
        "start": time.fromisoformat(data["business_start"]),
        "end": time.fromisoformat(data["business_end"]),
        "abnormal": float(data["abnormal_delay_hours"]),
        "holidays": {date.fromisoformat(d) for d in data["holidays"]},
        "version": data["version"],
    }


def _parse(value):
    moment = datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.replace(tzinfo=BOGOTA)


def _business_day(day, calendar):
    return day.weekday() in calendar["days"] and day not in calendar["holidays"]


def in_business_hours(moment, calendar):
    local = moment.astimezone(BOGOTA)
    return (
        _business_day(local.date(), calendar)
        and calendar["start"] <= local.time() <= calendar["end"]
    )


def last_business_moment(moment, calendar):
    """The moment itself in business hours, otherwise the end of the last business day."""
    local = moment.astimezone(BOGOTA)
    if in_business_hours(local, calendar):
        return local
    day = local.date()
    if not (_business_day(day, calendar) and local.time() > calendar["end"]):
        day -= timedelta(days=1)
        while not _business_day(day, calendar):
            day -= timedelta(days=1)
    return datetime.combine(day, calendar["end"], tzinfo=BOGOTA)


def hours(value):
    return f"{value:.1f}".replace(".", ",")


def describe(moment):
    local = moment.astimezone(BOGOTA)
    return f"{DAYS[local.weekday()]} {local:%d-%m-%Y %H:%M}"


def assess(newest_published, started_at, calendar=None):
    calendar = calendar or load_calendar()
    if not newest_published or not started_at:
        return {"level": "sin_datos", "message": "La corrida no guardó avisos con fecha."}
    newest, start = _parse(newest_published), _parse(started_at)
    reference = last_business_moment(start, calendar)
    age = max(0.0, (start - newest).total_seconds() / 3600)
    delay = max(0.0, (reference - newest).total_seconds() / 3600)
    business = in_business_hours(start, calendar)
    facts = (
        f"El aviso más reciente recibido es del {describe(newest)}, "
        f"{hours(age)} h antes del inicio de la búsqueda ({describe(start)})."
    )
    recommendation = (
        " Según nuestro historial, conviene repetir la búsqueda un día hábil después de las "
        f"{calendar['start']:%H:%M} (recomendación basada en el historial, no una garantía)."
    )
    if delay > calendar["abnormal"]:
        level = "advertencia"
        message = (
            f"{facts} Es {hours(delay)} h anterior a la última franja hábil "
            f"({describe(reference)}), más que el atraso habitual."
            " La fuente podría estar pendiente de actualización;"
            " esto no indica por sí solo una falla del proveedor." + recommendation
        )
    elif not business:
        level = "informativo"
        message = (
            f"{facts} La búsqueda se hizo fuera del horario hábil. En nuestro historial, lo "
            "publicado de noche, en fines de semana o festivos ha aparecido el siguiente día "
            "hábil, así que esta búsqueda pudo no ver publicaciones recientes." + recommendation
        )
    else:
        level, message = "al_dia", f"{facts} Atraso dentro de lo habitual en horario hábil."
    return {
        "level": level,
        "message": message,
        "newest_published": newest.isoformat(timespec="minutes"),
        "started_at": start.isoformat(timespec="minutes"),
        "age_hours": round(age, 1),
        "delay_vs_business_hours": round(delay, 1),
        "reference_business_moment": reference.isoformat(timespec="minutes"),
        "business_hours": business,
        "calendar": calendar["version"],
        "requests": 0,
    }
