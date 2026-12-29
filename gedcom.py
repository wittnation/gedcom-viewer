import os
import re
import tempfile
from dataclasses import dataclass, field

from decoding import decode_gedcom


APP_NAME = "Gedcom Viewer"
APP_VERSION = "1.3.2"
LINE_PATTERN = re.compile(r"^(\d+)\s+(?:(@[^@\s]+@)\s+)?([A-Za-z0-9_]+)(?:\s(.*))?$")
# Bei Fließtext gehören führende Leerzeichen zum Inhalt (z. B. "CONC  in Berlin").
TEXT_TAGS = {"CONC", "CONT", "NOTE", "TEXT"}
POINTER_PATTERN = re.compile(r"^@[^@\s]+@$")
# Eigene Markierung einer Familie: beide sind Eltern der Kinder, aber kein Paar (Beziehung gelöscht)
NO_PARTNERS = "_NOPARTNER"
# Angaben zu einer Ehe, die beim Löschen der Beziehung wegfallen
MARRIAGE_TAGS = ("MARR", "MARB", "MARC", "MARL", "MARS", "ENGA", "DIV", "DIVF", "ANUL")
# Haben so viele Paare einen Heiratseintrag (wie in WikiTree-Dateien), ist ein Paar ohne ihn nicht verheiratet.
# Darunter trägt das Programm Heiraten offenbar nicht verlässlich ein, und jedes Paar zählt als Ehe.
MARRIAGE_RECORDED_SHARE = 0.75
SPACED_XREF_PATTERN = re.compile(r"^(0)\s+(@[^@]*\s[^@]*@)\s+([A-Za-z0-9_]+.*)$")
SPACED_POINTER_PATTERN = re.compile(r"^@[^@#\s][^@]*\s[^@]*@$|^@\s+[^@#\s]+\s*@$")
GLUED_LEVEL_PATTERN = re.compile(r"^(\d)([A-Z_][A-Z0-9_]{2,}(?:\s.*)?)$")
# GEDCOM erlaubt 255 Zeichen je Zeile einschließlich Ebene und Kennzeichen.
MAX_TEXT_LENGTH = 200
WEB_URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def find_web_links(text: str) -> list[tuple[int, int, str]]:
    links = []
    for match in WEB_URL_PATTERN.finditer(text):
        url = match.group()
        while url and url[-1] in ".,;:!?":
            url = url[:-1]
        for closing, opening in ((")", "("), ("]", "["), ("}", "{")):
            while url.endswith(closing) and url.count(closing) > url.count(opening):
                url = url[:-1]
        if url:
            links.append((match.start(), match.start() + len(url), url))
    return links


@dataclass
class GedcomLine:
    level: int
    tag: str
    value: str = ""
    xref: str | None = None
    children: list["GedcomLine"] = field(default_factory=list)

    def render(self, level: int = 0) -> list[str]:
        prefix = f"{level} "
        if self.xref:
            prefix += f"{self.xref} "
        line = prefix + self.tag
        if self.value:
            line += f" {self.value}"
        result = [line]
        for child in self.children:
            result.extend(child.render(level + 1))
        return result

    def first(self, tag: str) -> "GedcomLine | None":
        return next((child for child in self.children if child.tag == tag), None)

    def all(self, tag: str) -> list["GedcomLine"]:
        return [child for child in self.children if child.tag == tag]


@dataclass
class Problem:
    line: int
    text: str
    action: str


