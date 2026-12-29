"""Datenprüfung: findet Widersprüche, mögliche Doppelte und fehlende Angaben."""
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from birthdays import DAYS_IN_MONTH, MAX_AGE, MONTH_NUMBERS
from gedcom import GedcomDocument, marriage_families
from relationship import RelationshipFinder

CONFLICT, DUPLICATE, MISSING = "Widersprüche", "Mögliche Doppelte", "Fehlende Angaben"
CATEGORIES = (CONFLICT, DUPLICATE, MISSING)
MIN_PARENT_AGE = 14
MAX_MOTHER_AGE = 55
MAX_FATHER_AGE = 80
ABOUT_YEARS = 5
TWIN_DAYS = 2  # Zwillinge können an aufeinanderfolgenden Tagen geboren sein
MIN_SIBLING_GAP = 0.5  # zwei Geburten derselben Mutter liegen mindestens ein halbes Jahr auseinander
BAPTISMS = (("CHR", "Taufe"), ("BAPM", "Taufe"))
BURIALS = (("BURI", "Beerdigung"), ("CREM", "Einäscherung"))

SINGLE_DATE = re.compile(
    r"^(?:(?:(\d{1,2})\.?\s+)?([A-ZÄ]{3})[A-ZÄ]*\.?\s+)?(\d{3,4})(?:/(\d{2}))?$", re.IGNORECASE
)
NUMERIC_DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{3,4})$")
DAY_WITHOUT_YEAR = re.compile(r"^\d{1,2}\.?\s+([A-ZÄ]{3})[A-ZÄ]*\.?$", re.IGNORECASE)
Range = tuple[float, float]
UNKNOWN: Range = (float("-inf"), float("inf"))


@dataclass
class Issue:
    category: str
    xref: str
    name: str
    text: str


def _moment(year: int, month: int, day: int) -> float:
    return year + (month - 1) / 12 + (day - 1) / 372


def _single_range(text: str) -> Range | None:
    match = NUMERIC_DATE.match(text)
    if match:
        day, month, year = (int(part) for part in match.groups())
        dual = None
    else:
        match = SINGLE_DATE.match(text)
        if not match:
            return None
        day = int(match.group(1)) if match.group(1) else None
        month = MONTH_NUMBERS.get(match.group(2).upper(), 0) if match.group(2) else None
        year, dual = int(match.group(3)), match.group(4)
    if month is not None and not 1 <= month <= 12:
        return None
    if day is not None and not 1 <= day <= DAYS_IN_MONTH[month - 1]:
        return None
    last_year = year + 1 if dual else year
    last_month = month or 12
    return (
        _moment(year, month or 1, day or 1),
        _moment(last_year, last_month, day or DAYS_IN_MONTH[last_month - 1]),
    )


def date_range(text: str) -> Range | None:
    """Frühester und spätester Zeitpunkt als Jahreszahl; None, wenn das Datum nicht lesbar ist."""
    text = re.sub(r"@#D[A-Z ]+@\s*", "", text.strip(), flags=re.IGNORECASE)
    text = re.sub(r"\s*\([^)]*\)$", "", text).strip()
    if not text or DAY_WITHOUT_YEAR.match(text) or re.search(r"\bB\.?\s?C\.?$", text, re.IGNORECASE):
        return UNKNOWN
    upper = text.upper()
    for first, second in (("BET ", " AND "), ("FROM ", " TO ")):
        if upper.startswith(first) and second in upper:
            split = upper.index(second)
            start = _single_range(text[len(first):split].strip())
            end = _single_range(text[split + len(second):].strip())
            return (start[0], end[1]) if start and end else None
    word, _space, rest = text.partition(" ")
    word = word.upper().rstrip(".")
    if word in ("ABT", "CAL", "EST", "UM", "CA"):
        middle = _single_range(rest.strip())
        return (middle[0] - ABOUT_YEARS, middle[1] + ABOUT_YEARS) if middle else None
    if word in ("BEF", "TO", "VOR"):
        end = _single_range(rest.strip())
        return (UNKNOWN[0], end[1]) if end else None
    if word in ("AFT", "FROM", "NACH"):
        start = _single_range(rest.strip())
        return (start[0], UNKNOWN[1]) if start else None
    if word == "INT":
        return _single_range(rest.strip())
    return _single_range(text)


