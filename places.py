"""Orte-Übersicht: alle Orte mit ihren Ereignissen, ähnliche Schreibweisen und Umbenennen."""
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from checks import UNKNOWN, date_range
from gedcom import GedcomDocument, GedcomLine

PERSON_EVENTS = {
    "BIRT": "Geburt", "CHR": "Taufe", "BAPM": "Taufe", "CONF": "Konfirmation", "FCOM": "Kommunion",
    "DEAT": "Tod", "BURI": "Begräbnis", "CREM": "Einäscherung", "RESI": "Wohnort", "EMIG": "Auswanderung",
    "IMMI": "Einwanderung", "NATU": "Einbürgerung", "CENS": "Volkszählung", "OCCU": "Beruf", "EDUC": "Ausbildung",
    "GRAD": "Abschluss", "RETI": "Ruhestand", "EVEN": "Ereignis",
}
FAMILY_EVENTS = {
    "ENGA": "Verlobung", "MARB": "Aufgebot", "MARR": "Heirat", "MARC": "Ehevertrag", "DIV": "Scheidung",
    "RESI": "Wohnort", "EVEN": "Ereignis",
}
# Füllwörter in Ortsnamen, die beim Vergleich wegfallen: "Frankfurt a. M." und "Frankfurt am Main"
FILLERS = {"a", "am", "an", "der", "die", "dem", "den", "i", "im", "in", "b", "bei", "ob", "o", "v", "vor", "d", "und"}
TYPO_RATIO = 0.88


@dataclass
class PlaceEvent:
    kind: str
    date: str
    year: float | None
    label: str
    ref: str


@dataclass
class Place:
    name: str
    events: list[PlaceEvent] = field(default_factory=list)

    @property
    def years(self) -> tuple[int, int] | None:
        known = [event.year for event in self.events if event.year is not None]
        return (int(min(known)), int(max(known))) if known else None

    @property
    def period(self) -> str:
        years = self.years
        if not years:
            return ""
        return str(years[0]) if years[0] == years[1] else f"{years[0]}–{years[1]}"


def _year(text: str) -> float | None:
    found = date_range(text) if text else None
    if not found or found == UNKNOWN:
        return None
    if found[0] == UNKNOWN[0]:
        return found[1]
    if found[1] == UNKNOWN[1]:
        return found[0]
    return (found[0] + found[1]) / 2


def _value(record: GedcomLine | None, tag: str) -> str:
    line = record.first(tag) if record else None
    return line.value.strip() if line else ""


def collect_places(document: GedcomDocument) -> list[Place]:
    """Alle Orte aus Personen- und Familienereignissen, jedes Ereignis nach Jahr sortiert."""
    places: dict[str, Place] = {}
    names = {person.xref: person.given_first_name for person in document.persons}

    def add(event: GedcomLine, kind: str, label: str, ref: str):
        line = event.first("PLAC")
        place = line.value.strip() if line else ""
        if not place:
            return
        date = _value(event, "DATE")
        if event.tag == "EVEN" and _value(event, "TYPE"):
            kind = _value(event, "TYPE")
        entry = places.setdefault(place, Place(place))
        entry.events.append(PlaceEvent(kind, date, _year(date), label, ref))

    for person in document.persons:
        for event in person.record.children:
            if event.tag in PERSON_EVENTS:
                add(event, PERSON_EVENTS[event.tag], names[person.xref], person.xref)
    for family in document.families:
        partners = [ref for ref in family.refs("HUSB") + family.refs("WIFE") if ref in names]
        if not partners:
            continue
        label = " ∞ ".join(names[ref] for ref in partners)
        for event in family.record.children:
            if event.tag in FAMILY_EVENTS:
                add(event, FAMILY_EVENTS[event.tag], label, partners[0])
    for place in places.values():
        place.events.sort(key=lambda event: (event.year is None, event.year or 0, event.kind, event.label.casefold()))
    return list(places.values())


def sort_places(places: list[Place], by: str) -> list[Place]:
    """by: "count" (häufigste zuerst), "name" oder "period" (früheste zuerst, ohne Jahr am Ende)."""
    if by == "name":
        return sorted(places, key=lambda place: _fold(place.name))
    if by == "period":
        return sorted(places, key=lambda place: (place.years is None, place.years or (0, 0), _fold(place.name)))
    return sorted(places, key=lambda place: (-len(place.events), _fold(place.name)))


def _fold(text: str) -> str:
    text = text.casefold().replace("ß", "ss")
    for umlaut, plain in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        text = text.replace(umlaut, plain)
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))


def _parts(name: str) -> tuple[list[str], str]:
    """Wörter des ersten Teils (ohne Füllwörter) und der Rest nach dem ersten Komma."""
    first, _comma, rest = name.partition(",")
    words = [word for word in re.split(r"[\s./()\-]+", _fold(first)) if word and word not in FILLERS]
    rest = ",".join(part.strip() for part in _fold(rest).split(",") if part.strip())
    return words, rest


def _words_match(short: list[str], long: list[str]) -> bool:
    """Die Wörter stimmen der Reihe nach überein, eines darf die Abkürzung des anderen sein ("m" und "main")."""
    return all(word.startswith(other) or other.startswith(word) for word, other in zip(short, long))


def similar(name: str, others: list[str]) -> list[str]:
    """Andere Schreibweisen, die wahrscheinlich denselben Ort meinen: Abkürzungen, fehlende Zusätze, Tippfehler."""
    words, rest = _parts(name)
    if not words:
        return []
    found = []
    for other in others:
        if other == name:
            continue
        other_words, other_rest = _parts(other)
        if not other_words or (rest and other_rest and rest != other_rest):
            continue
        short, long = sorted((words, other_words), key=len)
        if words == other_words or (other_words[0] == words[0] and _words_match(short, long)):
            found.append(other)
            continue
        joined, other_joined = " ".join(words), " ".join(other_words)
        if (abs(len(joined) - len(other_joined)) <= 2 and joined[0] == other_joined[0]
                and SequenceMatcher(None, joined, other_joined).ratio() >= TYPO_RATIO):
            found.append(other)
    return found


def rename_place(document: GedcomDocument, old_names: list[str], new_name: str) -> int:
    """Setzt jede Ortsangabe (PLAC), die einem der alten Namen entspricht, auf den neuen; Anzahl der Änderungen."""
    new_name = new_name.strip()
    if not new_name:
        raise ValueError("Der neue Ortsname darf nicht leer sein.")
    old = {name.strip() for name in old_names}
    changed = 0

    def walk(line: GedcomLine):
        nonlocal changed
        for child in line.children:
            if child.tag == "PLAC" and child.value.strip() in old and child.value != new_name:
                child.value = new_name
                changed += 1
            walk(child)

    for record in document.records:
        walk(record)
    return changed