def repair_records(text: str, problems: list[Problem]) -> list[GedcomLine]:
    """Liest auch fehlerhafte Zeilen. Was sich nicht zuordnen lässt, bleibt als Text beim vorherigen Eintrag."""
    roots: list[GedcomLine] = []
    stack: list[GedcomLine] = []
    recognized = False

    def add(record):
        nonlocal stack
        if record.level == 0:
            roots.append(record)
            stack = [record]
        else:
            stack = stack[:record.level]
            stack[-1].children.append(record)
            stack.append(record)

    for number, original in enumerate(re.split(r"\r\n|\r|\n", text), start=1):
        raw = original.strip("\0\x1a").lstrip("\ufeff")
        if not raw.strip():
            continue
        after_text = bool(stack) and stack[-1].tag in TEXT_TAGS
        action = ""
        line = raw.lstrip()
        spaced = SPACED_XREF_PATTERN.match(line)
        if spaced:
            line = f"{spaced.group(1)} {_joined(spaced.group(2))} {spaced.group(3)}"
            action = "Leerzeichen in der Kennung ersetzt"
        glued = GLUED_LEVEL_PATTERN.match(line)
        if glued and int(glued.group(1)) <= len(stack):
            line = f"{glued.group(1)} {glued.group(2)}"
            action = "Fehlendes Leerzeichen ergänzt"
        match = LINE_PATTERN.match(line)
        if match and not match.group(3).isupper() and after_text:
            match = None  # Umbrochener Fließtext, der zufällig mit einer Zahl beginnt
        if match and len(match.group(1)) > 2:
            match = None
        if match:
            level, xref, tag, value = int(match.group(1)), match.group(2), match.group(3), match.group(4) or ""
            if tag not in TEXT_TAGS:
                value = value.lstrip()
            if SPACED_POINTER_PATTERN.match(value.strip()):
                value = _joined(value.strip())
                action = action or "Leerzeichen in der Kennung ersetzt"
            if level and not stack:
                add(GedcomLine(0, "HEAD"))
            if level > len(stack):
                level = len(stack)
                action = "Ebene korrigiert"
            recognized = recognized or level == 0 and tag in ("HEAD", "INDI", "FAM")
            add(GedcomLine(level, tag, value, xref))
        elif re.fullmatch(r"\d", line.strip()) and int(line) <= len(stack):
            action = "Leere Zeile weggelassen"
        elif not stack or re.match(r"0\s", line) and not after_text:
            # Folgende Zeilen dürfen nicht bei der vorherigen Person landen.
            add(GedcomLine(0, "_FEHLER", line))
            action = "Als unbekannter Eintrag behalten"
        else:
            level = stack[-1].level + (stack[-1].tag not in ("CONT", "CONC"))
            add(GedcomLine(max(level, 1), "CONT", raw))
            action = "Als Text beim vorherigen Eintrag behalten"
        if action:
            problems.append(Problem(number, raw.strip(), action))
    if not recognized:
        raise ValueError("Das ist keine GEDCOM-Datei: Es wurden weder Personen noch Familien gefunden.")
    return roots


def _joined(pointer):
    return "@" + re.sub(r"\s+", "_", pointer.strip("@").strip()) + "@"


def note_text(note: GedcomLine) -> str:
    text = note.value
    for child in note.children:
        if child.tag == "CONC":
            text += child.value
        elif child.tag == "CONT":
            text += "\n" + child.value
    return text.lstrip("\n")


def set_note_text(note: GedcomLine, text: str) -> None:
    """Schreibt den Text neu; andere Angaben zur Notiz (z. B. Quellen) bleiben erhalten."""
    lines = text.split("\n")
    if POINTER_PATTERN.match(lines[0].strip()):
        lines.insert(0, "")  # Sonst würde die Zeile als Verweis auf eine andere Notiz gelesen.
    parts = []
    for line in lines:
        tag = "CONT"
        while len(line) > MAX_TEXT_LENGTH:
            # Nicht an Leerzeichen trennen, weil manche Programme sie am Zeilenrand entfernen.
            cut = next(
                (i for i in range(MAX_TEXT_LENGTH, 0, -1) if not line[i - 1].isspace() and not line[i].isspace()),
                MAX_TEXT_LENGTH,
            )
            parts.append(GedcomLine(note.level + 1, tag, line[:cut]))
            line, tag = line[cut:], "CONC"
        parts.append(GedcomLine(note.level + 1, tag, line))
    note.value = parts[0].value
    note.children = parts[1:] + [child for child in note.children if child.tag not in ("CONT", "CONC")]


@dataclass
class EditableNote:
    text: str
    # Zeile bei der Person; None steht für eine neue Notiz
    line: GedcomLine | None = None
    # Eigener Notiz-Datensatz, auf den die Zeile verweist
    shared: GedcomLine | None = None
    other_uses: int = 0


