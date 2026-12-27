"""Druckseiten (HTML) und Tabellen (CSV) aus GEDCOM-Daten erzeugen."""
import csv
import io
import textwrap
from datetime import date
from html import escape

from birthdays import MAX_AGE, MONTHS, collect_birthdays
from checks import MIN_PARENT_AGE, check_document, date_range
from descendants import arrange, descendant_tree, node_notes, tree_summary
from gedcom import APP_NAME, GedcomDocument, find_web_links
from relationship import RelationshipFinder
from stats import collect_statistics

HIDDEN_NAME = "Lebende Person"
# Größere Nachfahrenbäume wären auf einer Seite unlesbar und werden als Liste gedruckt.
MAX_TREE_ROWS = 32
MAX_LISTED_DESCENDANTS = 3000
STYLE = """
@page { margin: 12mm; }
body { font: 11pt "Segoe UI", Arial, sans-serif; color: #1f2937; margin: 24px auto; max-width: 1200px; padding: 0 16px; }
h1 { font-size: 18pt; margin: 0 0 2px; } h2 { font-size: 13pt; margin: 18px 0 6px; break-after: avoid; }
.note { color: #596579; font-size: 9pt; margin: 2px 0 14px; }
table { border-collapse: collapse; width: 100%; } thead { display: table-header-group; } tr { break-inside: avoid; }
th, td { text-align: left; vertical-align: top; padding: 4px 8px; border-bottom: 1px solid #cbd5e1; overflow-wrap: anywhere; }
th { background: #eef2f7; overflow-wrap: normal; } .biography { white-space: pre-wrap; overflow-wrap: anywhere; }
.descendant { margin: 0 0 5px; break-inside: avoid; } .descendant small { color: #596579; font-size: 9pt; }
svg { display: block; width: 100%; height: auto; }
@media print { body { margin: 0; padding: 0; max-width: none; } svg { max-height: calc(100vh - 34mm); } }
"""


