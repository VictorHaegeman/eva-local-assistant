"""Date et heure actuelles injectées dans chaque prompt.

Sans ça, Eva ne sait pas quel jour on est (elle répondait mal à « quel jour est-on »)
et ne peut pas raisonner sur « demain », « cette semaine », les délais, etc.
"""

from datetime import datetime, tzinfo

JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = (
    "janvier",
    "fevrier",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "aout",
    "septembre",
    "octobre",
    "novembre",
    "decembre",
)


def _paris_tz() -> tzinfo | None:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Europe/Paris")
    except Exception:  # noqa: BLE001 - Windows sans tzdata: on prend l'heure locale du PC.
        return None


def now_paris() -> datetime:
    tz = _paris_tz()
    return datetime.now(tz) if tz else datetime.now().astimezone()


def format_french_datetime(moment: datetime) -> str:
    jour = JOURS[moment.weekday()]
    mois = MOIS[moment.month - 1]
    return f"{jour} {moment.day} {mois} {moment.year}, {moment.hour:02d}h{moment.minute:02d}"


def build_time_context(moment: datetime | None = None) -> str:
    moment = moment or now_paris()
    iso_week = moment.isocalendar().week
    return (
        f"Date et heure actuelles (heure de Paris): {format_french_datetime(moment)} "
        f"(semaine {iso_week}, date ISO {moment.date().isoformat()}). "
        "Utilise cette date pour tout ce qui touche au temps (aujourd'hui, demain, delais, age d'une info)."
    )
