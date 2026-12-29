"""Familienbuch: ein zusammenhängendes Druckdokument mit Titelseite, Liste, Grafik, Personenblättern und Verzeichnissen.

Jede Person bekommt eine feste Nummer, über die alles verweist; so bleibt das Buch auch auf Papier
ohne Seitenzahlen benutzbar. Bei Vorfahren ist das die Ahnennummer nach Kekule."""
import re
from dataclasses import dataclass, field
from datetime import date
from html import escape

from descendants import descendant_tree
from export import MAX_LISTED_DESCENDANTS, STYLE, Exporter, _link_text, _table
from fan import generation_of, layout as fan_layout, parents as parent_links, svg as fan_svg
from gedcom import APP_NAME, marriage_families
from checks import date_range
from places import FAMILY_EVENTS, PERSON_EVENTS, _fold, _year

ANCESTORS, DESCENDANTS, EVERYONE = "ancestors", "descendants", "all"
TEXT, TABLES = "text", "tables"
ANCESTOR_GENERATIONS = tuple(range(2, 13))
ALL_GENERATIONS = "alle"
# Obergrenze, damit ein sehr großer Nachfahrenbaum den Browser nicht überfordert
MAX_BOOK_DESCENDANTS = 20000
# Zeichen für die Ereignisse im Ortsverzeichnis; andere Ereignisse stehen mit ihrem Namen
EVENT_SIGNS = {"Geburt": "*", "Taufe": "~", "Heirat": "∞", "Tod": "†", "Begräbnis": "□"}
CHAPTERS = (
    ("contents", "Inhaltsverzeichnis"),
    ("list", "Ahnen- bzw. Nachfahrenliste"),
    ("chart", "Fächer bzw. Nachfahrenbaum"),
    ("people", "Personenblätter"),
    ("names", "Namensverzeichnis"),
    ("places", "Ortsverzeichnis"),
    ("statistics", "Statistik"),
)
# Ohne Hauptperson gibt es keine Liste nach Generationen und keine Grafik.
NEEDS_ROOT = ("list", "chart")
FAN_GENERATIONS = 7

BOOK_STYLE = """
.chapter { break-before: page; } .chapter > h2:first-child { font-size: 16pt; margin-top: 0; }
.cover { text-align: center; padding-top: 22vh; break-after: page; }
.cover h1 { font-size: 30pt; margin-bottom: 10px; } .cover .sub { font-size: 14pt; color: #475569; margin: 4px 0; }
.cover .meta { margin-top: 40px; color: #596579; } .cover svg { max-width: 560px; margin: 36px auto 0; }
.toc { list-style: none; padding: 0; font-size: 12pt; } .toc li { margin: 6px 0; }
.person { break-inside: avoid; margin-bottom: 22px; } .person h3 { font-size: 13pt; margin: 0 0 4px; }
.separate .person, .separate .gen { break-before: page; }
.separate .gen + .person, .separate h2 + .gen, .separate h2 + .person { break-before: auto; }
.number { color: #596579; font-weight: normal; } .generation { margin-top: 18px; break-after: avoid; }
.gen { font-size: 12pt; font-weight: 600; color: #334155; border-bottom: 2px solid #cbd5e1; margin: 22px 0 10px;
       padding-bottom: 2px; break-after: avoid; }
.index { columns: 2; column-gap: 28px; } .index p { margin: 0 0 3px; break-inside: avoid; }
.index h3 { margin: 10px 0 4px; break-after: avoid; } a { color: inherit; }
@media print { .cover { padding-top: 30vh; } }
.text { font-family: "Palatino Linotype", "Book Antiqua", Georgia, serif; font-size: 11.5pt; line-height: 1.45; }
.text .entry { position: relative; padding-left: 3.4em; margin: 0 0 3px; text-align: justify; }
.text .entry .nr { position: absolute; left: 0; width: 2.9em; text-align: right; }
.text .more { padding-left: 3.4em; margin: 0 0 3px; text-align: justify; white-space: pre-line; }
.text .more.first { margin-top: 1.45em; }
.text .group { text-align: center; font-weight: bold; font-size: 10.5pt; margin: 14px 0 6px; break-after: avoid; }
.text .gen { text-align: center; border: 0; color: inherit; font-size: 12pt; }
.ruf { letter-spacing: 0.22em; }
"""


@dataclass
class BookOptions:
    scope: str = ANCESTORS
    generations: int | None = None  # None: alle Generationen
    oldest_first: bool = False
    title: str = "Familienbuch"
    author: str = ""
    chapters: set = field(default_factory=lambda: {key for key, _label in CHAPTERS})
    separate_pages: bool = False
    biographies: bool = True
    style: str = TEXT  # TEXT: Fließtext wie in genealogischen Sammelwerken, TABLES: Personenblätter mit Tabellen


@dataclass
class Entry:
    number: int
    ref: str
    generation: int  # 1 = Hauptperson; bei "alle Personen" immer 1
    also: list = field(default_factory=list)  # weitere Ahnennummern derselben Person (Ahnenschwund)