class Exporter:
    """Bereitet Inhalte auf; hide_living blendet vermutlich lebende Personen aus."""

    def __init__(self, document: GedcomDocument, today: date, hide_living: bool = False):
        self.document = document
        self.today = today
        self.hide_living = hide_living
        self.finder = RelationshipFinder(document)
        self.finder._name = self.name
        self.people = self.finder.people
        self._latest_births: dict[str, float] = {}

    def is_living(self, ref: str) -> bool:
        """Im Zweifel gilt eine Person als lebend, damit nichts versehentlich weitergegeben wird."""
        if any(self.people[ref].record.first(tag) for tag in ("DEAT", "BURI", "CREM")):
            return False
        return self.today.year + 1 - self._latest_birth(ref) <= MAX_AGE + 1

    def _latest_birth(self, ref, depth=0):
        """Spätestes mögliches Geburtsjahr, notfalls aus den Geburtsdaten der Nachkommen geschätzt."""
        if ref in self._latest_births:
            return self._latest_births[ref]
        own = date_range(self.people[ref].event_value("BIRT", "DATE"))
        latest = own[1] if own else float("inf")
        if latest == float("inf") and depth < 40:
            self._latest_births[ref] = latest  # verhindert Endlosschleifen bei fehlerhaften Kreisen
            latest = min(
                (self._latest_birth(child, depth + 1) - MIN_PARENT_AGE for child in self.finder.children.get(ref, [])),
                default=latest,
            )
        self._latest_births[ref] = latest
        return latest

    def hidden(self, ref: str) -> bool:
        return self.hide_living and self.is_living(ref)

    def name(self, ref: str) -> str:
        return HIDDEN_NAME if self.hidden(ref) else self.people[ref].given_first_name

    def _event(self, ref, event):
        if self.hidden(ref):
            return ""
        values = (self.people[ref].event_value(event, "DATE"), self.people[ref].event_value(event, "PLAC"))
        return ", ".join(value.strip() for value in values if value.strip())

    # ---- Druckseiten ----

    def person_page(self, ref: str) -> tuple[str, str]:
        title = self.name(ref)
        if self.hidden(ref):
            return title, "<p>Die Angaben zu dieser Person werden nicht angezeigt, weil sie vermutlich noch lebt.</p>"
        person = self.people[ref]
        facts = [("Geburt", self._event(ref, "BIRT")), ("Tod", self._event(ref, "DEAT")),
                 ("Geschlecht", {"M": "männlich", "F": "weiblich"}.get(person.sex, person.sex)),
                 ("Ehename", person.married_name), ("Kennung", ref.strip("@"))]
        parts = [_table((), [(label, value) for label, value in facts if value])]
        for heading, refs in (("Eltern", self.finder.parents.get(ref, [])),
                              ("Partner", self.finder.partners.get(ref, [])),
                              ("Kinder", self.finder.children.get(ref, []))):
            if not refs:
                continue
            columns, rows = ["Name", "Geburt", "Tod"], [[self.name(x), self._event(x, "BIRT"), self._event(x, "DEAT")] for x in refs]
            if heading == "Partner":
                columns.append("Hochzeit")
                for row, partner in zip(rows, refs):
                    details = (self.document.marriage_date(ref, partner), self.document.marriage_place(ref, partner))
                    row.append("" if self.hidden(partner) else ", ".join(value for value in details if value))
            parts.append(f"<h2>{heading}</h2>" + _table(columns, rows))
        if person.biography.strip():
            parts.append(f'<h2>Biografie</h2><div class="biography">{_link_text(person.display_biography.strip())}</div>')
        return title, "".join(parts)

    def ancestor_page(self, ref: str, generations: int) -> tuple[str, str]:
        levels, edges = self.document.ancestor_tree(ref, generations)
        parents = {}
        for generation, pairs in enumerate(edges):
            for child, parent in pairs:
                parents.setdefault((generation, child), []).append((generation + 1, parent))
        box_width, box_height, column, pitch = 172, 62, 196, 70
        rows = {}
        next_row = 0

        def place(node):
            nonlocal next_row
            above = parents.get(node, [])
            if above:
                rows[node] = sum(place(parent) for parent in above) / len(above)
            else:
                rows[node] = next_row
                next_row += 1
            return rows[node]

        place((0, 0))
        lines, boxes = [], []
        for node, row in rows.items():
            x, y = 2 + node[0] * column, 2 + row * pitch
            middle = y + box_height / 2
            for parent in parents.get(node, []):
                other = 2 + rows[parent] * pitch + box_height / 2
                lines.append(f'<path d="M{x + box_width} {middle:.1f}h12V{other:.1f}h12" fill="none" stroke="#94a3b8" stroke-width="1.5"/>')
            boxes.append(self._tree_box(levels[node[0]][node[1]], x, y, box_width, box_height, node == (0, 0)))
        width, height = len(levels) * column - (column - box_width) + 4, next_row * pitch
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" style="max-width:{width}px" '
               f'font-family="Segoe UI, Arial, sans-serif">{"".join(lines + boxes)}</svg>')
        return "Vorfahren einer lebenden Person" if self.hidden(ref) else f"Vorfahren von {self.name(ref)}", svg

    def descendant_page(self, ref: str, generations: int) -> tuple[str, str]:
        title = "Nachfahren einer lebenden Person" if self.hidden(ref) else f"Nachfahren von {self.name(ref)}"
        tree = descendant_tree(self.document, ref, generations, MAX_LISTED_DESCENDANTS)
        note = f'<p class="note">{escape(tree_summary(tree))}</p>'
        placed, count = arrange(tree.root)
        if count > MAX_TREE_ROWS:
            return title, note + self._descendant_list(tree.root)
        box_width, box_height, column, pitch = 172, 88, 196, 96
        rows = {id(node): row for node, row in placed}
        lines, boxes = [], []
        for node, row in placed:
            x, y = 2 + (node.generation - 1) * column, 2 + row * pitch
            middle = y + box_height / 2
            for child in node.children:
                other = 2 + rows[id(child)] * pitch + box_height / 2
                lines.append(f'<path d="M{x + box_width} {middle:.1f}h12V{other:.1f}h12" fill="none" stroke="#94a3b8" stroke-width="1.5"/>')
            boxes.append(self._tree_box(node.ref, x, y, box_width, box_height, node is tree.root, self._notes(node)))
        levels = max(node.generation for node, _row in placed)
        width, height = levels * column - (column - box_width) + 4, count * pitch
        return title, note + (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" style="max-width:{width}px" '
            f'font-family="Segoe UI, Arial, sans-serif">{"".join(lines + boxes)}</svg>')

    def _notes(self, node):
        notes = node_notes(node, self.name, lambda ref: self.people[ref].sex)
        # Der Partner könnte sonst verraten, wer die ausgeblendete Person ist.
        return [text for text in notes if not (self.hidden(node.ref) and text.startswith("⚭"))]

    def _descendant_list(self, root):
        parts, waiting = [], [(root, "")]
        while waiting:
            node, number = waiting.pop()
            facts = [f"{sign} {value}" for sign, value in (("*", self._event(node.ref, "BIRT")), ("†", self._event(node.ref, "DEAT"))) if value]
            details = " · ".join(facts + self._notes(node))
            parts.append(f'<p class="descendant" style="margin-left:{min(node.generation - 1, 12) * 5}mm">{number} '
                         f'<b>{escape(self.name(node.ref))}</b>{"<br><small>" + escape(details) + "</small>" if details else ""}</p>')
            waiting += reversed([(child, f"{number}{index}.") for index, child in enumerate(node.children, start=1)])
        return "".join(parts)

    def _tree_box(self, ref, x, y, width, height, selected, notes=None):
        hidden = self.hidden(ref)
        lines = [(text, "bold", 11, "#1f2937") for text in _shorten(self.name(ref), 25, 2)]
        if not hidden:
            person = self.people[ref]
            dates = "  ".join(f"{sign} {value}" for sign, value in
                              (("*", person.event_value("BIRT", "DATE")), ("†", person.event_value("DEAT", "DATE"))) if value)
            for text in (dates, person.event_value("BIRT", "PLAC") if notes is None else ""):
                lines += [(part, "normal", 10, "#475569") for part in _shorten(text, 33, 1)]
        for text in notes or ():
            lines += [(part, "normal", 10, "#475569") for part in _shorten(text, 33, 1)]
        top = y + (height - len(lines) * 13) / 2 + 10
        content = "".join(
            f'<text x="{x + width / 2}" y="{top + index * 13:.1f}" text-anchor="middle" font-size="{size}" '
            f'font-weight="{weight}" fill="{color}">{escape(text)}</text>'
            for index, (text, weight, size, color) in enumerate(lines)
        )
        return (f'<rect x="{x}" y="{y:.1f}" width="{width}" height="{height}" rx="4" '
                f'fill="{"#dbeafe" if selected else "#fff"}" stroke="{"#2563eb" if selected else "#9aa7b8"}"/>{content}')

    def relationship_page(self, first: str, second: str) -> tuple[str, str]:
        title = f"{self.name(first)} und {self.name(second)}"
        found = self.finder.find(first, second)
        if found is None:
            return title, "<p>Keine Verbindung gefunden.</p>"
        rows = [["", self.name(first), self._event(first, "BIRT"), self._event(first, "DEAT")]]
        for step, ref in zip(found.steps, found.path[1:]):
            rows.append([f"↓ {self.finder.step_label(step, ref)}", self.name(ref), self._event(ref, "BIRT"), self._event(ref, "DEAT")])
        details = "".join(f"<p>{escape(text)}</p>" for text in found.details)
        return title, f"<h2>{escape(found.title)}</h2>{details}{_table(('Schritt', 'Name', 'Geburt', 'Tod'), rows)}"

    # ---- Listen: Titel, Spalten, Zeilen, Hinweis ----

    def birthday_list(self, month: int, include_deceased: bool):
        items, _undated = collect_birthdays(self.document, self.today, include_deceased)
        items = [item for item in items if month in (0, item.month)]
        shown = [item for item in items if not self.hidden(item.person.xref)]
        rows = [[f"{item.day}. {MONTHS[item.month - 1]}", item.person.given_first_name, item.year or "", item.age_text] for item in shown]
        title = f"Geburtstage im {MONTHS[month - 1]}" if month else "Geburtstage im ganzen Jahr"
        return title, ("Tag", "Name", "Geboren", "Alter"), rows, self._hidden_note(len(items) - len(shown))

    def people_list(self):
        people = sorted(self.people.values(), key=lambda person: person.sort_key)
        shown = [person for person in people if not self.hidden(person.xref)]
        rows = [[person.name_parts[1], person.name_parts[0], person.married_name, person.sex,
                 person.event_value("BIRT", "DATE"), person.event_value("BIRT", "PLAC"),
                 person.event_value("DEAT", "DATE"), person.event_value("DEAT", "PLAC"), person.xref.strip("@")] for person in shown]
        columns = ("Nachname", "Vorname", "Ehename", "Geschlecht", "Geboren", "Geburtsort", "Gestorben", "Sterbeort", "Kennung")
        return "Personenliste", columns, rows, self._hidden_note(len(people) - len(shown))

    def _statistics(self):
        return collect_statistics(self.document, self.today, self.hidden)

    def statistics_page(self) -> tuple[str, str]:
        note = self._hidden_note(sum(self.hidden(ref) for ref in self.people))
        parts = [f'<p class="note">{note}</p>'] if note else []
        for section in self._statistics():
            parts.append(f'<div style="break-inside:avoid"><h2>{escape(section.title)}</h2>'
                         + _table((), [(row.label, row.value) for row in section.rows])
                         + (f'<p class="note">{escape(section.note)}</p>' if section.note else "") + "</div>")
        return "Statistik", "".join(parts)

    def statistics_list(self):
        rows = [[section.title, row.label, row.value] for section in self._statistics() for row in section.rows]
        return "Statistik", ("Bereich", "Angabe", "Wert"), rows, ""

    def issue_list(self, category: str):
        rows = [[issue.name, issue.text] for issue in check_document(self.document, self.today) if issue.category == category]
        return f"Prüfung: {category}", ("Person", "Auffälligkeit"), rows, ""

    @staticmethod
    def _hidden_note(count):
        if not count:
            return ""
        return "1 lebende Person weggelassen" if count == 1 else f"{count} lebende Personen weggelassen"