@dataclass
class Person:
    record: GedcomLine
    document: "GedcomDocument | None" = field(default=None, repr=False, compare=False)

    @property
    def xref(self) -> str:
        return self.record.xref or ""

    @property
    def name_parts(self) -> tuple[str, str]:
        name_record = self.record.first("NAME")
        if name_record is None:
            return "", ""
        raw_name = name_record.value.strip()
        given = raw_name
        surname = ""
        match = re.match(r"^(.*?)\s*/([^/]*)/(.*)$", raw_name)
        if match:
            given = match.group(1).strip()
            surname = match.group(2).strip()
            given = " ".join(part for part in (given, match.group(3).strip()) if part)
        surname_record = name_record.first("SURN")
        if surname_record:
            surname = surname_record.value.strip()
            if not match:
                if raw_name.casefold().endswith(surname.casefold()):
                    given = raw_name[:-len(surname)].rstrip(" ,")
                elif raw_name.casefold().startswith(f"{surname.casefold()},"):
                    given = raw_name[len(surname) + 1:].strip()
        return given, surname

    @property
    def name(self) -> str:
        given, surname = self.name_parts
        display_name = " ".join(part for part in (surname, given) if part)
        name_record = self.record.first("NAME")
        married_name = name_record.first("_MARN") if name_record else None
        if married_name and married_name.value.strip():
            display_name += f" ({married_name.value.strip()})"
        return display_name or "(ohne Namen)"

    @property
    def given_first_name(self) -> str:
        given, surname = self.name_parts
        display_name = " ".join(part for part in (given, surname) if part)
        name_record = self.record.first("NAME")
        married_name = name_record.first("_MARN") if name_record else None
        if married_name and married_name.value.strip():
            display_name += f" ({married_name.value.strip()})"
        return display_name or "(ohne Namen)"

    @property
    def sort_key(self) -> tuple[str, str]:
        given, surname = self.name_parts
        return surname.casefold(), given.casefold()

    @property
    def married_name(self) -> str:
        name_record = self.record.first("NAME")
        married_name = name_record.first("_MARN") if name_record else None
        return married_name.value.strip() if married_name else ""

    @property
    def biography(self) -> str:
        notes = []
        for note in self.record.all("NOTE"):
            if self.document and POINTER_PATTERN.match(note.value.strip()):
                note = self.document.note_record(note.value.strip()) or note
            text = note_text(note)
            if text:
                notes.append(text)
        return "\n\n".join(notes)

    @property
    def display_biography(self) -> str:
        text = self.biography.replace("'''", "")
        text = re.sub(r"<br\s*/?\s*>", "\n", text, flags=re.IGNORECASE)
        text = re.sub(r"(?m)^(={2,6})\s*(.*?)\s*\1\s*", r"\2\n", text)
        parts = []
        cursor = 0
        for marker in re.finditer(r"\*+(?=[ \t])", text):
            prefix = text[cursor:marker.start()]
            if prefix.rsplit("\n", 1)[-1].strip():
                prefix = prefix.rstrip(" \t") + "\n"
            parts.extend((prefix, marker.group()))
            cursor = marker.end()
        parts.append(text[cursor:])
        return "".join(parts)

    @property
    def sex(self) -> str:
        record = self.record.first("SEX")
        return record.value if record else ""

    def event_value(self, event: str, tag: str) -> str:
        event_record = self.record.first(event)
        value_record = event_record.first(tag) if event_record else None
        return value_record.value if value_record else ""


@dataclass
class Family:
    record: GedcomLine

    @property
    def xref(self) -> str:
        return self.record.xref or ""

    def refs(self, tag: str) -> list[str]:
        return [line.value for line in self.record.all(tag) if line.value]

    @property
    def is_couple(self) -> bool:
        """False, wenn die Beziehung der beiden gelöscht wurde und sie nur noch gemeinsame Eltern sind."""
        return self.record.first(NO_PARTNERS) is None


