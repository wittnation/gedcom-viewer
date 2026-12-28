"""Fächerdiagramm: die Vorfahren einer Person als Halbkreis, Vaterseite links, Mutterseite rechts.

Die Plätze folgen der Ahnennummer (Kekule): 1 die Person, 2 der Vater, 3 die Mutter, 2n und 2n+1 die Eltern von n."""
import math
import re
from dataclasses import dataclass
from html import escape

from gedcom import GedcomDocument

MIN_GENERATIONS, MAX_GENERATIONS = 2, 9
YEAR = re.compile(r"\b(\d{3,4})\b")
FATHER_COLOURS = ["#bfdbfe", "#cfe3fd", "#dbeafe", "#e3eefd", "#eaf2fe", "#f0f6ff", "#f4f8ff", "#f7faff", "#f9fbff"]
MOTHER_COLOURS = ["#fbcfe8", "#fcd9ec", "#fce7f3", "#fdecf5", "#fdf0f7", "#fef3f8", "#fef6fa", "#fff8fb", "#fffafc"]
ROOT_COLOUR, EMPTY_COLOUR, LINE_COLOUR = "#fde68a", "#f3f4f6", "#94a3b8"


def parents(document: GedcomDocument) -> dict[str, tuple[str | None, str | None]]:
    """Vater und Mutter je Kind, aus der ersten Familie, in der es als Kind steht."""
    result = {}
    for family in document.families:
        father = (family.refs("HUSB") or [None])[0]
        mother = (family.refs("WIFE") or [None])[0]
        for child in family.refs("CHIL"):
            result.setdefault(child, (father, mother))
    return result


def ancestors(document: GedcomDocument, xref: str, generations: int) -> dict[int, str]:
    """Ahnennummer -> Person; ohne Schleifen (eine Person, die ihr eigener Vorfahr wäre, endet dort)."""
    known = {person.xref for person in document.persons}
    if xref not in known:
        return {}
    links = parents(document)
    slots, paths = {1: xref}, {1: frozenset((xref,))}
    for number in range(1, 2 ** (generations - 1)):
        child = slots.get(number)
        if not child:
            continue
        for offset, parent in enumerate(links.get(child, (None, None))):
            if parent in known and parent not in paths[number]:
                slots[2 * number + offset] = parent
                paths[2 * number + offset] = paths[number] | {parent}
    return slots


def generation_of(number: int) -> int:
    return number.bit_length() - 1


@dataclass
class Wedge:
    number: int
    generation: int
    xref: str | None
    start: float  # Winkel in Grad, mathematisch: 180 links, 0 rechts
    end: float
    inner: float
    outer: float
    lines: list[str]
    colour: str

    @property
    def middle(self) -> float:
        return (self.start + self.end) / 2

    @property
    def radial(self) -> bool:
        """Schrift entlang des Radius, wenn das Feld schmaler als hoch ist."""
        return self.generation >= 4

    def outline(self, cx: float, cy: float, steps: int = 0) -> list[tuple[float, float]]:
        """Eckpunkte des Ringstücks (für Canvas und SVG); cy ist die Mittellinie, y wächst nach unten."""
        steps = steps or max(2, int(abs(self.start - self.end) / 3) + 1)
        angles = [self.start + (self.end - self.start) * i / steps for i in range(steps + 1)]
        outer = [(cx + self.outer * math.cos(math.radians(a)), cy - self.outer * math.sin(math.radians(a))) for a in angles]
        if self.inner <= 0:
            return [(cx, cy)] + outer
        inner = [(cx + self.inner * math.cos(math.radians(a)), cy - self.inner * math.sin(math.radians(a))) for a in reversed(angles)]
        return outer + inner

    def text_position(self, cx: float, cy: float) -> tuple[float, float, float]:
        """Mittelpunkt der Schrift und ihr Drehwinkel (Grad, gegen den Uhrzeigersinn wie bei Tk)."""
        radius = (self.inner + self.outer) / 2 if self.inner > 0 else self.outer * 0.45
        a = math.radians(self.middle)
        x, y = cx + radius * math.cos(a), cy - radius * math.sin(a)
        if self.inner <= 0:
            return x, y, 0.0
        if self.radial:
            angle = self.middle if self.middle <= 90 else self.middle - 180
        else:
            angle = self.middle - 90
        return x, y, angle