def list_body(columns, rows, note: str = "") -> str:
    count = "1 Eintrag" if len(rows) == 1 else f"{len(rows)} Einträge"
    return f'<p class="note">{escape(" · ".join(part for part in (count, note) if part))}</p>' + _table(columns, rows)


def html_page(title: str, body: str, today: date, print_now: bool = False) -> str:
    script = "<script>addEventListener('load', () => print())</script>" if print_now else ""
    return (f'<!DOCTYPE html>\n<html lang="de"><head><meta charset="utf-8"><title>{escape(title)}</title>'
            f"<style>{STYLE}</style></head><body><h1>{escape(title)}</h1>"
            f'<p class="note">{APP_NAME} · Stand {today:%d.%m.%Y}</p>{body}{script}</body></html>\n')


def csv_text(columns, rows) -> str:
    """Tabelle mit Semikolon, wie sie ein deutsches Excel direkt öffnet."""
    target = io.StringIO()
    writer = csv.writer(target, delimiter=";", lineterminator="\r\n")
    writer.writerow(columns)
    writer.writerows([_csv_cell(value) for value in row] for row in rows)
    return target.getvalue()


def _csv_cell(value):
    text = str(value)
    # Excel würde solche Texte sonst als Formel ausführen.
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def _table(columns, rows) -> str:
    head = "<thead><tr>" + "".join(f"<th>{escape(str(text))}</th>" for text in columns) + "</tr></thead>" if columns else ""
    body = "".join("<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>" for row in rows)
    return f"<table>{head}<tbody>{body}</tbody></table>"


def _link_text(text: str) -> str:
    parts, cursor = [], 0
    for start, end, url in find_web_links(text):
        parts += [escape(text[cursor:start]), f'<a href="{escape(url)}">{escape(url)}</a>']
        cursor = end
    return "".join(parts) + escape(text[cursor:])


def _shorten(text: str, width: int, lines: int) -> list[str]:
    return textwrap.wrap(text, width, max_lines=lines, placeholder=" …")
