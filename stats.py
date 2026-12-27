"""Statistik über alle Personen: Namen, Lebensalter, Familien, Orte und Jahrhunderte."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date

from birthdays import MAX_AGE, parse_exact_date
from checks import MIN_PARENT_AGE, UNKNOWN, date_range
from gedcom import GedcomDocument

TOP = 10
TOP_PEOPLE = 5
UNKNOWN_NAMES = {"", "?", "??", "???", "n.n.", "n.", "nn", "n.n", "unbekannt", "unbekannte", "unbekannter", "unknown"}


@dataclass
class Row:
    label: str
    value: str
    # Anteil am größten Wert des Abschnitts, nur für Balken
    share: float | None = None
    ref: str = ""


@dataclass
class Section:
    title: str
    rows: list[Row] = field(default_factory=list)
    note: str = ""


def collect_statistics(document: GedcomDocument, today: date, hidden=lambda ref: False) -> list[Section]:
    """hidden(ref) nimmt Personen aus; Familien mit ausgenommenen Eltern oder Kindern zählen dann nicht mit."""
    people = {person.xref: person for person in document.persons if not hidden(person.xref)}
    births = {ref: _known_year(person.event_value("BIRT", "DATE")) for ref, person in people.items()}
    sexes = {ref: person.sex.strip().upper() for ref, person in people.items()}
    sections = []

    counts = Counter(sexes.values())
    known_sexes = counts["M"] + counts["F"]
    overview = Section("Überblick", [
        Row("Personen", _number(len(people))),
        Row("Männer", _number(counts["M"])),
        Row("Frauen", _number(counts["F"])),
    ])
    if len(people) > known_sexes:
        overview.rows.append(Row("Anderes oder kein Geschlecht eingetragen", _number(len(people) - known_sexes)))
    dated = [ref for ref in people if births[ref]]
    if dated:
        first = min(dated, key=lambda ref: births[ref][0])
        overview.rows.append(Row(f"Früheste Geburt: {people[first].given_first_name}", str(int(births[first][0])), ref=first))
    sections.append(overview)

    ages = {}
    for ref, person in people.items():
        age = _age(person.event_value("BIRT", "DATE"), person.event_value("DEAT", "DATE"))
        if age and 0 <= age[0] <= MAX_AGE:
            ages[ref] = age
    lifespan = Section("Lebensalter", note=_basis(len(ages), "Person", "Personen", "mit Geburts- und Sterbejahr"))
    for label, group in (("Durchschnitt", list(ages)),
                         ("Männer", [ref for ref in ages if sexes[ref] == "M"]),
                         ("Frauen", [ref for ref in ages if sexes[ref] == "F"])):
        if group:
            lifespan.rows.append(Row(label, _years(sum(ages[ref][0] for ref in group) / len(group))))
    sections.append(lifespan)
    oldest = sorted(ages, key=lambda ref: (-ages[ref][0], people[ref].sort_key))[:TOP_PEOPLE]
    sections.append(Section("Am ältesten geworden", [
        Row(people[ref].given_first_name, f"{'' if ages[ref][1] else 'etwa '}{int(ages[ref][0])} Jahre", ref=ref) for ref in oldest
    ]))

    surnames, given = [], defaultdict(list)
    for ref, person in people.items():
        first_names, surname = person.name_parts
        surnames.append(surname)
        first_name = (first_names.split() or [""])[0].strip('"„“”,;()')
        given[sexes[ref]].append(first_name)
    sections.append(_ranking("Häufigste Nachnamen", surnames))
    sections.append(_ranking("Häufigste Vornamen (Männer)", given["M"]))
    sections.append(_ranking("Häufigste Vornamen (Frauen)", given["F"]))

    families = Section("Familien")
    child_counts, marriage_ages, seen = [], defaultdict(list), set()
    everyone = {person.xref for person in document.persons}
    for family in document.families:
        parents = [ref for ref in dict.fromkeys(family.refs("HUSB") + family.refs("WIFE")) if ref in everyone]
        children = [ref for ref in dict.fromkeys(family.refs("CHIL")) if ref in everyone]
        if any(ref not in people for ref in parents + children):
            continue
        if parents and children:
            child_counts.append((len(children), parents))
        marriage = family.record.first("MARR")
        marriage_date = marriage.first("DATE") if marriage else None
        for ref in parents if marriage_date else ():
            age = _age(people[ref].event_value("BIRT", "DATE"), marriage_date.value)
            if age and MIN_PARENT_AGE <= age[0] <= MAX_AGE and (ref, marriage_date.value) not in seen:
                seen.add((ref, marriage_date.value))
                marriage_ages[sexes[ref]].append(age[0])
    if child_counts:
        average = sum(count for count, _parents in child_counts) / len(child_counts)
        families.rows.append(Row("Familien mit Kindern", _number(len(child_counts))))
        families.rows.append(Row("Kinder je Familie mit Kindern", _decimal(average)))
        most, parents = max(child_counts, key=lambda item: item[0])
        names = " und ".join(people[ref].given_first_name for ref in parents)
        families.rows.append(Row(f"Meiste Kinder: {names}", _number(most), ref=parents[0]))
    for sex, label in (("M", "Alter bei der Hochzeit (Männer)"), ("F", "Alter bei der Hochzeit (Frauen)")):
        if marriage_ages[sex]:
            families.rows.append(Row(label, _years(sum(marriage_ages[sex]) / len(marriage_ages[sex]))))
    sections.append(families)

    centuries = Counter(int(births[ref][0]) // 100 * 100 for ref in dated)
    largest = max(centuries.values(), default=1)
    sections.append(Section(
        "Geburten nach Jahrhundert",
        [Row(f"{century}–{century + 99}", _number(centuries[century]), centuries[century] / largest) for century in sorted(centuries)],
        _basis(len(dated), "Person", "Personen", "mit Geburtsjahr"),
    ))
    sections.append(_ranking("Häufigste Geburtsorte", [person.event_value("BIRT", "PLAC") for person in people.values()]))
    return [section for section in sections if section.rows]


def _ranking(title, values):
    """Zählt ohne Rücksicht auf Groß- und Kleinschreibung und zeigt die häufigste Schreibweise."""
    spellings = defaultdict(Counter)
    for value in values:
        value = " ".join(value.split())
        if value.casefold() not in UNKNOWN_NAMES:
            spellings[value.casefold()][value] += 1
    totals = sorted(((sum(found.values()), key) for key, found in spellings.items()), key=lambda item: (-item[0], item[1]))
    rows = [Row(spellings[key].most_common(1)[0][0], _number(count), count / totals[0][0]) for count, key in totals[:TOP]]
    note = f"{_number(len(totals))} verschiedene, gezeigt sind die ersten {TOP}" if len(totals) > TOP else ""
    return Section(title, rows, note)


def _known_year(text):
    """Zeitraum des Datums, wenn er höchstens ein Jahr umfasst."""
    found = date_range(text) or UNKNOWN
    return found if found[1] - found[0] < 1 and int(found[0]) == int(found[1]) else None


def _age(birth_text, end_text):
    """(Alter in Jahren, genau?) oder None, wenn eines der Jahre unbekannt ist."""
    birth, end = _known_year(birth_text), _known_year(end_text)
    if not birth or not end:
        return None
    first, last = parse_exact_date(birth_text), parse_exact_date(end_text)
    if first and last and first[2] and last[2]:
        return last[2] - first[2] - ((last[0], last[1]) < (first[0], first[1])), True
    # Mit bloßen Jahreszahlen ist das Ergebnis auf etwa ein Jahr genau.
    return int((end[0] + end[1]) / 2 - (birth[0] + birth[1]) / 2 + 1e-6), False


def _number(value):
    return f"{value:,}".replace(",", ".")


def _decimal(value):
    return f"{value:.1f}".replace(".", ",")


def _years(value):
    return f"{_decimal(value)} Jahre"


def _basis(count, singular, plural, text):
    return f"Grundlage: {_number(count)} {singular if count == 1 else plural} {text}" if count else ""