class FamilyBook:
    def __init__(self, exporter: Exporter, root: str | None, options: BookOptions):
        self.exporter = exporter
        self.document = exporter.document
        self.finder = exporter.finder
        self.options = options
        self.root = root if options.scope != EVERYONE else None
        self.limited = False
        self.marriages = marriage_families(self.document)
        self.groups: list[tuple[str, tuple, list]] = []  # (Elternteil, andere Elternteile, Kinder) bei Nachfahren
        self.entries = self._collect()
        self.numbers = {entry.ref: entry.number for entry in self.entries}

    # ---- wer ins Buch kommt ----

    def _collect(self) -> list[Entry]:
        scope = self.options.scope
        if scope == ANCESTORS and self.root:
            slots = ancestor_slots(self.document, self.root, self.options.generations)
            entries, first = [], {}
            for number in sorted(slots):
                ref = slots[number]
                if ref in first:
                    first[ref].also.append(number)
                else:
                    first[ref] = Entry(number, ref, generation_of(number) + 1)
                    entries.append(first[ref])
            return entries
        if scope == DESCENDANTS and self.root:
            tree = descendant_tree(self.document, self.root, self.options.generations or 10 ** 6, MAX_BOOK_DESCENDANTS)
            self.limited = bool(tree and tree.limited)
            entries, seen, grouped, groups = [], set(), set(), {}
            for node in tree.nodes if tree else []:
                if node.ref in seen:
                    continue
                seen.add(node.ref)
                entries.append(Entry(len(entries) + 1, node.ref, node.generation))
                # Geschwistergruppen: je Elternteil im Baum, bei mehreren Partnern je Partner
                for child in node.children:
                    if child.ref not in grouped:
                        grouped.add(child.ref)
                        key = (node.ref, tuple(child.other_parents))
                        if key not in groups:
                            groups[key] = (node.ref, key[1], [])
                            self.groups.append(groups[key])
                        groups[key][2].append(child.ref)
            return entries
        people = sorted(self.exporter.people.values(), key=lambda person: person.sort_key)
        return [Entry(index, person.xref, 1) for index, person in enumerate(people, start=1)]

    def generations(self) -> list[tuple[int, list[Entry]]]:
        """Die Einträge nach Generation, in der gewählten Reihenfolge."""
        groups: dict[int, list[Entry]] = {}
        for entry in self.entries:
            groups.setdefault(entry.generation, []).append(entry)
        # Vorfahren: Generation 1 ist die jüngste; Nachfahren: Generation 1 ist die älteste.
        youngest_first = sorted(groups) if self.options.scope == ANCESTORS else sorted(groups, reverse=True)
        order = youngest_first[::-1] if self.options.oldest_first else youngest_first
        if self.options.scope == EVERYONE:
            order = sorted(groups)
        return [(generation, groups[generation]) for generation in order]

    def chapters(self) -> list[str]:
        wanted = self.options.chapters
        return [key for key, _label in CHAPTERS if key in wanted and (self.root or key not in NEEDS_ROOT)]

    # ---- Bausteine ----

    def _name(self, ref):
        return self.exporter.name(ref)

    def _ref(self, ref, with_name=True):
        """Name mit Nummer als Verweis, falls die Person im Buch steht."""
        number = self.numbers.get(ref)
        name = escape(self._name(ref)) if with_name else ""
        if number is None:
            return name
        link = f'<a href="#p{number}">Nr. {number}</a>'
        return f"{name} ({link})" if with_name else link

    def _life(self, ref):
        parts = [f"{sign} {value}" for sign, value in
                 (("*", self.exporter._event(ref, "BIRT")), ("†", self.exporter._event(ref, "DEAT"))) if value]
        return " · ".join(parts)

    def _role(self, entry):
        """Wessen Vater oder Mutter jemand ist, bei Vorfahren aus der Ahnennummer."""
        if self.options.scope != ANCESTORS or entry.number == 1:
            return ""
        roles = []
        for number in [entry.number] + entry.also:
            child = number // 2
            roles.append(f'{"Vater" if number % 2 == 0 else "Mutter"} von <a href="#p{self._first_number(child)}">Nr. {child}</a>')
        return "; ".join(roles)

    def _first_number(self, number):
        """Bei Ahnenschwund steht eine Person nur unter ihrer kleinsten Nummer."""
        for entry in self.entries:
            if number == entry.number or number in entry.also:
                return entry.number
        return number

    def _generation_title(self, generation, roman=False):
        count = f"{_roman(generation)}." if roman else f"{generation}."
        if self.options.scope == ANCESTORS:
            urs = generation - 3
            names = {1: "Hauptperson", 2: "Eltern", 3: "Großeltern"}
            label = names.get(generation, "Ur" + "ur" * (urs - 1) + "großeltern" if urs <= 3 else f"{urs}-fach Urgroßeltern")
            return f"{count} Generation · {label}"
        return f"{count} Generation"

    # ---- Kapitel ----

    def _cover(self):
        options, today = self.options, self.exporter.today
        parts = [f"<h1>{escape(options.title or 'Familienbuch')}</h1>"]
        if self.root:
            what = {ANCESTORS: "Vorfahren von", DESCENDANTS: "Nachfahren von"}[options.scope]
            parts.append(f'<p class="sub">{what} {escape(self._name(self.root))}</p>')
            parts.append(f'<p class="sub">{len(self.entries)} Personen in {len(self.generations())} Generationen</p>')
        else:
            parts.append(f'<p class="sub">{len(self.entries)} Personen</p>')
        if self.root and options.scope == ANCESTORS and "chart" not in options.chapters:
            parts.append(self._fan(min(options.generations or 5, 5)))
        meta = [f"Zusammengestellt von {escape(options.author)}" if options.author.strip() else "",
                f"Stand {today:%d.%m.%Y}", f"erstellt mit {APP_NAME}"]
        parts.append('<p class="meta">' + "<br>".join(text for text in meta if text) + "</p>")
        return '<section class="cover">' + "".join(parts) + "</section>"

    def _contents(self):
        items = "".join(f'<li><a href="#{key}">{escape(self._chapter_title(key))}</a></li>'
                        for key in self.chapters() if key != "contents")
        return f'<h2>Inhalt</h2><ul class="toc">{items}</ul>'

    def _chapter_title(self, key):
        text = self.options.style == TEXT
        if key == "people" and text:
            return {ANCESTORS: "Ahnenliste", DESCENDANTS: "Nachkommen"}.get(self.options.scope if self.root else "", "Personen")
        if key == "list" and text:
            return "Übersicht nach Generationen"
        if key == "list":
            return "Ahnenliste" if self.options.scope == ANCESTORS else "Nachfahrenliste"
        if key == "chart":
            return "Ahnenfächer" if self.options.scope == ANCESTORS else "Nachfahrenbaum"
        if key == "statistics":
            return "Statistik (ganze Datei)"
        return dict(CHAPTERS)[key]

    def _list(self):
        parts = [f"<h2>{self._chapter_title('list')}</h2>"]
        if self.options.scope == ANCESTORS:
            parts.append('<p class="note">Nummern nach Kekule: der Vater einer Person mit Nummer n hat 2n, die Mutter 2n+1.</p>')
        for generation, entries in self.generations():
            rows = []
            for entry in entries:
                numbers = ", ".join(str(number) for number in [entry.number] + entry.also)
                rows.append((numbers, self._name(entry.ref), self.exporter._event(entry.ref, "BIRT"),
                             self.exporter._event(entry.ref, "DEAT")))
            parts.append(f'<h3 class="generation">{escape(self._generation_title(generation))}</h3>'
                         + _table(("Nr.", "Name", "Geburt", "Tod"), rows))
        return "".join(parts)

    def _fan(self, generations):
        radius = 520
        wedges = fan_layout(self.document, self.root, generations, radius, char_width=5.6, line_height=12.5)
        if self.exporter.hide_living:
            for wedge in wedges:
                if wedge.xref and self.exporter.hidden(wedge.xref):
                    wedge.lines = [self.exporter.name(wedge.xref)]
        return fan_svg(wedges, radius, 9.5)

    def _chart(self):
        if self.options.scope == ANCESTORS:
            body = self._fan(min(self.options.generations or FAN_GENERATIONS, FAN_GENERATIONS))
        else:
            body = self.exporter.descendant_page(self.root, self.options.generations or 10 ** 6)[1]
        return f"<h2>{self._chapter_title('chart')}</h2>{body}"

    def _person(self, entry):
        ref, exporter = entry.ref, self.exporter
        numbers = ", ".join(str(number) for number in [entry.number] + entry.also)
        head = (f'<h3 id="p{entry.number}"><span class="number">Nr. {numbers}</span> · {escape(self._name(ref))}</h3>')
        if exporter.hidden(ref):
            return f'<div class="person">{head}<p>Die Angaben werden nicht angezeigt, weil die Person vermutlich noch lebt.</p></div>'
        person = exporter.people[ref]
        facts = [("Geburt", exporter._event(ref, "BIRT")), ("Taufe", exporter._event(ref, "CHR") or exporter._event(ref, "BAPM")),
                 ("Tod", exporter._event(ref, "DEAT")), ("Begräbnis", exporter._event(ref, "BURI")),
                 ("Geschlecht", {"M": "männlich", "F": "weiblich"}.get(person.sex, person.sex)),
                 ("Ehename", ", ".join(self._later_names(ref)[0])),
                 ("Später", ", ".join(self._later_names(ref)[1]))]
        rows = [(label, escape(value)) for label, value in facts if value]
        role = self._role(entry)
        if role:
            rows.insert(0, ("Stellung", role))
        relatives = [("Eltern", self.finder.parents.get(ref, [])),
                     ("Partner", self._partners(ref) + self._co_parents(ref)),
                     ("Kinder", self.finder.children.get(ref, []))]
        for label, refs in relatives:
            if not refs:
                continue
            lines = []
            for other in refs:
                text = self._ref(other)
                if label == "Partner" and not exporter.hidden(other):
                    married = ", ".join(value for value in (self.document.marriage_date(ref, other),
                                                            self.document.marriage_place(ref, other)) if value)
                    text += f" · ⚭ {escape(married)}" if married else ""
                    text += " · ohne Ehe" if other in self._co_parents(ref) else ""
                life = self._life(other)
                lines.append(text + (f" <small>{escape(life)}</small>" if life else ""))
            rows.append((label, "<br>".join(lines)))
        table = "<table><tbody>" + "".join(
            f'<tr><th style="width:110px">{escape(label)}</th><td>{value}</td></tr>' for label, value in rows) + "</tbody></table>"
        text = book_biography(person) if self.options.biographies else ""
        biography = f'<div class="biography" style="margin-top:6px">{_link_text(text)}</div>' if text else ""
        return f'<div class="person">{head}{table}{biography}</div>'

    def _people(self):
        parts = ["<h2>Personenblätter</h2>"]
        for generation, entries in self.generations():
            if self.options.scope != EVERYONE:
                parts.append(f'<div class="gen">{escape(self._generation_title(generation))}</div>')
            parts += [self._person(entry) for entry in entries]
        wrapper = "separate" if self.options.separate_pages else ""
        return f'<div class="{wrapper}">' + "".join(parts) + "</div>"

    def _names(self):
        shown = [entry for entry in self.entries if not self.exporter.hidden(entry.ref)]
        # (Nachname, Vorname, Nummer, Zusatz): jede Person unter dem Geburtsnamen, verheiratete Frauen auch unter dem Ehenamen
        rows = []
        for entry in shown:
            first, surname = self.exporter.people[entry.ref].name_parts
            first = " ".join(word.rstrip("*") for word in first.split())
            rows.append((surname, first, entry, ""))
            for married in self._married_list(entry.ref):
                rows.append((married, first, entry, f"geb. {surname}" if surname else ""))
        rows.sort(key=lambda row: (_fold(row[0] or "~"), _fold(row[1]), row[2].number))
        parts, current = ["<h2>Namensverzeichnis</h2>", '<div class="index">'], None
        for surname, first, entry, extra in rows:
            if (surname or "ohne Nachnamen") != current:
                current = surname or "ohne Nachnamen"
                parts.append(f"<h3>{escape(current)}</h3>")
            life = "" if extra else self._life(entry.ref)
            parts.append(f'<p>{escape(first or "?")}{", " + escape(extra) if extra else ""} '
                         f'<a href="#p{entry.number}">Nr. {entry.number}</a>'
                         + (f" <small>{escape(life)}</small>" if life else "") + "</p>")
        parts.append("</div>")
        hidden = len(self.entries) - len(shown)
        if hidden:
            parts.append(f'<p class="note">{Exporter._hidden_note(hidden)}</p>')
        return "".join(parts)

    def _places(self):
        """Je Ort die Personen alphabetisch, jede mit ihren Ereignissen dort: Falkenried, Heinrich 5: * 9.8.1839, † 1911."""
        places: dict[str, dict] = {}
        families: dict[str, list] = {}
        for family in self.document.families:
            partners = family.refs("HUSB") + family.refs("WIFE")
            if any(self.exporter.hidden(x) for x in partners if x in self.exporter.people):
                continue
            for partner in partners:  # die Heirat gehört zu beiden Partnern, die im Buch stehen
                if partner in self.numbers:
                    families.setdefault(partner, []).append(family)
        for entry in self.entries:
            if self.exporter.hidden(entry.ref):
                continue
            person = self.exporter.people[entry.ref]
            events = [(event, PERSON_EVENTS[event.tag]) for event in person.record.children if event.tag in PERSON_EVENTS]
            for family in families.get(entry.ref, []):
                events += [(event, FAMILY_EVENTS[event.tag]) for event in family.record.children if event.tag in FAMILY_EVENTS]
            for event, kind in events:
                line = event.first("PLAC")
                place = line.value.strip() if line else ""
                if not place:
                    continue
                date_line = event.first("DATE")
                when = date_line.value.strip() if date_line else ""
                places.setdefault(place, {}).setdefault(entry.number, (entry, []))[1].append((_year(when), kind, when))
        parts = ["<h2>Ortsverzeichnis</h2>", '<div class="index">']
        for place in sorted(places, key=_fold):
            parts.append(f"<h3>{escape(place)}</h3>")
            people = sorted(places[place].values(), key=lambda item: (
                _fold(self.exporter.people[item[0].ref].name_parts[1] or "~"),
                _fold(self.exporter.people[item[0].ref].name_parts[0]), item[0].number))
            for entry, events in people:
                events.sort(key=lambda event: (event[0] is None, event[0] or 0))
                facts = ", ".join(f"{EVENT_SIGNS.get(kind, kind)} {german_date(when) or '…'}" for _year, kind, when in events)
                first, surname = self.exporter.people[entry.ref].name_parts
                first = " ".join(word.rstrip("*") for word in first.split()) or "…"
                name = f"{surname}, {first}" if surname else first
                parts.append(f'<p>{escape(name)} <a href="#p{entry.number}">{entry.number}</a>: {escape(facts)}</p>')
        parts.append("</div>")
        if not places:
            parts.insert(1, '<p class="note">Keine Orte angegeben.</p>')
        return "".join(parts)

    def _statistics(self):
        return f"<h2>{self._chapter_title('statistics')}</h2>" + self.exporter.statistics_page()[1]

    def _later_names(self, ref) -> tuple[list[str], list[str]]:
        """Spätere Nachnamen: (durch Heirat, aus anderem Grund).

        „verh.“ nur bei Frauen: die Nachnamen der Ehemänner in zeitlicher Folge, dazu ein eingetragener
        späterer Name (_MARN), auch wenn der Ehemann in der Datei fehlt. Gleicht dieser Name dem Namen
        des Vaters oder eines Stiefvaters, wurde er von dort übernommen und steht als „später“;
        ebenso jeder eingetragene spätere Name bei Männern."""
        person = self.exporter.people[ref]
        own = person.name_parts[1].strip().casefold()
        recorded = person.married_name.strip()
        married, other = [], []
        if person.sex.upper() == "F":
            married = [self.exporter.people[x].name_parts[1].strip() for x in self._partners(ref)
                       if x in self.exporter.people and not self.exporter.hidden(x)]
        if recorded and recorded.casefold() not in {name.casefold() for name in married}:
            from_father = recorded.casefold() in self._father_names(ref)
            (married if person.sex.upper() == "F" and not from_father else other).append(recorded)
        clean = lambda names: [name for name in dict.fromkeys(names) if name and name.casefold() != own]
        return clean(married), clean(other)

    def _father_names(self, ref) -> set[str]:
        """Nachnamen von Vater und Stiefvätern (weitere Ehemänner der Mutter), klein geschrieben."""
        people, names = self.exporter.people, set()
        for parent in self.finder.parents.get(ref, []):
            if parent not in people:
                continue
            if people[parent].sex.upper() != "F":
                names.add(people[parent].name_parts[1].strip().casefold())
            else:
                names.update(people[x].name_parts[1].strip().casefold()
                             for x in self.finder.partners.get(parent, []) if x in people)
        return names - {""}

    def _married_list(self, ref) -> list[str]:
        married, other = self._later_names(ref)
        return other + married

    def married_names(self, ref) -> str:
        return ", ".join(self._married_list(ref))

    def _name_change_text(self, ref) -> str:
        married, other = self._later_names(ref)
        # zeitlich: zuerst der angenommene Name (etwa des Stiefvaters), dann die Ehenamen
        parts = ([f"später {', '.join(other)}"] if other else []) + ([f"verh. {', '.join(married)}"] if married else [])
        return escape(", ".join(parts))

    # ---- Fließtext wie in genealogischen Sammelwerken ----

    def _given_html(self, ref):
        """Vornamen, der Rufname gesperrt (gekennzeichnet mit * dahinter oder in _RUFNAME)."""
        given = self.exporter.people[ref].name_parts[0]
        line = self.exporter.people[ref].record.first("NAME")
        marked = line.first("_RUFNAME") if line else None
        call = marked.value.strip().casefold() if marked else ""
        words = []
        for word in given.split():
            plain = word.rstrip("*")
            spaced = word.endswith("*") or (call and plain.casefold() == call)
            words.append(f'<span class="ruf">{escape(plain)}</span>' if spaced else escape(plain))
        return " ".join(words) or "…"

    def _plain_given(self, ref):
        if self.exporter.hidden(ref):
            return self.exporter.name(ref)
        return " ".join(word.rstrip("*") for word in self.exporter.people[ref].name_parts[0].split()) or "…"

    def _text_name(self, ref, surname_first=True, show_surname=True):
        if self.exporter.hidden(ref):
            return escape(self.exporter.name(ref))
        surname = self.exporter.people[ref].name_parts[1]
        given = self._given_html(ref)
        if not surname or not show_surname:
            return given
        return f"<b>{escape(surname)},</b> {given}" if surname_first else f"{given} <b>{escape(surname)}</b>"

    @staticmethod
    def _happening(sign, line):
        """„* Datum Ort“; ein fehlendes Datum als „…“, ein fehlender Ort entfällt."""
        if line is None:
            return f"{sign} …"
        place_line, date_line = line.first("PLAC"), line.first("DATE")
        place = place_line.value.strip() if place_line else ""
        when = german_date(date_line.value) if date_line else ""
        return " ".join(part for part in (sign, escape(when or "…"), escape(place)) if part)

    def _life_text(self, ref):
        """Geburt, Taufe, Beruf, Tod, Begräbnis einer (nicht ausgeblendeten) Person."""
        record = self.exporter.people[ref].record
        parts = [self._happening("*", record.first("BIRT"))]
        baptism = record.first("CHR") or record.first("BAPM")
        if baptism is not None:
            parts.append(self._happening("~", baptism))
        work = ", ".join(line.value.strip() for line in record.all("OCCU") if line.value.strip())
        homes = [line.first("PLAC").value.strip() for line in record.all("RESI") if line.first("PLAC") and line.first("PLAC").value.strip()]
        if work or homes:
            parts.append(escape(" ".join(part for part in (work, homes[-1] if homes else "") if part)
                                if work else f"wohnhaft {homes[-1]}"))
        death = record.first("DEAT")
        if death is not None or not self.exporter.is_living(ref):
            parts.append(self._happening("†", death))
        burial = record.first("BURI") or record.first("CREM")
        if burial is not None:
            parts.append(self._happening("□", burial))
        return parts

    def _partners(self, ref) -> list[str]:
        """Ehepartner in zeitlicher Folge: nach Heiratsdatum, ersatzweise nach der Geburt des ersten Kindes.
        Ehen ohne jedes Datum bleiben in der Reihenfolge der Datei und stehen am Ende."""
        partners = [x for x in self.finder.partners.get(ref, []) if self._married(ref, x)]
        if len(partners) < 2:
            return list(partners)

        def when(partner):
            for family in self.document.families:
                spouses = family.refs("HUSB") + family.refs("WIFE")
                if ref not in spouses or partner not in spouses:
                    continue
                marriage = family.record.first("MARR")
                date_line = marriage.first("DATE") if marriage else None
                found = date_range(date_line.value) if date_line else None
                if found and found[0] != float("-inf"):
                    return found[0]
                births = [date_range(self.exporter.people[child].event_value("BIRT", "DATE"))
                          for child in family.refs("CHIL") if child in self.exporter.people]
                known = [birth[0] for birth in births if birth and birth[0] != float("-inf")]
                if known:
                    return min(known)
            return float("inf")

        return sorted(partners, key=when)

    def _marriage_line(self, ref, partner):
        for family in self.document.families:
            spouses = family.refs("HUSB") + family.refs("WIFE")
            if ref in spouses and partner in spouses:
                return family.record.first("MARR")
        return None

    def _marriages(self, ref):
        partners = self._partners(ref)
        texts = []
        for index, partner in enumerate(partners, start=1):
            count = f"{_roman(index)}. " if len(partners) > 1 else ""
            if self.exporter.hidden(partner):
                texts.append(f"∞ {count}{escape(self.exporter.name(partner))}")
                continue
            happening = self._happening("∞", self._marriage_line(ref, partner))
            text = happening.replace("∞ ", f"∞ {count}", 1) + " " + self._text_name(partner, surname_first=False)
            number = self.numbers.get(partner)
            if number is not None:
                text += f' (<a href="#p{number}">{number}</a>)'
            else:
                text = ", ".join([text] + [part for part in self._life_text(partner) if part.startswith(("*", "†", "□"))])
            texts.append(text)
        # Eltern gemeinsamer Kinder ohne Beziehung: als Partner oder Partnerin, ohne ∞
        for other in self._co_parents(ref):
            word = "Partnerin" if self.exporter.people[other].sex.upper() == "F" else "Partner"
            if self.exporter.hidden(other):
                texts.append(f"{word}: {escape(self.exporter.name(other))}")
                continue
            text = f"{word}: " + self._text_name(other, surname_first=False)
            number = self.numbers.get(other)
            if number is not None:
                text += f' (<a href="#p{number}">{number}</a>)'
            else:
                text = ", ".join([text] + [part for part in self._life_text(other) if part.startswith(("*", "†", "□"))])
            texts.append(text)
        return texts

    def _married(self, ref, partner) -> bool:
        return any(family.xref in self.marriages for family in self.document.families
                   if ref in family.refs("HUSB") + family.refs("WIFE") and partner in family.refs("HUSB") + family.refs("WIFE"))

    def _co_parents(self, ref) -> list[str]:
        """Partner ohne Ehe: Paare ohne Heiratseintrag (wo die Datei Heiraten verlässlich einträgt) und Eltern
        gemeinsamer Kinder, deren Beziehung gelöscht wurde."""
        married = set(self._partners(ref))
        found = []
        for family in self.document.families:
            spouses = family.refs("HUSB") + family.refs("WIFE")
            if ref not in spouses or family.xref in self.marriages:
                continue
            found += [x for x in spouses if x != ref and x in self.exporter.people and x not in married]
        return list(dict.fromkeys(found))

    def _children_note(self, ref):
        children = self.finder.children.get(ref, [])
        numbers = sorted(self.numbers[child] for child in children if child in self.numbers)
        if not numbers:
            # kein „kinderlos“: dass keine Kinder eingetragen sind, heißt nicht, dass es keine gab
            return ""
        if len(numbers) == 1:
            child = next(child for child in children if self.numbers.get(child) == numbers[0])
            sex = self.exporter.people[child].sex.upper()
            label = {"M": "Sohn", "F": "Tochter"}.get(sex, "Kind")
        else:
            label = "Kinder"
        return f"{label}: " + _number_range(numbers)

    def _parents_note(self, ref):
        parents = [x for x in self.finder.parents.get(ref, []) if x in self.numbers]
        if not parents:
            return ""
        sex = self.exporter.people[ref].sex.upper()
        word = {"M": "Sohn", "F": "Tochter"}.get(sex, "Kind")
        names = " und ".join(f'{escape(self._name(x))} (<a href="#p{self.numbers[x]}">{self.numbers[x]}</a>)' for x in parents)
        return f"{word} von {names}"

    def _role_text(self, entry):
        if entry.number == 1:
            return ""
        return " und ".join(f'{"Vater" if number % 2 == 0 else "Mutter"} von <a href="#p{self._first_number(number // 2)}">{number // 2}</a>'
                            for number in [entry.number] + entry.also)

    def _text_entry(self, entry, show_surname=True):
        ref = entry.ref
        numbers = ".<br>".join(str(number) for number in [entry.number] + entry.also)
        head = f'<span class="nr" id="p{entry.number}">{numbers}.</span>'
        if self.exporter.hidden(ref):
            note = self._children_note(ref) if self.options.scope != ANCESTORS else self._role_text(entry)
            return (f'<p class="entry">{head}{escape(self.exporter.name(ref))}'
                    f'{"; " + note if note else ""}</p>')
        surname_first = self.options.scope != DESCENDANTS or show_surname
        changed = self._name_change_text(ref)
        text = ", ".join([self._text_name(ref, surname_first=True, show_surname=surname_first)]
                         + ([changed] if changed else []) + self._life_text(ref) + self._marriages(ref))
        if self.options.scope == ANCESTORS:
            note = self._role_text(entry)
        else:
            note = "; ".join(part for part in (self._parents_note(ref) if self.options.scope == EVERYONE else "",
                                               self._children_note(ref)) if part)
        if note:
            text += "; " + note
        parts = [f'<p class="entry">{head}{text}</p>']
        paragraphs = [paragraph.strip() for paragraph in re.split(r"\n\s*\n", book_biography(self.exporter.people[ref])
                                                                 if self.options.biographies else "")
                      if paragraph.strip()]
        # eine Leerzeile zwischen den Lebensdaten und der Biografie
        parts += [f'<p class="more{" first" if index == 0 else ""}">{_link_text(paragraph)}</p>'
                  for index, paragraph in enumerate(paragraphs)]
        return "".join(parts)

    def _group_title(self, parent, others, refs):
        sexes = {self.exporter.people[ref].sex.upper() for ref in refs}
        one = len(refs) == 1
        if sexes == {"M"}:
            word = "Einziger Sohn" if one else "Söhne"
        elif sexes == {"F"}:
            word = "Einzige Tochter" if one else "Töchter"
        else:
            word = "Einziges Kind" if one else "Kinder"
        title = f"{word} von {escape(self._plain_given(parent))} {self.numbers[parent]}"
        if not others and self.exporter.people[parent].sex.upper() == "F":
            # Bei einer Tochter erklärt der Vater, warum die Kinder anders heißen.
            others = [x for x in self.finder.parents.get(refs[0], []) if x != parent]
        if others:
            title += " und " + " und ".join(escape(self._name(other)) for other in others)
        return title + ":"

    def _text(self):
        scope = self.options.scope if self.root else EVERYONE
        by_ref = {entry.ref: entry for entry in self.entries}
        parts = [f"<h2>{self._chapter_title('people')}</h2>"]
        if scope == ANCESTORS:
            parts.append('<p class="note">Nummern nach Kekule: der Vater einer Person mit Nummer n hat 2n, die Mutter 2n+1. '
                         '* geboren, ~ getauft, ∞ verheiratet, † gestorben, □ begraben, … unbekannt.</p>')
            for generation, entries in self.generations():
                parts.append(f'<div class="gen">{escape(self._generation_title(generation, roman=True))}</div>')
                parts += [self._text_entry(entry) for entry in entries]
        elif scope == DESCENDANTS:
            parts.append('<p class="note">* geboren, ~ getauft, ∞ verheiratet, † gestorben, □ begraben, … unbekannt.</p>')
            if self.limited:
                parts.append(f'<p class="note">Gekürzt: es werden höchstens {MAX_BOOK_DESCENDANTS} Nachfahren aufgeführt.</p>')
            blocks: dict[int, list[str]] = {1: [self._text_entry(by_ref[self.root])]}
            for parent, others, refs in self.groups:
                children = [by_ref[ref] for ref in refs if ref in by_ref and by_ref[ref].generation > 1]
                children = [entry for entry in children if self._group_of(entry.ref) == (parent, others)]
                if not children:
                    continue
                surname = self.exporter.people[parent].name_parts[1]
                block = [f'<div class="group">{self._group_title(parent, others, [entry.ref for entry in children])}</div>']
                block += [self._text_entry(entry, show_surname=self._surname_in_front(entry.ref, surname))
                          for entry in children]
                blocks.setdefault(children[0].generation, []).extend(block)
            for generation, _entries in self.generations():
                parts += blocks.get(generation, [])
        else:
            parts.append('<p class="note">* geboren, ~ getauft, ∞ verheiratet, † gestorben, □ begraben, … unbekannt.</p>')
            parts += [self._text_entry(entry) for entry in self.entries]
        return '<div class="text">' + "".join(parts) + "</div>"

    def _surname_in_front(self, ref, parent_surname) -> bool:
        """Bei Nachkommen steht der Nachname vorne, wenn er sich vom Elternteil unterscheidet, oder wenn das Kind
        genau den Namen der Mutter trägt, obwohl ein Vater oder Stiefvater mit anderem Namen bekannt ist
        (etwa unehelich oder die Eltern waren nicht verheiratet)."""
        people = self.exporter.people
        surname = people[ref].name_parts[1].strip()
        if surname != parent_surname.strip():
            return True
        mothers = [x for x in self.finder.parents.get(ref, []) if x in people and people[x].sex.upper() == "F"]
        fathers = self._father_names(ref)
        return (bool(surname) and any(people[x].name_parts[1].strip() == surname for x in mothers)
                and bool(fathers) and surname.casefold() not in fathers)

    def _group_of(self, ref):
        return next(((parent, others) for parent, others, refs in self.groups if ref in refs), None)

    # ---- das ganze Buch ----

    def html(self, print_now: bool = False) -> str:
        people = self._text if self.options.style == TEXT else self._people
        builders = {"contents": self._contents, "list": self._list, "chart": self._chart, "people": people,
                    "names": self._names, "places": self._places, "statistics": self._statistics}
        body = [self._cover()] + [f'<section class="chapter" id="{key}">{builders[key]()}</section>' for key in self.chapters()]
        script = "<script>addEventListener('load', () => print())</script>" if print_now else ""
        title = escape(self.options.title or "Familienbuch")
        return (f'<!DOCTYPE html>\n<html lang="de"><head><meta charset="utf-8"><title>{title}</title>'
                f"<style>{STYLE}{BOOK_STYLE}{self._page_style()}</style></head><body>{''.join(body)}{script}</body></html>\n")

    def _page_style(self):
        """Kolumnentitel oben und Seitenzahl unten; die Titelseite bleibt frei."""
        title = (self.options.title or "Familienbuch").replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\3C ")
        title = title.replace("\n", " ")
        return ('@page { margin: 18mm 16mm; @top-center { content: "%s"; font: 9pt "Palatino Linotype", Georgia, serif; '
                'color: #475569; } @bottom-center { content: counter(page); font: 9pt "Palatino Linotype", Georgia, serif; } }'
                "@page :first { @top-center { content: none; } @bottom-center { content: none; } }" % title)


