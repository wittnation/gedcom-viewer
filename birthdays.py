"""Geburtstage aus GEDCOM-Daten: Datum lesen, sortieren und Alter beschreiben."""
import re
from dataclasses import dataclass
from datetime import date

from gedcom import GedcomDocument, Person

MONTHS = (
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)
MONTH_NUMBERS = {
    name: number
    for number, names in enumerate(
        ("JAN", "FEB", "MAR MÄR MRZ", "APR", "MAY MAI", "JUN", "JUL", "AUG", "SEP", "OCT OKT", "NOV", "DEC DEZ"),
        start=1,
    )
    for name in names.split()
}
DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
GEDCOM_DATE = re.compile(
    r"^(?:@#D(?:GREGORIAN|JULIAN)@\s*)?(\d{1,2})\.?\s+([A-ZÄ]{3})[A-ZÄ]*\.?(?:\s+(\d{3,4})(?:/\d{2})?)?$",
    re.IGNORECASE,
)
NUMERIC_DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{3,4})?$")
# Ab diesem Alter gilt eine Person auch ohne Sterbeeintrag als verstorben (angezeigt: „verstorben“).
MAX_AGE = 110


def parse_exact_date(text: str) -> tuple[int, int, int | None] | None:
    """Liefert (Monat, Tag, Jahr) oder None, wenn Tag oder Monat fehlen oder ungenau sind."""
    text = text.strip()
    match = GEDCOM_DATE.match(text)
    if match:
        day, month = int(match.group(1)), MONTH_NUMBERS.get(match.group(2).upper(), 0)
    else:
        match = NUMERIC_DATE.match(text)
        if not match:
            return None
        day, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12 or not 1 <= day <= DAYS_IN_MONTH[month - 1]:
        return None
    return month, day, int(match.group(3)) if match.group(3) else None


@dataclass
class Birthday:
    person: Person
    month: int
    day: int
    year: int | None
    deceased: bool
    is_today: bool
    age_text: str


def collect_birthdays(
    document: GedcomDocument,
    today: date,
    include_deceased: bool = True,
) -> tuple[list[Birthday], int]:
    """Liefert die nach Monat und Tag sortierten Geburtstage und die Zahl der Personen ohne genaues Datum."""
    birthdays = []
    undated = 0
    for person in document.persons:
        parsed = parse_exact_date(person.event_value("BIRT", "DATE"))
        recorded_death = any(person.record.first(tag) for tag in ("DEAT", "BURI", "CREM"))
        year = parsed[2] if parsed else _single_year(person.event_value("BIRT", "DATE"))
        presumed_dead = not recorded_death and year is not None and today.year - year >= MAX_AGE
        if not include_deceased and (recorded_death or presumed_dead):
            continue
        if parsed is None:
            undated += 1
            continue
        month, day, year = parsed
        if recorded_death:
            death_year = _single_year(person.event_value("DEAT", "DATE"))
            age_text = f"† {death_year}" if death_year else "†"
        elif presumed_dead:
            age_text = "verstorben"
        else:
            age_text = _age_text(month, day, year, today)
        birthdays.append(Birthday(
            person, month, day, year, recorded_death or presumed_dead,
            (month, day) == (today.month, today.day), age_text,
        ))
    birthdays.sort(key=lambda item: (item.month, item.day, item.year or 0, item.person.sort_key))
    return birthdays, undated


def _single_year(text: str) -> int | None:
    years = re.findall(r"(?<!\d)\d{4}(?!\d)", text)
    return int(years[0]) if len(years) == 1 else None


def _age_text(month: int, day: int, year: int | None, today: date) -> str:
    if year is None or year >= today.year:
        return ""
    age = today.year - year
    if (month, day) == (today.month, today.day):
        return f"wird heute {age}"
    return f"{'wurde' if (month, day) < (today.month, today.day) else 'wird'} {age}"