def years(person) -> str:
    birth = YEAR.search(person.event_value("BIRT", "DATE") or person.event_value("CHR", "DATE") or "")
    death = YEAR.search(person.event_value("DEAT", "DATE") or person.event_value("BURI", "DATE") or "")
    if not birth and not death:
        return ""
    return f"{birth.group(1) if birth else '?'}–{death.group(1) if death else ''}"


def _fit(text: str, characters: int) -> str:
    if characters < 2:
        return ""
    return text if len(text) <= characters else text[:max(1, characters - 1)].rstrip() + "…"


def layout(document: GedcomDocument, xref: str, generations: int, radius: float,
           char_width: float = 6.5, line_height: float = 13.0) -> list[Wedge]:
    """Alle Felder des Fächers für einen Außenradius; leere Felder für unbekannte Vorfahren eingeschlossen."""
    generations = max(MIN_GENERATIONS, min(MAX_GENERATIONS, generations))
    slots = ancestors(document, xref, generations)
    if not slots:
        return []
    # Die inneren Ringe sind breiter (Platz für Namen quer), die äußeren gleich breit
    weights = [1.15] + [1.0 if g < 4 else 1.35 for g in range(1, generations)]
    unit = radius / sum(weights)
    edges = [0.0]
    for weight in weights:
        edges.append(edges[-1] + weight * unit)
    wedges = []
    for generation in range(generations):
        count = 2 ** generation
        span = 180 / count
        for index in range(count):
            number = count + index
            ref = slots.get(number)
            if ref is None and number // 2 not in slots and generation > 0:
                continue  # auch das Kind fehlt: kein leeres Feld zeichnen
            start = 180 - index * span
            inner, outer = edges[generation], edges[generation + 1]
            wedge = Wedge(number, generation, ref, start, start - span, inner, outer, [],
                          ROOT_COLOUR if generation == 0 else
                          EMPTY_COLOUR if ref is None else
                          (FATHER_COLOURS if index < count // 2 else MOTHER_COLOURS)[generation - 1])
            person = document.person(ref) if ref else None
            if person:
                first, surname = person.name_parts
                wedge.lines = _labels(wedge, first or "?", surname, years(person), char_width, line_height)
            wedges.append(wedge)
    return wedges


def _labels(wedge: Wedge, first: str, surname: str, life: str, char_width: float, line_height: float) -> list[str]:
    ring = wedge.outer - wedge.inner
    middle = (wedge.inner + wedge.outer) / 2
    arc = math.radians(abs(wedge.start - wedge.end)) * middle
    if wedge.inner <= 0:
        along, across = wedge.outer * 1.4, wedge.outer * 0.8
    elif wedge.radial:
        along, across = ring * 0.92, arc * 0.9
    else:
        along, across = arc * 0.9, ring * 0.9
    rows = max(0, int(across // line_height))
    characters = int(along // char_width)
    first_name = first.split()[0] if rows < 3 and first.split() else first
    if rows >= 3:
        lines = [first, surname, life]
    elif rows == 2:
        lines = [f"{first_name} {surname}".strip(), life]
    elif rows == 1:
        lines = [f"{first_name} {surname}".strip()]
    else:
        lines = []
    return [line for line in (_fit(text, characters) for text in lines if text) if line]


def svg(wedges: list[Wedge], radius: float, font_size: float = 10.0) -> str:
    """Der Fächer als SVG zum Drucken."""
    margin = 10
    cx, cy = radius + margin, radius + margin
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {2 * (radius + margin):.0f} {radius + 2 * margin:.0f}" '
             f'font-family="Segoe UI, Arial, sans-serif" font-size="{font_size}">']
    for wedge in wedges:
        points = " ".join(f"{x:.1f},{y:.1f}" for x, y in wedge.outline(cx, cy))
        parts.append(f'<polygon points="{points}" fill="{wedge.colour}" stroke="{LINE_COLOUR}" stroke-width="0.8"/>')
        if wedge.lines:
            x, y, angle = wedge.text_position(cx, cy)
            height = font_size * 1.25
            top = -(len(wedge.lines) - 1) * height / 2
            bold = ' font-weight="bold"'
            spans = "".join(
                f'<tspan x="0" y="{top + i * height:.1f}"{bold if i == 0 and wedge.generation < 4 else ""}>'
                f'{escape(line)}</tspan>' for i, line in enumerate(wedge.lines)
            )
            parts.append(f'<text transform="translate({x:.1f} {y:.1f}) rotate({-angle:.1f})" text-anchor="middle" '
                         f'dominant-baseline="middle">{spans}</text>')
    parts.append("</svg>")
    return "".join(parts)