def family_book(exporter: Exporter, root: str | None, options: BookOptions, print_now: bool = False) -> str:
    return FamilyBook(exporter, root, options).html(print_now)


def default_title(exporter: Exporter, root: str | None) -> str:
    person = exporter.people.get(root) if root else None
    surname = person.name_parts[1] if person else ""
    return f"Familie {surname}" if surname else "Familienbuch"


MONTH_NAMES = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
               "November", "Dezember")
GEDCOM_MONTHS = {name: number for number, name in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1)}


def _simple_date(text: str) -> str:
    words = text.split()
    if len(words) == 3 and words[0].isdigit() and words[1].upper() in GEDCOM_MONTHS:
        return f"{int(words[0])}.{GEDCOM_MONTHS[words[1].upper()]}.{words[2]}"
    if len(words) == 2 and words[0].upper() in GEDCOM_MONTHS:
        return f"{MONTH_NAMES[GEDCOM_MONTHS[words[0].upper()] - 1]} {words[1]}"
    return text


def german_date(text: str) -> str:
    """GEDCOM-Datum in deutscher Schreibweise: 9 AUG 1839 -> 9.8.1839, ABT 1565 -> (1565), BEF 1645 -> vor 1645."""
    text = re.sub(r"@#D[A-Z ]+@\s*", "", text.strip(), flags=re.IGNORECASE)
    if not text:
        return ""
    match = re.fullmatch(r"\((.*)\)", text)
    if match:
        return match.group(1).strip()
    match = re.fullmatch(r"INT\s+(.*?)\s*(\(.*\))?", text, re.IGNORECASE)
    if match:
        return german_date(match.group(1))
    match = re.fullmatch(r"BET\s+(.+?)\s+AND\s+(.+)", text, re.IGNORECASE) or \
        re.fullmatch(r"FROM\s+(.+?)\s+TO\s+(.+)", text, re.IGNORECASE)
    if match:
        return f"{_simple_date(match.group(1))}–{_simple_date(match.group(2))}"
    match = re.fullmatch(r"(ABT|EST|CAL|BEF|AFT|FROM|TO)\.?\s+(.+)", text, re.IGNORECASE)
    if match:
        word, rest = match.group(1).upper(), _simple_date(match.group(2))
        return {"BEF": f"vor {rest}", "AFT": f"nach {rest}", "FROM": f"ab {rest}", "TO": f"bis {rest}"}.get(word, f"({rest})")
    return _simple_date(text)