def check_document(document: GedcomDocument, today: date) -> list[Issue]:
    """Meldet Widersprüche nur, wenn sie auch bei ungenauen Daten sicher sind."""
    finder = RelationshipFinder(document)
    people = finder.people
    now = _moment(today.year, today.month, today.day)
    issues: list[Issue] = []

    def name(ref):
        return people[ref].given_first_name

    def add(category, ref, text):
        issues.append(Issue(category, ref, people[ref].name, text))

    births, deaths = {}, {}
    for ref, person in people.items():
        for event, label, ranges in (("BIRT", "Geburtsdatum", births), ("DEAT", "Sterbedatum", deaths)):
            text = person.event_value(event, "DATE")
            found = date_range(text)
            ranges[ref] = found or UNKNOWN
            if found is None:
                add(CONFLICT, ref, f"{label} ist nicht lesbar: „{text}“")
            elif found[0] > now:
                add(CONFLICT, ref, f"{label} liegt in der Zukunft: {text}")
        birth, death = births[ref], deaths[ref]
        if death[1] < birth[0]:
            add(CONFLICT, ref, f"Tod ({person.event_value('DEAT', 'DATE')}) liegt vor der Geburt ({person.event_value('BIRT', 'DATE')})")
        elif death[0] - birth[1] > MAX_AGE:
            add(CONFLICT, ref, f"Wäre über {MAX_AGE} Jahre alt geworden ({person.event_value('BIRT', 'DATE')} bis {person.event_value('DEAT', 'DATE')})")

        for events, before, tag_before, label in ((BAPTISMS, birth, "BIRT", "der Geburt"),
                                                  (BURIALS, death, "DEAT", "dem Tod"),
                                                  (BURIALS, birth, "BIRT", "der Geburt")):
            for tag, event in events:
                text = person.event_value(tag, "DATE")
                found = date_range(text) if text else None
                if found and found[1] < before[0]:
                    add(CONFLICT, ref, f"{event} ({text}) liegt vor {label} ({person.event_value(tag_before, 'DATE')})")
                    break

        missing = []
        if not person.event_value("BIRT", "DATE"):
            missing.append("Geburtsdatum")
        if not person.event_value("BIRT", "PLAC"):
            missing.append("Geburtsort")
        if person.sex.strip().upper() not in ("M", "F", "X"):
            missing.append("Geschlecht")
        if not any(person.record.first(tag) for tag in ("DEAT", "BURI", "CREM")) and now - birth[1] > MAX_AGE:
            missing.append(f"Sterbeeintrag (vor über {MAX_AGE} Jahren geboren)")
        if missing:
            add(MISSING, ref, "Fehlt: " + ", ".join(missing))

    seen = set()
    for family in document.families:
        husbands, wives, children = (family.refs(tag) for tag in ("HUSB", "WIFE", "CHIL"))
        members = husbands + wives + children
        anchor = next((ref for ref in members if ref in people), "")
        for ref in dict.fromkeys(members):
            if ref not in people:
                issues.append(Issue(
                    CONFLICT, anchor, people[anchor].name if anchor else f"Familie {family.xref}",
                    f"Familie {family.xref} verweist auf die nicht vorhandene Person {ref}",
                ))
        for child in children:
            if child in husbands + wives and child in people:
                add(CONFLICT, child, f"Ist in Familie {family.xref} zugleich Elternteil und Kind")
        for parent in dict.fromkeys(husbands + wives):
            if parent not in people:
                continue
            sex = people[parent].sex.strip().upper()
            mother = sex == "F" or (sex != "M" and parent in wives)
            for child in children:
                if child in people and child != parent and (parent, child) not in seen:
                    seen.add((parent, child))
                    text = _parent_conflict(births[parent], deaths[parent], births[child], mother, name(parent))
                    if text:
                        add(CONFLICT, child, text)
        marriage = family.record.first("MARR")
        marriage_date = marriage.first("DATE") if marriage else None
        if marriage_date is None:
            continue
        married = date_range(marriage_date.value)
        for spouse in dict.fromkeys(husbands + wives):
            if spouse not in people:
                continue
            if married is None:
                add(CONFLICT, spouse, f"Hochzeitsdatum ist nicht lesbar: „{marriage_date.value}“")
            elif married[1] < births[spouse][0]:
                add(CONFLICT, spouse, f"Hochzeit ({marriage_date.value}) liegt vor der Geburt")
            elif married[1] - births[spouse][0] < MIN_PARENT_AGE:
                add(CONFLICT, spouse, f"War bei der Hochzeit ({marriage_date.value}) jünger als {MIN_PARENT_AGE} Jahre")
            elif married[0] > deaths[spouse][1]:
                add(CONFLICT, spouse, f"Hochzeit ({marriage_date.value}) liegt nach dem Tod")

    couples = [family for family in document.families
               if family.is_couple and len(set(family.refs("HUSB") + family.refs("WIFE"))) == 2]
    marriages = marriage_families(document)
    for family in couples:
        spouses = [ref for ref in dict.fromkeys(family.refs("WIFE") + family.refs("HUSB")) if ref in people]
        if family.xref not in marriages and len(spouses) == 2:
            add(MISSING, spouses[0], f"Fehlt: Hochzeitseintrag mit {name(spouses[1])} (die meisten Paare "
                                     "der Datei haben einen; ohne ihn steht das Paar im Familienbuch als Partner)")

    for ref, person in people.items():
        sex = person.sex.strip().upper()
        if sex != "F" and not (sex != "M" and any(ref in family.refs("WIFE") for family in document.families)):
            continue
        exact = sorted((births[child][0], child) for child in dict.fromkeys(finder.children.get(ref, []))
                       if child in people and births[child][0] == births[child][1])
        for (earlier, sibling), (later, child) in zip(exact, exact[1:]):
            days = (_as_date(later) - _as_date(earlier)).days
            if TWIN_DAYS < days < MIN_SIBLING_GAP * 365:
                add(CONFLICT, child, f"Geboren ({people[child].event_value('BIRT', 'DATE')}) weniger als ein halbes "
                                     f"Jahr nach dem Geschwister {name(sibling)} "
                                     f"({people[sibling].event_value('BIRT', 'DATE')}), Mutter {name(ref)}")

    for ref in _people_in_cycles(finder):
        add(CONFLICT, ref, "Ist über die Eltern-Verknüpfungen eigener Vorfahre")

    def birth_text(ref):
        place = people[ref].event_value("BIRT", "PLAC").strip()
        return f"{people[ref].event_value('BIRT', 'DATE').strip()}, {place or 'Ort unbekannt'}"

    groups = defaultdict(list)
    for ref, person in people.items():
        given, surname = (" ".join(part.casefold().split()) for part in person.name_parts)
        first, last = births[ref]
        if given and surname and last - first < 1 and int(first) == int(last):
            groups[given, surname, int(first)].append(ref)
    for refs in groups.values():
        if len(refs) > 1:
            for ref in refs:
                others = ", ".join(other for other in refs if other != ref)
                add(DUPLICATE, ref, f"Geboren {birth_text(ref)}  ({ref}, gleicht {others})")

    issues.sort(key=lambda issue: (
        CATEGORIES.index(issue.category),
        people[issue.xref].sort_key if issue.xref else ("", ""),
    ))
    return issues


