"""Verwandtschaft zwischen zwei Personen: Weg suchen und auf Deutsch benennen."""
from collections import deque
from dataclasses import dataclass, field

from gedcom import GedcomDocument

PARENT, CHILD, PARTNER = "parent", "child", "partner"


@dataclass
class Relationship:
    """Weg von der ersten zur zweiten Person; steps[i] führt von path[i] zu path[i + 1]."""

    path: list[str]
    steps: list[str]
    title: str
    details: list[str] = field(default_factory=list)


class RelationshipFinder:
    def __init__(self, document: GedcomDocument):
        self.people = {person.xref: person for person in document.persons}
        self.parents: dict[str, list[str]] = {}
        self.children: dict[str, list[str]] = {}
        self.partners: dict[str, list[str]] = {}
        for family in document.families:
            spouses = self._known(family.refs("HUSB") + family.refs("WIFE"))
            children = self._known(family.refs("CHIL"))
            for spouse in spouses:
                if family.is_couple:
                    self._extend(self.partners, spouse, [ref for ref in spouses if ref != spouse])
                self._extend(self.children, spouse, [ref for ref in children if ref != spouse])
            for child in children:
                self._extend(self.parents, child, [ref for ref in spouses if ref != child])

    def _known(self, refs):
        return [ref for ref in dict.fromkeys(refs) if ref in self.people]

    @staticmethod
    def _extend(mapping, key, refs):
        known = mapping.setdefault(key, [])
        known.extend(ref for ref in refs if ref not in known)

    def find(self, first: str, second: str) -> Relationship | None:
        """Sucht zuerst eine Blutsverwandtschaft, sonst den kürzesten Weg über Partner."""
        if first not in self.people or second not in self.people:
            return None
        if first == second:
            return Relationship([first], [], "Das ist dieselbe Person.")
        first_name, second_name = self._name(first), self._name(second)
        married = second in self.partners.get(first, [])
        blood = self._blood_path(first, second)
        if blood:
            path, steps, common = blood
            up = steps.count(PARENT)
            label = self._blood_label(first, second, up, len(steps) - up)
            if married:
                label = f"{self._gendered(second, 'Partner', 'Partnerin', 'Partner/in')} und zugleich {label}"
            details = []
            if up and up < len(steps):
                names = " und ".join(self._name(ref) for ref in common)
                details.append(f"Nächste gemeinsame Vorfahren: {names}")
            return Relationship(path, steps, f"{second_name} ist {label} von {first_name}.", details)
        shortest = self._shortest_path(first, second)
        if shortest is None:
            return None
        path, steps = shortest
        segments = self._segments(path, steps)
        label = self._in_law_label(first, second, segments)
        if len(segments) == 1:
            label = segments[0][2]
        title = (
            f"{second_name} ist {label} von {first_name}."
            if label
            else f"{second_name} und {first_name} sind über Partnerschaften verbunden."
        )
        details = []
        if len(segments) > 1:
            details = [f"{self._name(end)} ist {text} von {self._name(start)}" for start, end, text in segments]
        return Relationship(path, steps, title, details)

    def _name(self, xref):
        return self.people[xref].given_first_name

    def _ancestors(self, xref):
        """Alle Vorfahren (und die Person selbst) mit Abstand und nächstem Schritt zurück."""
        found = {xref: (0, None)}
        queue = deque([xref])
        while queue:
            current = queue.popleft()
            for parent in self.parents.get(current, []):
                if parent not in found:
                    found[parent] = (found[current][0] + 1, current)
                    queue.append(parent)
        return found

    def _blood_path(self, first, second):
        up, down = self._ancestors(first), self._ancestors(second)
        shared = [ref for ref in up if ref in down]
        if not shared:
            return None
        apex = min(shared, key=lambda ref: (up[ref][0] + down[ref][0], max(up[ref][0], down[ref][0])))
        distance = (up[apex][0], down[apex][0])
        common = [ref for ref in shared if (up[ref][0], down[ref][0]) == distance]
        rising = [apex]
        while up[rising[-1]][1] is not None:
            rising.append(up[rising[-1]][1])
        falling = []
        current = down[apex][1]
        while current is not None:
            falling.append(current)
            current = down[current][1]
        return rising[::-1] + falling, [PARENT] * distance[0] + [CHILD] * distance[1], common

    def _shortest_path(self, first, second):
        previous = {first: None}
        queue = deque([first])
        while queue:
            current = queue.popleft()
            if current == second:
                break
            for step, mapping in ((PARTNER, self.partners), (PARENT, self.parents), (CHILD, self.children)):
                for ref in mapping.get(current, []):
                    if ref not in previous:
                        previous[ref] = (current, step)
                        queue.append(ref)
        if second not in previous:
            return None
        path, steps = [second], []
        while previous[path[-1]] is not None:
            before, step = previous[path[-1]]
            path.append(before)
            steps.append(step)
        return path[::-1], steps[::-1]

    def _segments(self, path, steps):
        """Teilt den Weg in Abschnitte, die sich jeweils mit einem Wort benennen lassen."""
        segments = []
        index = 0
        while index < len(steps):
            start = index
            if steps[index] == PARTNER:
                index += 1
                text = self._gendered(path[index], "Partner", "Partnerin", "Partner/in")
            else:
                while index < len(steps) and steps[index] == PARENT:
                    index += 1
                up = index - start
                while index < len(steps) and steps[index] == CHILD:
                    index += 1
                text = self._blood_label(path[start], path[index], up, index - start - up)
            segments.append((path[start], path[index], text))
        return segments

    def _in_law_label(self, first, second, segments):
        if len(segments) != 2:
            return ""
        partner_first = segments[0][1] in self.partners.get(first, [])
        partner_last = second in self.partners.get(segments[1][0], [])
        middle = segments[0][1]
        siblings = lambda a, b: bool(set(self.parents.get(a, [])) & set(self.parents.get(b, [])))
        if partner_first:
            if second in self.parents.get(middle, []):
                return self._gendered(second, "Schwiegervater", "Schwiegermutter", "Schwiegerelternteil")
            if second in self.children.get(middle, []):
                return self._gendered(second, "Stiefsohn", "Stieftochter", "Stiefkind")
            if siblings(middle, second):
                return self._gendered(second, "Schwager", "Schwägerin", "Schwager/Schwägerin")
        if partner_last:
            if middle in self.children.get(first, []):
                return self._gendered(second, "Schwiegersohn", "Schwiegertochter", "Schwiegerkind")
            if middle in self.parents.get(first, []):
                return self._gendered(second, "Stiefvater", "Stiefmutter", "Stiefelternteil")
            if siblings(first, middle):
                return self._gendered(second, "Schwager", "Schwägerin", "Schwager/Schwägerin")
        return ""

    def _gendered(self, xref, male, female, neutral):
        return {"M": male, "F": female}.get(self.people[xref].sex.strip().upper(), neutral)

    def step_label(self, step, xref):
        """Beschriftung eines einzelnen Schrittes zu der Person xref."""
        if step == PARENT:
            return self._gendered(xref, "Vater", "Mutter", "Elternteil")
        if step == CHILD:
            return self._gendered(xref, "Sohn", "Tochter", "Kind")
        return self._gendered(xref, "Partner", "Partnerin", "Partner/in")

    @staticmethod
    def _great(count, word):
        """Setzt "Ur" vor ein Wort: Urgroßvater, Ururgroßvater, 5×Ur-Großvater."""
        if count <= 0:
            return word
        if count > 3:
            return f"{count}×Ur-{word}"
        return "Ur" + "ur" * (count - 1) + word[0].lower() + word[1:]

    def _blood_label(self, first, second, up, down):
        def pick(male, female, neutral):
            return self._gendered(second, male, female, neutral)

        if down == 0:
            if up == 1:
                return pick("Vater", "Mutter", "Elternteil")
            return self._great(up - 2, pick("Großvater", "Großmutter", "Großelternteil"))
        if up == 0:
            if down == 1:
                return pick("Sohn", "Tochter", "Kind")
            return self._great(down - 2, pick("Enkel", "Enkelin", "Enkelkind"))
        if up == 1 and down == 1:
            mine, theirs = set(self.parents.get(first, [])), set(self.parents.get(second, []))
            if len(mine) > 1 and len(theirs) > 1 and len(mine & theirs) == 1:
                return pick("Halbbruder", "Halbschwester", "Halbgeschwister")
            return pick("Bruder", "Schwester", "Geschwister")
        if down == 1:
            if up == 2:
                return pick("Onkel", "Tante", "Onkel/Tante")
            return self._great(up - 3, pick("Großonkel", "Großtante", "Großonkel/-tante"))
        if up == 1:
            if down == 2:
                return pick("Neffe", "Nichte", "Neffe/Nichte")
            return self._great(down - 3, pick("Großneffe", "Großnichte", "Großneffe/-nichte"))
        label = f"{pick('Cousin', 'Cousine', 'Cousin/Cousine')} {min(up, down) - 1}. Grades"
        shift = up - down
        if shift:
            amount = "eine Generation" if abs(shift) == 1 else f"{abs(shift)} Generationen"
            label += f" ({amount} {'älter' if shift > 0 else 'jünger'})"
        return label