class GedcomDocument:
    def __init__(
        self,
        records: list[GedcomLine] | None = None,
        encoding: str = "utf-8",
        encoding_errors: str = "strict",
    ):
        self.records = records or []
        self.encoding = encoding
        self.encoding_errors = encoding_errors
        # Nur beim Laden gefüllt: reparierte Zeilen und Umstellung des Zeichensatzes
        self.problems: list[Problem] = []
        self.converted_from = ""
        self.damaged_characters = False

    @classmethod
    def parse(
        cls,
        text: str,
        encoding: str = "utf-8",
        encoding_errors: str = "strict",
    ) -> "GedcomDocument":
        roots: list[GedcomLine] = []
        stack: list[GedcomLine] = []
        for line_number, raw in enumerate(re.split(r"\r\n|\r|\n", text), start=1):
            if not raw.strip():
                continue
            match = LINE_PATTERN.match(raw)
            if not match:
                raise ValueError(f"Ungültige GEDCOM-Zeile {line_number}: {raw}")
            level = int(match.group(1))
            tag = match.group(3)
            value = match.group(4) or ""
            record = GedcomLine(
                level=level,
                xref=match.group(2),
                tag=tag,
                value=value if tag in TEXT_TAGS else value.lstrip(),
            )
            if level == 0:
                roots.append(record)
                stack = [record]
                continue
            if not stack or level > len(stack):
                raise ValueError(f"Ungültige Ebenenfolge in GEDCOM-Zeile {line_number}.")
            stack = stack[:level]
            stack[-1].children.append(record)
            stack.append(record)
        return cls(roots, encoding, encoding_errors)

    @classmethod
    def load(cls, path: str) -> "GedcomDocument":
        with open(path, "rb") as source:
            data = source.read()
        decoded = decode_gedcom(data)
        problems: list[Problem] = []
        try:
            document = cls.parse(decoded.text, decoded.encoding, decoded.errors)
        except ValueError:
            records = repair_records(decoded.text, problems)
            document = cls(records, decoded.encoding, decoded.errors)
        document.problems = problems
        document.damaged_characters = decoded.damaged
        document.converted_from = decoded.converted_from
        if decoded.converted_from:
            document._declare_utf8()
        return document

    def to_text(self) -> str:
        return "\n".join(line for record in self.records for line in record.render()) + "\n"

    def save(self, path: str) -> bool:
        """Speichert die Datei. Liefert True, wenn dabei auf UTF-8 umgestellt wurde.

        Der Inhalt wird zuerst vollständig in eine temporäre Datei geschrieben. Erst danach
        ersetzt sie die bisherige Datei, sodass diese bei einem Fehler unverändert bleibt.
        """
        converted = False
        try:
            data = self.to_text().encode(self.encoding, self.encoding_errors)
        except UnicodeEncodeError:
            if self.encoding != "cp1252":
                raise
            # Windows-1252 kennt nicht alle Zeichen (z. B. "ł"): auf UTF-8 umstellen.
            data = self._to_utf8_text().encode("utf-8")
            converted = True
        self._replace_file(path, data)
        if converted:
            self._declare_utf8()
            self.encoding = "utf-8"
        return converted

    def _to_utf8_text(self) -> str:
        head = next((record for record in self.records if record.tag == "HEAD"), None)
        previous = list(head.children) if head else []
        char = head.first("CHAR") if head else None
        previous_value = char.value if char else ""
        previous_children = list(char.children) if char else []
        try:
            self._declare_utf8()
            return self.to_text()
        finally:
            if head:
                head.children = previous
            if char:
                char.value = previous_value
                char.children = previous_children

    def _declare_utf8(self) -> None:
        head = next((record for record in self.records if record.tag == "HEAD"), None)
        if head is None:
            return
        self._set_child(head, "CHAR", "UTF-8")
        head.first("CHAR").children = []

    @staticmethod
    def _replace_file(path: str, data: bytes) -> None:
        path = os.path.realpath(path)
        handle, temporary = tempfile.mkstemp(
            prefix=".familienbaum-", suffix=".tmp", dir=os.path.dirname(path)
        )
        try:
            with os.fdopen(handle, "wb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, path)
        except BaseException:
            if os.path.exists(temporary):
                os.remove(temporary)
            raise

    @property
    def persons(self) -> list[Person]:
        return [Person(record, self) for record in self.records if record.tag == "INDI"]

    @property
    def families(self) -> list[Family]:
        return [Family(record) for record in self.records if record.tag == "FAM"]

    def note_record(self, xref: str) -> GedcomLine | None:
        return next(
            (record for record in self.records if record.tag == "NOTE" and record.xref == xref),
            None,
        )

    def person(self, xref: str) -> Person | None:
        record = next((item for item in self.records if item.tag == "INDI" and (item.xref or "") == xref), None)
        return Person(record, self) if record else None

    def family(self, xref: str) -> Family | None:
        record = next((item for item in self.records if item.tag == "FAM" and (item.xref or "") == xref), None)
        return Family(record) if record else None

    def create_person(
        self,
        given: str,
        surname: str,
        sex: str = "",
        birth_date: str = "",
        birth_place: str = "",
        death_date: str = "",
        death_place: str = "",
        married_name: str = "",
    ) -> Person:
        xref = self._next_xref("I")
        record = GedcomLine(0, "INDI", xref=xref)
        self.records.insert(self._trailer_index(), record)
        person = Person(record, self)
        self.update_person(
            person, given, surname, sex, birth_date, birth_place, death_date, death_place,
            married_name,
        )
        return person

    def update_person(
        self,
        person: Person,
        given: str,
        surname: str,
        sex: str,
        birth_date: str,
        birth_place: str,
        death_date: str,
        death_place: str,
        married_name: str = "",
    ) -> None:
        given = given.strip()
        surname = surname.strip()
        married_name = married_name.strip()
        name_line = person.record.first("NAME")
        if name_line is None:
            name_line = GedcomLine(1, "NAME")
            person.record.children.insert(0, name_line)
        name_line.value = f"{given} /{surname}/".strip()
        self._set_child(name_line, "GIVN", given)
        self._set_child(name_line, "SURN", surname)
        self._set_child(name_line, "_MARN", married_name)
        self._set_child(person.record, "SEX", sex)
        self._set_event(person.record, "BIRT", birth_date, birth_place)
        self._set_event(person.record, "DEAT", death_date, death_place)

    def editable_notes(self, person: Person) -> list[EditableNote]:
        notes = []
        for line in person.record.all("NOTE"):
            pointer = line.value.strip()
            if not POINTER_PATTERN.match(pointer):
                notes.append(EditableNote(note_text(line), line))
                continue
            shared = self.note_record(pointer)
            if shared is not None:
                notes.append(EditableNote(note_text(shared), line, shared, self._count_note_uses(pointer) - 1))
        return notes

    def _count_note_uses(self, pointer: str) -> int:
        count, waiting = 0, list(self.records)
        while waiting:
            line = waiting.pop()
            count += line.tag == "NOTE" and line.value.strip() == pointer
            waiting.extend(line.children)
        return count

    def update_note(self, person: Person, note: EditableNote, text: str) -> None:
        """Ändert eine Notiz, legt sie neu an oder entfernt sie bei leerem Text von der Person."""
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        children = person.record.children
        if not text.strip():
            if note.line is None:
                return
            extra = [child for child in note.line.children if child.tag not in ("CONT", "CONC")]
            if extra and note.shared is None:
                set_note_text(note.line, "")
            else:
                person.record.children = [child for child in children if child is not note.line]
            return
        if note.line is None:
            line = GedcomLine(1, "NOTE")
            children.append(line)
            set_note_text(line, text)
        else:
            set_note_text(note.shared or note.line, text)

    def delete_person(self, xref: str) -> None:
        self.records = [record for record in self.records if record.xref != xref]
        for family in self.families:
            family.record.children = [
                line for line in family.record.children
                if not (line.tag in ("HUSB", "WIFE", "CHIL") and line.value == xref)
            ]

    def parents_of(self, xref: str) -> list[str]:
        parents: list[str] = []
        for record in self.records:
            if record.tag == "FAM" and any(
                line.tag == "CHIL" and line.value == xref for line in record.children
            ):
                family = Family(record)
                parents.extend(family.refs("HUSB") + family.refs("WIFE"))
        return list(dict.fromkeys(parents))

    def grandparents_of(self, xref: str) -> list[str]:
        parents = self.parents_of(xref)
        grandparents = [
            grandparent
            for parent in parents
            for grandparent in self.parents_of(parent)
            if grandparent != xref and grandparent not in parents
        ]
        return list(dict.fromkeys(grandparents))

    def ancestor_levels(self, xref: str, generations: int = 6) -> list[list[str]]:
        levels, _edges = self.ancestor_tree(xref, generations)
        return levels

    def ancestor_tree(
        self,
        xref: str,
        generations: int = 6,
    ) -> tuple[list[list[str]], list[list[tuple[int, int]]]]:
        if not 1 <= generations <= 6:
            raise ValueError("Die Anzahl der Generationen muss zwischen 1 und 6 liegen.")
        if self.person(xref) is None:
            return [], []
        valid_xrefs = {person.xref for person in self.persons}
        levels = [[xref]]
        paths = [[frozenset((xref,))]]
        edges = []
        for _generation in range(1, generations):
            next_level = []
            next_paths = []
            generation_edges = []
            for child_index, child_xref in enumerate(levels[-1]):
                for parent_xref in self.parents_of(child_xref):
                    if parent_xref not in valid_xrefs or parent_xref in paths[-1][child_index]:
                        continue
                    parent_index = len(next_level)
                    next_level.append(parent_xref)
                    next_paths.append(paths[-1][child_index] | {parent_xref})
                    generation_edges.append((child_index, parent_index))
            if not next_level:
                break
            levels.append(next_level)
            paths.append(next_paths)
            edges.append(generation_edges)
        return levels, edges

    def partners_of(self, xref: str) -> list[str]:
        partners: list[str] = []
        for family in self.families:
            if family.is_couple and xref in family.refs("HUSB") + family.refs("WIFE"):
                partners.extend(family.refs("HUSB") + family.refs("WIFE"))
        return [ref for ref in dict.fromkeys(partners) if ref != xref]

    def children_of(self, xref: str) -> list[str]:
        children: list[str] = []
        for family in self.families:
            if xref in family.refs("HUSB") + family.refs("WIFE"):
                children.extend(family.refs("CHIL"))
        return list(dict.fromkeys(children))

    def child_links(self, xref: str) -> list[tuple[str, str, list[str]]]:
        links = []
        for family in self.families:
            spouses = family.refs("HUSB") + family.refs("WIFE")
            if xref not in spouses:
                continue
            other_parents = [ref for ref in spouses if ref != xref]
            links.extend(
                (child, family.xref, other_parents)
                for child in family.refs("CHIL")
            )
        return links

    def marriage_date(self, person_xref: str, partner_xref: str) -> str:
        for family in self.families:
            spouses = family.refs("HUSB") + family.refs("WIFE")
            if person_xref not in spouses or partner_xref not in spouses:
                continue
            marriage = family.record.first("MARR")
            date = marriage.first("DATE") if marriage else None
            if date:
                return date.value
        return ""

    def marriage_place(self, person_xref: str, partner_xref: str) -> str:
        for family in self.families:
            spouses = family.refs("HUSB") + family.refs("WIFE")
            if person_xref not in spouses or partner_xref not in spouses:
                continue
            marriage = family.record.first("MARR")
            place = marriage.first("PLAC") if marriage else None
            if place:
                return place.value
        return ""

    def set_marriage_date(self, person_xref: str, partner_xref: str, date: str) -> None:
        self.set_marriage_details(
            person_xref,
            partner_xref,
            date,
            self.marriage_place(person_xref, partner_xref),
        )

    def set_marriage_details(
        self,
        person_xref: str,
        partner_xref: str,
        date: str,
        place: str,
    ) -> None:
        if person_xref == partner_xref:
            raise ValueError("Eine Person kann nicht ihr eigener Ehepartner sein.")
        if self.person(person_xref) is None or self.person(partner_xref) is None:
            raise ValueError("Beide Ehepartner müssen in der GEDCOM-Datei vorhanden sein.")
        date = date.strip()
        place = place.strip()
        families = [
            family for family in self.families
            if person_xref in family.refs("HUSB") + family.refs("WIFE")
            and partner_xref in family.refs("HUSB") + family.refs("WIFE")
        ]
        if not families and (date or place):
            self.add_partner(person_xref, partner_xref)
            families = [
                family for family in self.families
                if person_xref in family.refs("HUSB") + family.refs("WIFE")
                and partner_xref in family.refs("HUSB") + family.refs("WIFE")
            ]
        for family in families:
            marriage = family.record.first("MARR")
            if marriage is None and (date or place):
                marriage = GedcomLine(1, "MARR")
                family.record.children.append(marriage)
            if marriage is None:
                continue
            had_details = bool(marriage.children)
            self._set_child(marriage, "DATE", date)
            self._set_child(marriage, "PLAC", place)
            if had_details and not marriage.children and not marriage.value:
                family.record.children.remove(marriage)

    def add_partner(self, person_xref: str, partner_xref: str) -> None:
        if person_xref == partner_xref:
            raise ValueError("Eine Person kann nicht ihr eigener Partner sein.")
        person = self.person(person_xref)
        partner = self.person(partner_xref)
        if person is None or partner is None:
            raise ValueError("Beide Partner müssen in der GEDCOM-Datei vorhanden sein.")
        family = next(
            (
                item for item in self.families
                if person_xref in item.refs("HUSB") + item.refs("WIFE")
                and partner_xref in item.refs("HUSB") + item.refs("WIFE")
            ),
            None,
        )
        if family is None:
            family = next(
                (
                    item for item in self.families
                    if person_xref in item.refs("HUSB") + item.refs("WIFE")
                    and len(item.refs("HUSB") + item.refs("WIFE")) == 1
                ),
                None,
            )
        if family is None:
            family = self._new_family()
            person_role = "WIFE" if person.sex == "F" else "HUSB"
            partner_role = "WIFE" if partner.sex == "F" else "HUSB"
            if person_role == partner_role:
                partner_role = "WIFE" if person_role == "HUSB" else "HUSB"
            self._add_ref(family.record, person_role, person_xref)
            self._add_ref(family.record, partner_role, partner_xref)
        else:
            roles = ("HUSB", "WIFE")
            missing_role = next((role for role in roles if not family.refs(role)), None)
            if missing_role:
                self._add_ref(family.record, missing_role, partner_xref)
        family.record.children = [line for line in family.record.children if line.tag != NO_PARTNERS]
        self._add_ref(person.record, "FAMS", family.xref)
        self._add_ref(partner.record, "FAMS", family.xref)

    def add_child(
        self,
        parent_xref: str,
        child_xref: str,
        other_parent_xref: str | None = None,
    ) -> None:
        if parent_xref == child_xref or other_parent_xref == child_xref:
            raise ValueError("Ein Elternteil kann nicht zugleich sein eigenes Kind sein.")
        parent = self.person(parent_xref)
        child = self.person(child_xref)
        if parent is None or child is None:
            raise ValueError("Elternteil und Kind müssen in der GEDCOM-Datei vorhanden sein.")
        if other_parent_xref:
            self.add_partner(parent_xref, other_parent_xref)
            family = next(
                item for item in self.families
                if parent_xref in item.refs("HUSB") + item.refs("WIFE")
                and other_parent_xref in item.refs("HUSB") + item.refs("WIFE")
            )
        else:
            parent_families = [
                item for item in self.families
                if parent_xref in item.refs("HUSB") + item.refs("WIFE")
            ]
            family = parent_families[0] if len(parent_families) == 1 else self._new_family()
            if not parent_families:
                parent_role = "WIFE" if parent.sex == "F" else "HUSB"
                self._add_ref(family.record, parent_role, parent_xref)
            self._add_ref(parent.record, "FAMS", family.xref)
        self._add_ref(family.record, "CHIL", child_xref)
        self._add_ref(child.record, "FAMC", family.xref)

    def birth_parents(self, xref: str) -> tuple[str | None, str | None]:
        """Vater und Mutter aus der ersten Familie, in der die Person als Kind steht."""
        person = self.person(xref)
        famc = person.record.first("FAMC") if person else None
        family = self.family(famc.value) if famc else None
        if family is None:
            family = next((item for item in self.families if xref in item.refs("CHIL")), None)
        if family is None:
            return None, None
        return (family.refs("HUSB") or [None])[0], (family.refs("WIFE") or [None])[0]

    def set_parents(self, child_xref: str, father_xref: str | None, mother_xref: str | None) -> None:
        """Setzt Vater und Mutter. Die Person wechselt dazu in die Familie genau dieser Eltern (neu angelegt,
        wenn es sie nicht gibt); weitere Kindschaften, etwa eine Adoption, bleiben unberührt."""
        child = self.person(child_xref)
        if child is None:
            raise ValueError("Die Person ist nicht vorhanden.")
        if (father_xref, mother_xref) == self.birth_parents(child_xref):
            return
        for parent, role in ((father_xref, "Vater"), (mother_xref, "Mutter")):
            if parent is None:
                continue
            if parent == child_xref:
                raise ValueError(f"Eine Person kann nicht ihr eigener {role} sein.")
            if self.person(parent) is None:
                raise ValueError(f"Der {role} ist nicht vorhanden." if role == "Vater" else "Die Mutter ist nicht vorhanden.")
            if parent in self._descendants(child_xref):
                raise ValueError(f"{self.person(parent).given_first_name} ist ein Nachkomme dieser Person "
                                 f"und kann nicht {'ihr Vater' if role == 'Vater' else 'ihre Mutter'} sein.")
        if father_xref and father_xref == mother_xref:
            raise ValueError("Vater und Mutter müssen verschiedene Personen sein.")
        # aus der bisherigen Geburtsfamilie lösen
        famc = child.record.first("FAMC")
        old = self.family(famc.value) if famc else next((f for f in self.families if child_xref in f.refs("CHIL")), None)
        if old is not None:
            old.record.children = [line for line in old.record.children
                                   if not (line.tag == "CHIL" and line.value == child_xref)]
            self._remove_ref(child.record, "FAMC", old.xref)
            # Bleibt nur das Paar ohne jede Angabe (keine Hochzeit, keine Kinder), war es nur als Eltern eingetragen.
            empty = all(line.tag in ("HUSB", "WIFE") for line in old.record.children)
            if not old.refs("CHIL") and (len(old.refs("HUSB") + old.refs("WIFE")) < 2 or empty):
                self._remove_family(old)
        wanted = {ref for ref in (father_xref, mother_xref) if ref}
        if not wanted:
            return
        family = next((item for item in self.families if set(item.refs("HUSB") + item.refs("WIFE")) == wanted), None)
        if family is None:
            family = self._new_family()
            for ref, role in ((father_xref, "HUSB"), (mother_xref, "WIFE")):
                if ref:
                    self._add_ref(family.record, role, ref)
                    self._add_ref(self.person(ref).record, "FAMS", family.xref)
        self._add_ref(family.record, "CHIL", child_xref)
        # die Geburtsfamilie steht als erste FAMC
        child.record.children = [line for line in child.record.children
                                 if not (line.tag == "FAMC" and line.value == family.xref)]
        position = next((index for index, line in enumerate(child.record.children) if line.tag == "FAMC"),
                        len(child.record.children))
        child.record.children.insert(position, GedcomLine(child.record.level + 1, "FAMC", family.xref))

    def _descendants(self, xref: str) -> set[str]:
        children: dict[str, list[str]] = {}
        for family in self.families:
            for parent in family.refs("HUSB") + family.refs("WIFE"):
                children.setdefault(parent, []).extend(family.refs("CHIL"))
        found, waiting = set(), [xref]
        while waiting:
            for child in children.get(waiting.pop(), []):
                if child not in found:
                    found.add(child)
                    waiting.append(child)
        return found

    def remove_partner(self, person_xref: str, partner_xref: str) -> None:
        person = self.person(person_xref)
        partner = self.person(partner_xref)
        if person is None or partner is None:
            return
        families = [
            family for family in self.families
            if person_xref in family.refs("HUSB") + family.refs("WIFE")
            and partner_xref in family.refs("HUSB") + family.refs("WIFE")
        ]
        for family in families:
            if family.refs("CHIL"):
                # Gemeinsame Kinder behalten Vater und Mutter; nur die Partnerschaft und die Ehe fallen weg.
                family.record.children = [line for line in family.record.children if line.tag not in MARRIAGE_TAGS]
                if family.is_couple:
                    family.record.children.append(GedcomLine(family.record.level + 1, NO_PARTNERS, "Y"))
                continue
            family.record.children = [
                line for line in family.record.children
                if not (line.tag in ("HUSB", "WIFE") and line.value == partner_xref)
            ]
            self._remove_ref(partner.record, "FAMS", family.xref)
            spouses = family.refs("HUSB") + family.refs("WIFE")
            if len(spouses) < 2:
                self._remove_family(family)

    def remove_child_link(self, parent_xref: str, child_xref: str, family_xref: str) -> None:
        family = self.family(family_xref)
        child = self.person(child_xref)
        if (
            family is None
            or child is None
            or parent_xref not in family.refs("HUSB") + family.refs("WIFE")
        ):
            return
        family.record.children = [
            line for line in family.record.children
            if not (line.tag == "CHIL" and line.value == child_xref)
        ]
        self._remove_ref(child.record, "FAMC", family_xref)
        spouses = family.refs("HUSB") + family.refs("WIFE")
        if not family.refs("CHIL") and len(spouses) < 2:
            self._remove_family(family)

    def _new_family(self) -> Family:
        record = GedcomLine(0, "FAM", xref=self._next_xref("F"))
        self.records.insert(self._trailer_index(), record)
        return Family(record)

    def _remove_family(self, family: Family) -> None:
        self.records.remove(family.record)
        for person in self.persons:
            self._remove_ref(person.record, "FAMS", family.xref)
            self._remove_ref(person.record, "FAMC", family.xref)

    def _add_ref(self, record: GedcomLine, tag: str, xref: str) -> None:
        if xref not in [line.value for line in record.all(tag)]:
            record.children.append(GedcomLine(record.level + 1, tag, xref))

    def _remove_ref(self, record: GedcomLine, tag: str, xref: str) -> None:
        record.children = [
            line for line in record.children
            if not (line.tag == tag and line.value == xref)
        ]

    def _set_child(self, parent: GedcomLine, tag: str, value: str) -> None:
        child = parent.first(tag)
        if child is None and value:
            child = GedcomLine(parent.level + 1, tag, value)
            parent.children.append(child)
        elif child is not None:
            if value:
                child.value = value
            else:
                parent.children.remove(child)

    def _set_event(self, person: GedcomLine, tag: str, date: str, place: str) -> None:
        event = person.first(tag)
        if event is None and (date.strip() or place.strip()):
            event = GedcomLine(1, tag)
            person.children.append(event)
        if event is None:
            return
        # "DEAT Y" ohne Datum und Ort bedeutet "verstorben" und muss erhalten bleiben.
        had_details = bool(event.children)
        self._set_child(event, "DATE", date.strip())
        self._set_child(event, "PLAC", place.strip())
        if had_details and not event.children and not event.value:
            person.children.remove(event)

    def _next_xref(self, prefix: str) -> str:
        pattern = re.compile(rf"^@{prefix}(\d+)@$")
        used = [
            int(match.group(1))
            for record in self.records
            if record.xref and (match := pattern.match(record.xref))
        ]
        return f"@{prefix}{max(used, default=0) + 1}@"

    def _trailer_index(self) -> int:
        return next((index for index, record in enumerate(self.records) if record.tag == "TRLR"), len(self.records))


def new_document() -> GedcomDocument:
    return GedcomDocument([
        GedcomLine(0, "HEAD", children=[
            GedcomLine(1, "SOUR", APP_NAME),
            GedcomLine(1, "GEDC", children=[GedcomLine(2, "VERS", "5.5.1"), GedcomLine(2, "FORM", "LINEAGE-LINKED")]),
            GedcomLine(1, "CHAR", "UTF-8"),
        ]),
        GedcomLine(0, "TRLR"),
    ])


def marriage_families(document) -> set[str]:
    """Kennungen der Familien, die als Ehe gelten.

    Ein Paar mit Heiratseintrag (MARR, auch ohne Datum, oder Scheidung usw.) ist verheiratet. Ohne ihn nur dann,
    wenn die Datei Heiraten nicht verlässlich einträgt (weniger als MARRIAGE_RECORDED_SHARE der Paare)."""
    couples = [family for family in document.families
               if family.is_couple and len(set(family.refs("HUSB") + family.refs("WIFE"))) == 2]
    recorded = {family.xref for family in couples if any(family.record.first(tag) for tag in MARRIAGE_TAGS)}
    if couples and len(recorded) >= MARRIAGE_RECORDED_SHARE * len(couples):
        return recorded
    return {family.xref for family in couples}