def _as_date(moment: float) -> date:
    """Kehrt _moment für ein genaues Datum um."""
    year = int(moment)
    months = (moment - year) * 12
    month = int(months + 1e-9)
    return date(year, month + 1, round((months - month) * 31) + 1)


def _parent_conflict(parent_birth, parent_death, child_birth, mother, parent_name):
    role = "Mutter" if mother else "Vater"
    if child_birth[1] < parent_birth[0]:
        return f"Vor dem Elternteil {parent_name} geboren"
    if child_birth[1] - parent_birth[0] < MIN_PARENT_AGE:
        return f"{role} {parent_name} war bei der Geburt jünger als {MIN_PARENT_AGE} Jahre"
    limit = MAX_MOTHER_AGE if mother else MAX_FATHER_AGE
    if child_birth[0] - parent_birth[1] >= limit + 1:
        return f"{role} {parent_name} war bei der Geburt älter als {limit} Jahre"
    if child_birth[0] > parent_death[1] + (0 if mother else 0.85):
        return f"Nach dem Tod von {role} {parent_name} geboren"
    return ""


def _people_in_cycles(finder):
    """Entfernt wiederholt alle ohne Eltern oder ohne Kinder; übrig bleiben nur Kreise."""
    remaining = set(finder.people)
    parents = {ref: set(finder.parents.get(ref, [])) for ref in remaining}
    children = {ref: set(finder.children.get(ref, [])) for ref in remaining}
    queue = [ref for ref in remaining if not parents[ref] or not children[ref]]
    while queue:
        ref = queue.pop()
        if ref not in remaining:
            continue
        remaining.remove(ref)
        for near, far in ((parents, children), (children, parents)):
            for other in near[ref]:
                far[other].discard(ref)
                if other in remaining and not far[other]:
                    queue.append(other)
    return sorted(remaining)