def _roman(number: int) -> str:
    result = ""
    for value, letters in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
                           (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while number >= value:
            result += letters
            number -= value
    return result


def _number_range(numbers: list[int]) -> str:
    """276, 277, 278 -> 276–278; Lücken werden einzeln genannt."""
    runs, start = [], numbers[0]
    for previous, current in zip(numbers, numbers[1:] + [None]):
        if current != previous + 1:
            runs.append(str(start) if start == previous else f"{start}–{previous}")
            start = current
    return ", ".join(runs)


# Kategorien aus WikiTree und Wikis, z. B. [[Category: Familie Muster]] oder [[Kategorie:…]]
CATEGORY = re.compile(r"\[\[\s*(?:category|kategorie)\s*:[^\]]*\]\]", re.IGNORECASE)


def book_biography(person) -> str:
    """Die Biografie für das Buch: ohne Kategorie-Einträge und die Leerzeilen, die sie hinterlassen."""
    if not person.biography.strip():
        return ""
    text = CATEGORY.sub("", person.display_biography)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def ancestor_slots(document, xref: str, generations: int | None) -> dict[int, str]:
    """Ahnennummer (Kekule) -> Person, Generation für Generation; None: so weit die Daten reichen.

    Kommt eine Person mehrfach vor (Ahnenschwund), werden ihre Vorfahren nur unter der kleinsten Nummer
    weitergeführt; das hält auch sehr tiefe Stammbäume klein und verhindert Schleifen."""
    known = {person.xref for person in document.persons}
    if xref not in known:
        return {}
    links = parent_links(document)
    slots, expanded, queue, cursor = {1: xref}, {xref}, [1], 0
    while cursor < len(queue):
        number = queue[cursor]
        cursor += 1
        if generations and generation_of(number) + 1 >= generations:
            continue
        for offset, parent in enumerate(links.get(slots[number], (None, None))):
            if parent in known:
                slots[2 * number + offset] = parent
                if parent not in expanded:
                    expanded.add(parent)
                    queue.append(2 * number + offset)
    return slots

