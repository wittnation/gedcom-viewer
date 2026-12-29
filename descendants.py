"""Nachfahrenbaum: Kinder, Enkel und weitere Generationen einer Person sammeln und anordnen."""
from collections import deque
from dataclasses import dataclass, field

from checks import UNKNOWN, date_range
from gedcom import GedcomDocument


@dataclass
class Node:
    ref: str
    generation: int
    # Nur gefüllt, wenn der Elternteil im Baum Kinder mit mehreren Partnern hat.
    other_parents: list[str] = field(default_factory=list)
    partners: list[str] = field(default_factory=list)
    children: list["Node"] = field(default_factory=list)
    hidden_children: int = 0
    repeated: bool = False


@dataclass
class DescendantTree:
    root: Node
    nodes: list[Node]
    shown: int
    total: int
    # True, wenn wegen der Höchstzahl (nicht wegen der Generationen) gekürzt wurde.
    limited: bool


def descendant_tree(document: GedcomDocument, ref: str, generations: int, limit: int = 400) -> DescendantTree | None:
    people = {person.xref: person for person in document.persons}
    if ref not in people:
        return None
    families: dict[str, list[tuple[list[str], list[str]]]] = {}
    for family in document.families:
        spouses = [x for x in dict.fromkeys(family.refs("HUSB") + family.refs("WIFE")) if x in people]
        children = [x for x in dict.fromkeys(family.refs("CHIL")) if x in people]
        for spouse in spouses:
            others = [x for x in spouses if x != spouse]
            families.setdefault(spouse, []).append((others, [x for x in children if x != spouse], family.is_couple))

    def children_of(parent):
        found: dict[str, list[str]] = {}
        for others, children, _couple in families.get(parent, []):
            for child in children:
                known = found.setdefault(child, [])
                known.extend(x for x in others if x not in known and x != child)
        births = {child: date_range(people[child].event_value("BIRT", "DATE")) or UNKNOWN for child in found}
        # Ohne vollständige Geburtsdaten bleibt die Reihenfolge der Datei erhalten.
        if all(birth[0] > UNKNOWN[0] for birth in births.values()):
            return {child: found[child] for child in sorted(found, key=lambda child: births[child][0])}
        return found

    root = Node(ref, 1)
    nodes, queue, expanded, limited = [root], deque([root]), set(), False
    while queue:
        node = queue.popleft()
        children = children_of(node.ref)
        node.partners = list(dict.fromkeys(x for others, _children, couple in families.get(node.ref, []) if couple
                                           for x in others))
        if node.ref in expanded:
            node.repeated = bool(children)
            continue
        expanded.add(node.ref)
        too_many = len(nodes) + len(children) > limit
        if node.generation >= generations or too_many:
            node.hidden_children = len(children)
            limited = limited or bool(children) and node.generation < generations
            continue
        several = len({tuple(others) for others in children.values()}) > 1
        for child, others in children.items():
            node.children.append(Node(child, node.generation + 1, others if several else []))
        nodes += node.children
        queue.extend(node.children)

    everyone, waiting = {ref}, [ref]
    while waiting:
        for _others, children, _couple in families.get(waiting.pop(), []):
            for child in children:
                if child not in everyone:
                    everyone.add(child)
                    waiting.append(child)
    return DescendantTree(root, nodes, len({node.ref for node in nodes} - {ref}), len(everyone) - 1, limited)


def arrange(root: Node) -> tuple[list[tuple[Node, float]], int]:
    """Gibt jeder Person eine Zeile; Eltern stehen mittig vor ihren Kindern."""
    placed: list[tuple[Node, float]] = []
    count = 0

    def place(node):
        nonlocal count
        if node.children:
            rows = [place(child) for child in node.children]
            row = (rows[0] + rows[-1]) / 2
        else:
            row = float(count)
            count += 1
        placed.append((node, row))
        return row

    place(root)
    return placed, count


def node_notes(node: Node, name, sex) -> list[str]:
    """Zusatzzeilen einer Karte; name und sex liefern Name und Geschlecht zu einer Kennung."""
    notes = []
    for ref in node.other_parents:
        role = {"M": "Vater", "F": "Mutter"}.get(sex(ref).strip().upper(), "Elternteil")
        notes.append(f"{role}: {name(ref)}")
    if node.partners:
        notes.append("⚭ " + ", ".join(name(ref) for ref in node.partners))
    if node.repeated:
        notes.append("Kinder stehen an anderer Stelle im Baum")
    elif node.hidden_children:
        notes.append(f"+ {node.hidden_children} {'Kind' if node.hidden_children == 1 else 'Kinder'}")
    return notes


def tree_summary(tree: DescendantTree) -> str:
    if not tree.total:
        return "Keine Nachfahren eingetragen."
    text = "1 Nachfahre" if tree.total == 1 else f"{tree.total} Nachfahren"
    if tree.shown < tree.total:
        text += f", davon {tree.shown} angezeigt"
        if tree.limited:
            text += " (Höchstzahl erreicht)"
    return text
