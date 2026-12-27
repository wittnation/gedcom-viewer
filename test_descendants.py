import unittest

from descendants import arrange, descendant_tree, node_notes, tree_summary
from gedcom import GedcomDocument


def document(people, families):
    lines = ["0 HEAD"]
    for ref, birth in people.items():
        lines += [f"0 @{ref}@ INDI", f"1 NAME {ref} /X/", "1 SEX F" if ref.startswith("W") else "1 SEX M"]
        lines += ["1 BIRT", f"2 DATE {birth}"] if birth else []
    for index, (parents, children) in enumerate(families):
        lines += [f"0 @F{index}@ FAM"] + [f"1 {'WIFE' if ref.startswith('W') else 'HUSB'} @{ref}@" for ref in parents]
        lines += [f"1 CHIL @{ref}@" for ref in children]
    return GedcomDocument.parse("\n".join(lines + ["0 TRLR"]))


def refs(nodes):
    return [node.ref.strip("@") for node in nodes]


class DescendantTests(unittest.TestCase):
    def test_sorts_children_and_names_other_parent_only_for_several_partners(self):
        tree = descendant_tree(document(
            {"A": "", "W1": "", "W2": "", "B": "1905", "C": "1901", "D": "1910"},
            [("A W1".split(), ["B", "C"]), ("A W2".split(), ["D"])],
        ), "@A@", 5)
        self.assertEqual(["C", "B", "D"], refs(tree.root.children))
        self.assertEqual(["W1", "W2"], [ref.strip("@") for ref in tree.root.partners])
        self.assertEqual(["Mutter: W2"], node_notes(tree.root.children[2], lambda ref: ref.strip("@"), lambda ref: "F"))
        self.assertEqual((3, 3, False), (tree.shown, tree.total, tree.limited))

    def test_keeps_file_order_when_a_birth_is_missing(self):
        tree = descendant_tree(document({"A": "", "B": "1905", "C": "", "D": "1901"}, [(["A"], ["B", "C", "D"])]), "@A@", 5)
        self.assertEqual(["B", "C", "D"], refs(tree.root.children))
        self.assertEqual([], tree.root.children[0].other_parents)

    def test_limits_generations_and_people(self):
        source = document({"A": "", "B": "", "C": "", "D": ""}, [(["A"], ["B"]), (["B"], ["C", "D"])])
        tree = descendant_tree(source, "@A@", 2)
        self.assertEqual((2, 1, 3, False), (tree.root.children[0].hidden_children, tree.shown, tree.total, tree.limited))
        self.assertEqual("3 Nachfahren, davon 1 angezeigt", tree_summary(tree))
        self.assertTrue(descendant_tree(source, "@A@", 9, limit=3).limited)
        self.assertEqual(3, descendant_tree(source, "@A@", 9, limit=4).shown)

    def test_survives_cousin_marriage_cycles_and_broken_links(self):
        cousins = document(
            {"A": "", "B": "", "WC": "", "D": "", "E": ""},
            [(["A"], ["B", "WC"]), (["B", "WC"], ["D"]), (["D"], ["E", "FEHLT"])],
        )
        tree = descendant_tree(cousins, "@A@", 9)
        self.assertEqual(4, tree.total)
        self.assertEqual(["D"], [node.ref.strip("@") for node in tree.nodes if node.repeated])
        cycle = descendant_tree(document({"A": "", "B": ""}, [(["A"], ["B"]), (["B"], ["A"])]), "@A@", 9)
        self.assertEqual((1, True), (cycle.total, cycle.nodes[-1].repeated))
        self.assertIsNone(descendant_tree(cousins, "@FEHLT@", 5))

    def test_arranges_without_overlap(self):
        source = document({name: "" for name in "ABCDEF"}, [(["A"], ["B", "C"]), (["B"], ["D", "E", "F"])])
        placed, count = arrange(descendant_tree(source, "@A@", 9).root)
        rows = {node.ref.strip("@"): row for node, row in placed}
        self.assertEqual({"D": 0, "E": 1, "F": 2, "B": 1, "C": 3, "A": 2}, rows)
        self.assertEqual(4, count)


if __name__ == "__main__":
    unittest.main()
