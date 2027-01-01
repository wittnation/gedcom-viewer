import math
import os
import re
import tempfile
import threading
import tkinter as tk
import webbrowser
from datetime import date
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont
from urllib.parse import urlsplit

from birthdays import MONTHS, collect_birthdays
from checks import CATEGORIES, check_document
from descendants import arrange, descendant_tree, node_notes, tree_summary
from export import Exporter, csv_text, html_page, list_body
import familybook
import pdfprint
from system import UI_FONT, WINDOWS, bind_wheel, open_path, wheel_up
import wordexport
from fan import MAX_GENERATIONS, MIN_GENERATIONS, layout as fan_layout, svg as fan_svg
from gedcom import APP_NAME, APP_VERSION, EditableNote, GedcomDocument, find_web_links, new_document
from history import History, Snapshot, backup_folder, create_backup
from places import _fold, collect_places, rename_place, similar, sort_places
from relationship import CHILD, PARENT, PARTNER, RelationshipFinder
from stats import collect_statistics
import theme
from theme import ThemedCanvas, ThemedTreeview


class PersonDialog(tk.Toplevel):
    def __init__(self, parent, title, document=None, initial=None, allow_relationships=True, initial_values=None):
        super().__init__(parent)
        self.title(title)
        self.resizable(True, True)
        self.result = None
        self.relationships = {
            "partners": [],
            "children": [],
            "removed_partners": [],
            "removed_children": [],
        }
        self.new_people = []
        self.document = document
        person = initial
        self.person = person
        self.allow_relationships = allow_relationships and document is not None
        self.added_partners = []
        self.added_children = []
        self.marriage_dates = {}
        self.marriage_places = {}
        self.removed_partners = []
        self.removed_children = []
        self.partner_rows = []
        self.child_rows = []
        self.choice_names = {}
        self.choice_refs = {}
        # Vater und Mutter: Kennung, "new:n" für eine neue Person oder None
        self.initial_parents = document.birth_parents(person.xref) if person and document else (None, None)
        self.parents = list(self.initial_parents)
        given, surname = person.name_parts if person else ("", "")
        values = {
            "Vorname": given,
            "Nachname": surname,
            "Ehename": person.married_name if person else "",
            "Geschlecht (M/F)": person.sex if person else "",
            "Geburtsdatum": person.event_value("BIRT", "DATE") if person else "",
            "Geburtsort": person.event_value("BIRT", "PLAC") if person else "",
            "Sterbedatum": person.event_value("DEAT", "DATE") if person else "",
            "Sterbeort": person.event_value("DEAT", "PLAC") if person else "",
        }
        values.update(initial_values or {})
        self.entries = {}
        form = ttk.Frame(self, padding=14)
        form.pack(fill="both", expand=True)
        form.columnconfigure(1, weight=1)
        for row, (label, value) in enumerate(values.items()):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=4)
            if label == "Geschlecht (M/F)":
                entry = ttk.Combobox(form, values=("", "M", "F"), width=30)
                entry.set(value)
            else:
                entry = ttk.Entry(form, width=34)
                entry.insert(0, value)
            entry.grid(row=row, column=1, sticky="ew", pady=4)
            self.entries[label] = entry

        if self.allow_relationships:
            self._build_relationship_controls(form, len(values))

        buttons = ttk.Frame(form)
        buttons.grid(
            row=len(values) + (1 if self.allow_relationships else 0),
            column=0,
            columnspan=2,
            sticky="e",
            pady=(12, 0),
        )
        ttk.Button(buttons, text="Abbrechen", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Übernehmen", command=self._accept).pack(side="right")
        self.bind("<Return>", lambda _event: self._accept())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.transient(parent)
        self.grab_set()
        if self.allow_relationships:
            # so hoch wie der Inhalt, höchstens so hoch wie der Bildschirm
            self.update_idletasks()
            height = min(self.winfo_reqheight() + 10, self.winfo_screenheight() - 80)
            self.geometry(f"740x{height}+{max(0, (self.winfo_screenwidth() - 740) // 2)}+10")
        else:
            self.geometry("520x360")
        self.minsize(520, 360)
        self.entries["Vorname"].focus_set()
        self.wait_window()

    def _build_relationship_controls(self, form, row):
        relations = ttk.LabelFrame(form, text="Beziehungen", padding=8)
        relations.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        relations.columnconfigure(0, weight=1)

        parent_frame = ttk.LabelFrame(relations, text="Eltern", padding=6)
        parent_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        parent_frame.columnconfigure(1, weight=1)
        self.parent_combos = []
        for index, label in enumerate(("Vater", "Mutter")):
            ttk.Label(parent_frame, text=label).grid(row=index, column=0, sticky="w", padx=(0, 6), pady=2)
            combo = ttk.Combobox(parent_frame, state="readonly", width=38)
            combo.grid(row=index, column=1, sticky="ew", pady=2)
            combo.bind("<<ComboboxSelected>>", lambda _event, which=index: self._choose_parent(which))
            ttk.Button(parent_frame, text="Neue Person…",
                       command=lambda which=index: self._create_parent(which)).grid(row=index, column=2, padx=(6, 0), pady=2)
            self.parent_combos.append(combo)

        partner_frame = ttk.LabelFrame(relations, text="Partner hinzufügen", padding=6)
        partner_frame.grid(row=1, column=0, sticky="ew")
        partner_frame.columnconfigure(0, weight=1)
        self.partner_combo = ttk.Combobox(partner_frame, state="readonly", width=38)
        self.partner_combo.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(partner_frame, text="Hinzufügen", command=self._add_selected_partner).grid(row=0, column=1, padx=3)
        ttk.Button(partner_frame, text="Neue Person…", command=lambda: self._create_related_person("partner")).grid(row=0, column=2)
        partner_list_frame = ttk.Frame(partner_frame)
        partner_list_frame.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(5, 0))
        self.partner_list = tk.Listbox(partner_list_frame, height=3, exportselection=False)
        partner_scroll = ttk.Scrollbar(partner_list_frame, orient="vertical", command=self.partner_list.yview)
        self.partner_list.configure(yscrollcommand=partner_scroll.set)
        self.partner_list.pack(side="left", fill="x", expand=True)
        partner_scroll.pack(side="right", fill="y")
        ttk.Button(partner_frame, text="Beziehung löschen", command=self._remove_selected_partner).grid(row=2, column=0, sticky="w", pady=(4, 0))

        marriage_frame = ttk.LabelFrame(relations, text="Hochzeitsdatum", padding=6)
        marriage_frame.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        marriage_frame.columnconfigure(1, weight=1)
        self.marriage_partner_combo = ttk.Combobox(marriage_frame, state="readonly", width=34)
        self.marriage_partner_combo.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        self.marriage_partner_combo.bind("<<ComboboxSelected>>", self._load_marriage_date)
        ttk.Label(marriage_frame, text="Datum").grid(row=1, column=0, sticky="w", padx=(0, 6))
        self.marriage_date_entry = ttk.Entry(marriage_frame, width=22)
        self.marriage_date_entry.grid(row=1, column=1, sticky="ew", padx=(0, 6))
        ttk.Label(marriage_frame, text="Ort").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=(4, 0))
        self.marriage_place_entry = ttk.Entry(marriage_frame, width=22)
        self.marriage_place_entry.grid(row=2, column=1, sticky="ew", padx=(0, 6), pady=(4, 0))
        ttk.Button(
            marriage_frame,
            text="Übernehmen",
            command=self._save_marriage_date,
        ).grid(row=1, column=2, rowspan=2, sticky="ns")
        self.marriage_summary = ttk.Label(
            marriage_frame,
            text="GEDCOM-Datumsformat, z. B. 12 JUN 1900",
        )
        self.marriage_summary.grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))

        child_frame = ttk.LabelFrame(relations, text="Kind hinzufügen", padding=6)
        child_frame.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        child_frame.columnconfigure(1, weight=1)
        ttk.Label(child_frame, text="Kind").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.child_combo = ttk.Combobox(child_frame, state="readonly", width=38)
        self.child_combo.grid(row=0, column=1, columnspan=3, sticky="ew")
        ttk.Label(child_frame, text="Anderer Elternteil (optional)").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=(5, 0))
        self.other_parent_combo = ttk.Combobox(child_frame, state="readonly", width=38)
        self.other_parent_combo.grid(row=1, column=1, columnspan=3, sticky="ew", pady=(5, 0))
        ttk.Button(child_frame, text="Hinzufügen", command=self._add_selected_child).grid(row=2, column=1, sticky="e", pady=(6, 0), padx=(0, 3))
        ttk.Button(child_frame, text="Neue Person…", command=lambda: self._create_related_person("child")).grid(row=2, column=2, sticky="e", pady=(6, 0))
        child_list_frame = ttk.Frame(child_frame)
        child_list_frame.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(5, 0))
        self.child_list = tk.Listbox(child_list_frame, height=4, exportselection=False)
        child_scroll = ttk.Scrollbar(child_list_frame, orient="vertical", command=self.child_list.yview)
        self.child_list.configure(yscrollcommand=child_scroll.set)
        self.child_list.pack(side="left", fill="x", expand=True)
        child_scroll.pack(side="right", fill="y")
        ttk.Button(child_frame, text="Kind-Beziehung löschen", command=self._remove_selected_child).grid(row=4, column=0, sticky="w", pady=(4, 0))
        self._refresh_relationship_choices()

    def _refresh_relationship_choices(self):
        self.choice_names = {}
        self.choice_refs = {}
        labels = []
        if self.document:
            # nach Nachname, dann Vorname; Umlaute wie im Telefonbuch (ä = ae), ohne Nachnamen ans Ende
            people = sorted(self.document.persons, key=lambda candidate: (
                not candidate.name_parts[1], _fold(candidate.name_parts[1]), _fold(candidate.name_parts[0])))
            for candidate in people:
                if self.person and candidate.xref == self.person.xref:
                    continue
                label = f"{candidate.name} [{candidate.xref}]"
                labels.append(label)
                self.choice_names[candidate.xref] = label
                self.choice_refs[label] = candidate.xref
        for index, values in enumerate(self.new_people):
            token = f"new:{index}"
            name = " ".join(part for part in (values["Nachname"], values["Vorname"]) if part)
            label = f"{name} [neu {index + 1}]"
            labels.append(label)
            self.choice_names[token] = label
            self.choice_refs[label] = token
        self.partner_combo.configure(values=labels)
        self.child_combo.configure(values=labels)
        for combo, current in zip(self.parent_combos, self.parents):
            combo.configure(values=[self.NO_PARENT] + labels)
            combo.set(self.choice_names.get(current, self.NO_PARENT) if current else self.NO_PARENT)
        self._refresh_parent_choices()
        self._refresh_marriage_choices()
        self._update_relationship_summaries()

    NO_PARENT = "(nicht eingetragen)"

    def _choose_parent(self, which):
        self.parents[which] = self.choice_refs.get(self.parent_combos[which].get())

    def _create_parent(self, which):
        dialog = PersonDialog(self, "Neue Person", allow_relationships=False,
                              initial_values={"Geschlecht (M/F)": "M" if which == 0 else "F"})
        if dialog.result is None:
            return
        self.new_people.append(dialog.result)
        self.parents[which] = f"new:{len(self.new_people) - 1}"
        self._refresh_relationship_choices()

    def _refresh_marriage_choices(self):
        tokens = []
        if self.person:
            tokens.extend(
                ref for ref in self.document.partners_of(self.person.xref)
                if ref not in self.removed_partners
            )
        tokens.extend(self.added_partners)
        labels = [
            self.choice_names[token]
            for token in dict.fromkeys(tokens)
            if token in self.choice_names
        ]
        self.marriage_partner_combo.configure(values=labels)
        current = self.marriage_partner_combo.get()
        if current not in labels:
            self.marriage_partner_combo.set(labels[0] if labels else "")
        self._load_marriage_date()

    def _load_marriage_date(self, _event=None):
        token = self.choice_refs.get(self.marriage_partner_combo.get())
        self.marriage_date_entry.delete(0, tk.END)
        self.marriage_place_entry.delete(0, tk.END)
        if token is None:
            return
        if token in self.marriage_dates:
            date = self.marriage_dates[token]
            place = self.marriage_places.get(token, "")
        elif self.person and not token.startswith("new:"):
            date = self.document.marriage_date(self.person.xref, token)
            place = self.document.marriage_place(self.person.xref, token)
        else:
            date = ""
            place = ""
        self.marriage_date_entry.insert(0, date)
        self.marriage_place_entry.insert(0, place)

    def _save_marriage_date(self):
        token = self.choice_refs.get(self.marriage_partner_combo.get())
        if token is None:
            messagebox.showwarning("Partner fehlt", "Füge zuerst einen Partner hinzu.", parent=self)
            return
        self.marriage_dates[token] = self.marriage_date_entry.get().strip()
        self.marriage_places[token] = self.marriage_place_entry.get().strip()
        self.marriage_summary.config(text="Hochzeitsdatum und -ort für den ausgewählten Partner vorgemerkt.")

    def _refresh_parent_choices(self):
        partner_tokens = []
        if self.person:
            partner_tokens.extend(
                ref for ref in self.document.partners_of(self.person.xref)
                if ref not in self.removed_partners
            )
        partner_tokens.extend(self.added_partners)
        choices = {"(ohne zweiten Elternteil)": None}
        for token in dict.fromkeys(partner_tokens):
            label = self.choice_names.get(token)
            if label:
                choices[label] = token
        labels = list(choices)
        self.other_parent_combo.configure(values=labels)
        self.other_parent_choices = choices
        if len(labels) == 2:
            self.other_parent_combo.set(labels[1])
        elif labels:
            self.other_parent_combo.set(labels[0])

    def _update_relationship_summaries(self):
        self.partner_rows = []
        self.partner_list.delete(0, tk.END)
        current_partners = self.document.partners_of(self.person.xref) if self.person else []
        for partner in current_partners:
            if partner in self.removed_partners:
                continue
            self.partner_rows.append(("existing", partner))
            self.partner_list.insert(tk.END, self.choice_names.get(partner, partner))
        for partner in self.added_partners:
            self.partner_rows.append(("added", partner))
            self.partner_list.insert(tk.END, self.choice_names.get(partner, partner))

        self.child_rows = []
        self.child_list.delete(0, tk.END)
        if self.person:
            for child, family, other_parents in self.document.child_links(self.person.xref):
                if (child, family) in self.removed_children:
                    continue
                label = self.choice_names.get(child, child)
                visible_other_parents = [ref for ref in other_parents if ref not in self.removed_partners]
                if visible_other_parents:
                    other_names = ", ".join(self.choice_names.get(ref, ref) for ref in visible_other_parents)
                    label += f" — mit {other_names}"
                self.child_rows.append(("existing", child, family))
                self.child_list.insert(tk.END, label)
        for index, (child, other_parent) in enumerate(self.added_children):
            label = self.choice_names.get(child, child)
            if other_parent:
                label += f" — mit {self.choice_names.get(other_parent, other_parent)}"
            self.child_rows.append(("added", index))
            self.child_list.insert(tk.END, label)

    def _add_selected_partner(self):
        token = self.choice_refs.get(self.partner_combo.get())
        if not token:
            return
        current = self.document.partners_of(self.person.xref) if self.person else []
        if token in self.removed_partners:
            self.removed_partners.remove(token)
            self._refresh_parent_choices()
            self._refresh_marriage_choices()
            self._update_relationship_summaries()
            return
        if token in current or token in self.added_partners:
            return
        self.added_partners.append(token)
        self._refresh_parent_choices()
        self._refresh_marriage_choices()
        self._update_relationship_summaries()

    def _add_selected_child(self):
        token = self.choice_refs.get(self.child_combo.get())
        if not token:
            return
        other_parent = self.other_parent_choices.get(self.other_parent_combo.get())
        if token == other_parent:
            messagebox.showwarning("Ungültige Beziehung", "Ein Kind kann nicht zugleich sein anderer Elternteil sein.", parent=self)
            return
        if self.person:
            for child, family, other_parents in self.document.child_links(self.person.xref):
                if child == token and (
                    (other_parent is None and not other_parents)
                    or other_parent in other_parents
                ):
                    if (child, family) in self.removed_children:
                        self.removed_children.remove((child, family))
                        self._update_relationship_summaries()
                    return
        if any(child == token for child, _parent in self.added_children):
            return
        self.added_children.append((token, other_parent))
        self._update_relationship_summaries()

    def _remove_selected_partner(self):
        selection = self.partner_list.curselection()
        if not selection:
            return
        kind, token = self.partner_rows[selection[0]]
        if kind == "existing":
            has_children = any(
                token in family.refs("HUSB") + family.refs("WIFE")
                and self.person.xref in family.refs("HUSB") + family.refs("WIFE")
                and family.refs("CHIL")
                for family in self.document.families
            )
            if has_children and not messagebox.askyesno(
                "Beziehung entfernen",
                "Die beiden haben gemeinsame Kinder. Beim Löschen der Beziehung bleiben beide als "
                "Vater und Mutter der Kinder eingetragen; nur die Partnerschaft und die Angaben zur "
                "Hochzeit fallen weg. Fortfahren?",
                parent=self,
            ):
                return
            if token not in self.removed_partners:
                self.removed_partners.append(token)
        else:
            self.added_partners.remove(token)
            self.marriage_dates.pop(token, None)
            self.marriage_places.pop(token, None)
        self.added_children = [
            (child, None if other_parent == token else other_parent)
            for child, other_parent in self.added_children
        ]
        self._refresh_parent_choices()
        self._refresh_marriage_choices()
        self._update_relationship_summaries()

    def _remove_selected_child(self):
        selection = self.child_list.curselection()
        if not selection:
            return
        row = self.child_rows[selection[0]]
        if row[0] == "existing":
            link = (row[1], row[2])
            if link not in self.removed_children:
                self.removed_children.append(link)
        else:
            self.added_children.pop(row[1])
        self._update_relationship_summaries()

    def _create_related_person(self, relationship):
        dialog = PersonDialog(
            self,
            "Neue Person",
            allow_relationships=False,
        )
        if dialog.result is None:
            return
        values = dialog.result
        token = f"new:{len(self.new_people)}"
        self.new_people.append(values)
        self._refresh_relationship_choices()
        if relationship == "partner":
            self.added_partners.append(token)
            self._refresh_parent_choices()
            self._refresh_marriage_choices()
        else:
            other_parent = self.other_parent_choices.get(self.other_parent_combo.get())
            self.added_children.append((token, other_parent))
        self._update_relationship_summaries()

    def _accept(self):
        values = {label: entry.get().strip() for label, entry in self.entries.items()}
        if not values["Vorname"] and not values["Nachname"]:
            messagebox.showwarning("Name fehlt", "Bitte mindestens einen Namen eingeben.", parent=self)
            return
        if values["Geschlecht (M/F)"] not in ("", "M", "F"):
            messagebox.showwarning("Ungültige Eingabe", "Geschlecht muss M, F oder leer sein.", parent=self)
            return
        self.result = values
        self.relationships = {
            "partners": list(self.added_partners),
            "children": list(self.added_children),
            "removed_partners": list(self.removed_partners),
            "removed_children": list(self.removed_children),
            "marriage_dates": dict(self.marriage_dates),
            "marriage_places": dict(self.marriage_places),
            "parents": None if tuple(self.parents) == tuple(self.initial_parents) else tuple(self.parents),
        }
        self.destroy()


class BiographyDialog(tk.Toplevel):
    """Bearbeitet die Notizen einer Person; result enthält nur geänderte Notizen mit neuem Text."""

    def __init__(self, parent, person_name, notes):
        super().__init__(parent)
        self.title(f"Biografie bearbeiten – {person_name}")
        self.result = None
        self.editors = []
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        buttons = ttk.Frame(frame)
        buttons.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Abbrechen", command=self._cancel).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Übernehmen", command=self._accept).pack(side="right")
        ttk.Label(
            frame, foreground="#596579", justify="left", wraplength=680,
            text="Zeichen wie \'\'\', == oder <br> stammen meist von WikiTree und steuern dort die Darstellung. "
                 "Sie dürfen stehen bleiben.",
        ).pack(side="bottom", anchor="w", pady=(8, 0))
        notes = notes or [EditableNote("")]
        if len(notes) > 1:
            pages = ttk.Notebook(frame)
            pages.pack(fill="both", expand=True)
        for number, note in enumerate(notes, start=1):
            if len(notes) > 1:
                page = ttk.Frame(pages, padding=6)
                pages.add(page, text=f"Notiz {number}")
            else:
                page = ttk.Frame(frame)
                page.pack(fill="both", expand=True)
            self._add_editor(page, note)
        self.bind("<Control-Return>", lambda _event: self._accept())
        self.bind("<Escape>", lambda _event: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.geometry("720x520")
        self.minsize(420, 300)
        self.transient(parent)
        self.grab_set()
        self.editors[0][1].focus_set()
        self.wait_window()

    def _add_editor(self, page, note):
        if note.other_uses > 0:
            uses = "einer weiteren Stelle" if note.other_uses == 1 else f"{note.other_uses} weiteren Stellen"
            ttk.Label(
                page, foreground="#b45309", wraplength=680, justify="left",
                text=f"Diese Notiz wird noch an {uses} im Stammbaum verwendet. Eine Änderung gilt auch dort. "
                     "Leerst du den Text, wird die Notiz nur bei dieser Person entfernt.",
            ).pack(anchor="w", pady=(0, 6))
        scrollbar = ttk.Scrollbar(page, orient="vertical")
        editor = tk.Text(page, wrap="word", font=("Arial", 11), undo=True, yscrollcommand=scrollbar.set, height=8, width=40)
        scrollbar.configure(command=editor.yview)
        scrollbar.pack(side="right", fill="y")
        editor.pack(side="left", fill="both", expand=True)
        editor.insert("1.0", note.text)
        editor.edit_reset()
        editor.mark_set("insert", "1.0")
        # Strg+Eingabe übernimmt; ohne diese Bindung käme zusätzlich ein Zeilenumbruch in den Text.
        editor.bind("<Control-Return>", lambda _event: self._accept() or "break")
        self.editors.append((note, editor, editor.get("1.0", "end-1c")))

    def _changes(self):
        return [
            (note, editor.get("1.0", "end-1c")) for note, editor, original in self.editors
            if editor.get("1.0", "end-1c") != original
        ]

    def _accept(self):
        self.result = self._changes()
        self.destroy()

    def _cancel(self):
        if self._changes() and not messagebox.askyesno(
            "Änderungen verwerfen?", "Die Biografie wurde geändert. Änderungen verwerfen?", parent=self
        ):
            return
        self.destroy()


class ExportDialog(tk.Toplevel):
    """Auswahl, was gedruckt oder als Datei gespeichert werden soll."""

    LISTS = ("birthdays", "people", "issues", "statistics")

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Drucken und Exportieren")
        self.resizable(False, False)
        person = app.document.person(app.selected_xref) if app.selected_xref else None
        name = person.given_first_name if person else "keine Person ausgewählt"
        relation = None not in app.relation_refs
        month = app.birthday_month.get()
        choices = (
            ("person", f"Personenblatt mit Biografie ({name})", person),
            ("ancestors", f"Vorfahrenbaum ({name})", person),
            ("descendants", f"Nachfahrenbaum ({name})", person),
            ("relation", "Beziehung" if relation else "Beziehung (zuerst zwei Personen im Reiter „Beziehung“ wählen)", relation),
            ("birthdays", f"Geburtstagsliste ({MONTHS[month - 1] if month else 'Ganzes Jahr'}, wie im Reiter eingestellt)", True),
            ("people", "Liste aller Personen", True),
            ("issues", f"Prüfliste ({app.check_category.get()})", True),
            ("statistics", "Statistik", True),
            ("book", "Familienbuch (mehrere Kapitel als ein Dokument)", True),
        )
        tab_kinds = {"Familienansicht": "person", "Vorfahren horizontal": "ancestors", "Fächer": "ancestors",
                     "Nachfahren": "descendants", "Beziehung": "relation", "Geburtstage": "birthdays",
                     "Statistik": "statistics", "Prüfung": "issues"}
        preferred = tab_kinds.get(app.views.tab(app.views.select(), "text"), "people")
        available = [key for key, _text, enabled in choices if enabled]
        self.kind = tk.StringVar(value=preferred if preferred in available else "people")
        self.hide_living = tk.BooleanVar(value=False)
        self.generations = tk.IntVar(value=5)
        self.descendant_generations = tk.IntVar(value=app.descendant_generations.get())
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Was möchtest du ausgeben?").pack(anchor="w", pady=(0, 4))
        for key, text, enabled in choices:
            ttk.Radiobutton(
                frame, text=text, value=key, variable=self.kind, command=self._update_controls,
                state="normal" if enabled else "disabled",
            ).pack(anchor="w", pady=1)
        options = ttk.Frame(frame)
        options.pack(anchor="w", pady=(12, 0))
        ttk.Label(options, text="Generationen im Baum:").pack(side="left")
        self.generation_box = ttk.Combobox(
            options, textvariable=self.generations, width=3, state="readonly"
        )
        self.generation_box.pack(side="left", padx=6)
        self.options_row = options
        self._build_book_options(frame, person)
        self.living_check = ttk.Checkbutton(
            frame, text="Lebende Personen ausblenden (zum Weitergeben)", variable=self.hide_living
        )
        self.living_check.pack(anchor="w", pady=(8, 0))
        ttk.Label(
            frame, foreground="#596579", wraplength=470, justify="left",
            text="„Drucken“ öffnet die Seite im Browser. Dort kannst du auch „Als PDF speichern“ wählen. "
                 "Biografien werden unverändert ausgegeben und können Namen Lebender enthalten.",
        ).pack(anchor="w", pady=(8, 0))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Schließen", command=self.destroy).pack(side="right")
        self.csv_button = ttk.Button(buttons, text="Für Excel speichern…", command=self._save_csv)
        self.csv_button.pack(side="right", padx=8)
        ttk.Button(buttons, text="Als Seite speichern…", command=self._save_html).pack(side="right")
        self.word_button = ttk.Button(buttons, text="Als Word speichern…", command=self._save_word)
        self.word_button.pack(side="right", padx=8)
        self.pdf_button = ttk.Button(buttons, text="Als PDF speichern…", command=self._save_pdf)
        self.pdf_button.pack(side="right")
        ttk.Frame(buttons, width=8).pack(side="right")
        ttk.Button(buttons, text="Drucken…", command=self._print).pack(side="right")
        self.bind("<Escape>", lambda _event: self.destroy())
        self._update_controls()
        self.transient(app.root)
        self.grab_set()

    def _build_book_options(self, parent, person):
        self.book_frame = box = ttk.LabelFrame(parent, text="Familienbuch", padding=10)
        self.book_scope = tk.StringVar(value=familybook.ANCESTORS if person else familybook.EVERYONE)
        self.book_generations = tk.StringVar(value=familybook.ALL_GENERATIONS)
        self.book_biographies = tk.BooleanVar(value=True)
        self.book_oldest = tk.BooleanVar(value=False)
        self.book_separate = tk.BooleanVar(value=False)
        self.book_style = tk.StringVar(value=familybook.TEXT)
        self.book_chapters = {key: tk.BooleanVar(value=key != "list") for key, _label in familybook.CHAPTERS}
        name = person.given_first_name if person else ""
        row = ttk.Frame(box)
        row.pack(anchor="w")
        for value, text in ((familybook.ANCESTORS, f"Vorfahren von {name}" if person else "Vorfahren"),
                            (familybook.DESCENDANTS, f"Nachfahren von {name}" if person else "Nachfahren"),
                            (familybook.EVERYONE, "Alle Personen")):
            ttk.Radiobutton(row, text=text, value=value, variable=self.book_scope, command=self._book_scope_changed,
                            state="normal" if person or value == familybook.EVERYONE else "disabled",
                            ).pack(side="left", padx=(0, 12))
        row = ttk.Frame(box)
        row.pack(anchor="w", pady=(6, 0))
        ttk.Label(row, text="Generationen:").pack(side="left")
        self.book_generation_box = ttk.Combobox(row, textvariable=self.book_generations, width=5, state="readonly",
                                                values=(familybook.ALL_GENERATIONS,) + familybook.ANCESTOR_GENERATIONS)
        self.book_generation_box.pack(side="left", padx=(6, 16))
        self.book_oldest_check = ttk.Checkbutton(row, text="Älteste Generation zuerst", variable=self.book_oldest)
        self.book_oldest_check.pack(side="left")
        row = ttk.Frame(box)
        row.pack(anchor="w", pady=(6, 0))
        ttk.Label(row, text="Darstellung:").pack(side="left")
        for value, text in ((familybook.TEXT, "Fließtext (wie Deutsches Familienarchiv)"), (familybook.TABLES, "Tabellen")):
            ttk.Radiobutton(row, text=text, value=value, variable=self.book_style,
                            command=self._book_style_changed).pack(side="left", padx=(6, 6))
        grid = ttk.Frame(box)
        grid.pack(anchor="w", fill="x", pady=(8, 0))
        exporter = Exporter(self.app.document, date.today())
        self.book_title = ttk.Entry(grid, width=44)
        self.book_title.insert(0, familybook.default_title(exporter, person.xref if person else None))
        self.book_author = ttk.Entry(grid, width=44)
        for line, (label, entry) in enumerate((("Titel:", self.book_title), ("Verfasser:", self.book_author))):
            ttk.Label(grid, text=label).grid(row=line, column=0, sticky="w", pady=1)
            entry.grid(row=line, column=1, sticky="w", padx=(6, 0), pady=1)
        ttk.Label(box, text="Kapitel:").pack(anchor="w", pady=(8, 0))
        chapters = ttk.Frame(box)
        chapters.pack(anchor="w")
        self.book_chapter_checks = {}
        for index, (key, label) in enumerate(familybook.CHAPTERS):
            check = ttk.Checkbutton(chapters, text=label, variable=self.book_chapters[key])
            check.grid(row=index // 2, column=index % 2, sticky="w", padx=(0, 16))
            self.book_chapter_checks[key] = check
        ttk.Checkbutton(box, text="Biografien aufnehmen", variable=self.book_biographies).pack(anchor="w", pady=(6, 0))
        self.book_separate_check = ttk.Checkbutton(box, text="Jede Person auf einer eigenen Seite", variable=self.book_separate)
        self.book_separate_check.pack(anchor="w", pady=(6, 0))
        self._book_scope_changed()
        self._book_style_changed(initial=True)

    def _book_style_changed(self, initial=False):
        text = self.book_style.get() == familybook.TEXT
        labels = {"list": "Übersichtstabelle nach Generationen" if text else "Ahnen- bzw. Nachfahrenliste",
                  "people": "Ahnenliste bzw. Nachkommen (Fließtext)" if text else "Personenblätter"}
        for key, label in labels.items():
            self.book_chapter_checks[key].config(text=label)
        if not initial:
            # Im Fließtext ist die Liste schon enthalten; die Tabelle wäre doppelt.
            self.book_chapters["list"].set(not text)
        self.book_separate_check.config(state="disabled" if text else "normal")

    def _book_scope_changed(self):
        scope = self.book_scope.get()
        everyone = scope == familybook.EVERYONE
        values = familybook.ANCESTOR_GENERATIONS if scope == familybook.ANCESTORS else self.app.DESCENDANT_GENERATIONS
        self.book_generation_box.config(state="disabled" if everyone else "readonly",
                                        values=(familybook.ALL_GENERATIONS,) + tuple(values))
        self.book_oldest_check.config(state="disabled" if everyone else "normal")
        # Vorfahren beginnen üblich bei der Person, Nachfahren beim Stammvater: beides ist die naheliegende Wahl.
        self.book_oldest.set(scope == familybook.DESCENDANTS)
        for key in familybook.NEEDS_ROOT:
            self.book_chapter_checks[key].config(state="disabled" if everyone else "normal")

    def _book_options(self):
        return familybook.BookOptions(
            scope=self.book_scope.get(),
            generations=None if self.book_generations.get() == familybook.ALL_GENERATIONS else int(self.book_generations.get()),
            biographies=self.book_biographies.get(),
            oldest_first=self.book_oldest.get(),
            title=self.book_title.get().strip() or "Familienbuch",
            author=self.book_author.get().strip(),
            chapters={key for key, chosen in self.book_chapters.items() if chosen.get()},
            separate_pages=self.book_separate.get() and self.book_style.get() == familybook.TABLES,
            style=self.book_style.get(),
        )

    def _update_controls(self):
        kind = self.kind.get()
        if kind == "book":
            self.options_row.pack_forget()
            self.book_frame.pack(anchor="w", fill="x", pady=(12, 0), before=self.living_check)
        else:
            self.book_frame.pack_forget()
            self.options_row.pack(anchor="w", pady=(12, 0), before=self.living_check)
        self.csv_button.config(state="normal" if kind in self.LISTS else "disabled")
        descendants = kind == "descendants"
        self.generation_box.config(
            state="readonly" if kind in ("ancestors", "descendants") else "disabled",
            values=self.app.DESCENDANT_GENERATIONS if descendants else (2, 3, 4, 5, 6),
            textvariable=self.descendant_generations if descendants else self.generations,
        )
        if kind == "issues":
            self.living_check.config(state="disabled", text="Die Prüfliste enthält immer auch lebende Personen")
        else:
            self.living_check.config(state="normal", text="Lebende Personen ausblenden (zum Weitergeben)")

    def _list(self, exporter):
        kind = self.kind.get()
        if kind == "birthdays":
            return exporter.birthday_list(self.app.birthday_month.get(), self.app.birthday_deceased.get())
        if kind == "people":
            return exporter.people_list()
        if kind == "statistics":
            return exporter.statistics_list()
        return exporter.issue_list(self.app.check_category.get())

    def _exporter(self):
        return Exporter(self.app.document, date.today(), self.hide_living.get())

    def _page(self, print_now=False):
        exporter, kind = self._exporter(), self.kind.get()
        if kind == "book":
            options = self._book_options()
            return options.title, familybook.family_book(exporter, self.app.selected_xref, options, print_now)
        if kind == "person":
            title, body = exporter.person_page(self.app.selected_xref)
        elif kind == "ancestors":
            title, body = exporter.ancestor_page(self.app.selected_xref, self.generations.get())
        elif kind == "descendants":
            title, body = exporter.descendant_page(self.app.selected_xref, self.descendant_generations.get())
        elif kind == "statistics":
            title, body = exporter.statistics_page()
        elif kind == "relation":
            title, body = exporter.relationship_page(*self.app.relation_refs)
        else:
            title, columns, rows, note = self._list(exporter)
            body = list_body(columns, rows, note)
        return title, html_page(title, body, date.today(), print_now)

    def _print(self):
        _title, page = self._page(print_now=True)
        try:
            path = self.app.print_file()
            path.write_text(page, encoding="utf-8", errors="replace")
            opened = webbrowser.open(path.as_uri(), new=2)
        except (OSError, webbrowser.Error) as error:
            messagebox.showerror("Drucken nicht möglich", str(error), parent=self)
            return
        if not opened:
            messagebox.showerror("Drucken nicht möglich", "Windows konnte keinen Browser öffnen.", parent=self)

    def _save_pdf(self):
        """Die Seite über Edge als PDF, ohne Dateiname und Pfad in Kopf- und Fußzeile."""
        browser = pdfprint.find_browser()
        if not browser:
            messagebox.showerror("PDF nicht möglich", "Für PDF wird Microsoft Edge oder Google Chrome benötigt.", parent=self)
            return

        def convert(page, path):
            source = self.app.print_file()
            source.write_text(page, encoding="utf-8", errors="replace")
            pdfprint.html_to_pdf(source, path, browser)

        self._save_converted(self.pdf_button, "PDF", ".pdf", "PDF-Dokument", convert)

    def _save_word(self):
        """Die Seite über Microsoft Word als .docx, zum Weiterbearbeiten."""
        if not wordexport.find_word():
            messagebox.showerror("Word nicht möglich", "Dafür muss Microsoft Word installiert sein." if WINDOWS else
                                 "Als Word speichern gibt es nur unter Windows mit Microsoft Word.", parent=self)
            return
        self._save_converted(self.word_button, "Word", ".docx", "Word-Dokument", wordexport.html_to_docx)

    def _save_converted(self, button, label, extension, file_type, convert):
        """Speichert die Seite im Hintergrund über ein anderes Programm (Edge oder Word)."""
        title, page = self._page()
        path = filedialog.asksaveasfilename(
            parent=self, title=f"Als {label} speichern",
            initialfile=re.sub(r'[<>:"/\\|?*\s]+', " ", title).strip() + extension,
            defaultextension=extension, filetypes=[(file_type, "*" + extension)],
        )
        if not path:
            return
        result = {}

        def work():
            try:
                convert(page, path)
            except OSError as error:
                result["error"] = error

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        text = button.cget("text")
        button.config(state="disabled", text=f"{label} wird erstellt…")
        self.config(cursor="watch")

        # Über das Hauptfenster warten: der Dialog darf in der Zwischenzeit geschlossen werden.
        root = self.app.root
        failed = f"{label} nicht möglich"

        def wait():
            if worker.is_alive():
                root.after(200, wait)
                return
            if not self.winfo_exists():
                if "error" in result:
                    messagebox.showerror(failed, str(result["error"]), parent=root)
                return
            button.config(state="normal", text=text)
            self.config(cursor="")
            if "error" in result:
                messagebox.showerror(failed, str(result["error"]), parent=self)
            elif messagebox.askyesno(f"{label} gespeichert", f"Gespeichert unter:\n{path}\n\nJetzt öffnen?", parent=self):
                try:
                    open_path(path)
                except OSError as error:
                    messagebox.showerror("Öffnen nicht möglich", str(error), parent=self)

        root.after(200, wait)

    def _save_html(self):
        title, page = self._page()
        self._save(title, page, ".html", "Webseite", "utf-8")

    def _save_csv(self):
        title, columns, rows, _note = self._list(self._exporter())
        self._save(title, csv_text(columns, rows), ".csv", "Tabelle für Excel", "utf-8-sig")

    def _save(self, title, content, extension, label, encoding):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Speichern unter",
            initialfile=re.sub(r'[<>:"/\\|?*\s]+', " ", title).strip() + extension,
            defaultextension=extension,
            filetypes=[(label, f"*{extension}")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding=encoding, errors="replace", newline="") as target:
                target.write(content)
        except OSError as error:
            messagebox.showerror("Speichern fehlgeschlagen", str(error), parent=self)
            return
        messagebox.showinfo("Gespeichert", f"Gespeichert unter:\n{path}", parent=self)


class PlaceDialog(tk.Toplevel):
    """Umbenennen oder Vereinheitlichen: welche Schreibweisen geändert werden und wie der Ort künftig heißt.
    result ist (alte Namen, neuer Name) oder None."""

    def __init__(self, parent, title, names, counts, choose=True):
        super().__init__(parent)
        self.title(title)
        self.result = None
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        self.chosen = {}
        self.target = tk.StringVar(value=names[0])
        if choose:
            ttk.Label(frame, text="Diese Schreibweisen ändern:").grid(row=0, column=0, columnspan=2, sticky="w")
            for row, name in enumerate(names, start=1):
                self.chosen[name] = tk.BooleanVar(value=True)
                ttk.Checkbutton(frame, variable=self.chosen[name], command=self._update).grid(row=row, column=0, sticky="w")
                ttk.Radiobutton(
                    frame, text=f"{name} ({counts[name]})", value=name, variable=self.target, command=self._take,
                ).grid(row=row, column=1, sticky="w")
            ttk.Label(
                frame, foreground="#596579", text="Haken: wird geändert. Punkt: diese Schreibweise übernehmen.",
            ).grid(row=len(names) + 1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        else:
            self.chosen[names[0]] = tk.BooleanVar(value=True)
            ttk.Label(frame, text=f"{names[0]} ({counts[names[0]]})").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(frame, text="Neuer Name:").grid(row=len(names) + 2, column=0, columnspan=2, sticky="w", pady=(10, 2))
        self.entry = ttk.Entry(frame, width=50)
        self.entry.grid(row=len(names) + 3, column=0, columnspan=2, sticky="ew")
        self.entry.insert(0, names[0])
        self.summary = ttk.Label(frame, foreground="#596579")
        self.summary.grid(row=len(names) + 4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=len(names) + 5, column=0, columnspan=2, sticky="e", pady=(10, 0))
        self.ok = ttk.Button(buttons, text="Übernehmen", command=self._accept)
        self.ok.pack(side="left")
        ttk.Button(buttons, text="Abbrechen", command=self.destroy).pack(side="left", padx=(8, 0))
        frame.columnconfigure(1, weight=1)
        self.counts = counts
        self.entry.bind("<KeyRelease>", lambda _event: self._update())
        self.bind("<Return>", lambda _event: self._accept())
        self.bind("<Escape>", lambda _event: self.destroy())
        self._update()
        self.transient(parent)
        self.grab_set()
        self.entry.focus_set()
        self.entry.select_range(0, "end")
        self.wait_window()

    def _take(self):
        self.entry.delete(0, "end")
        self.entry.insert(0, self.target.get())
        self.chosen[self.target.get()].set(True)
        self._update()

    def _selected(self):
        new = self.entry.get().strip()
        return [name for name, chosen in self.chosen.items() if chosen.get() and name != new], new

    def _update(self):
        old, new = self._selected()
        events = sum(self.counts[name] for name in old)
        self.summary.config(
            text=f"{events} {'Eintrag wird' if events == 1 else 'Einträge werden'} auf „{new}“ geändert." if old and new
            else "Nichts zu ändern."
        )
        self.ok.config(state="normal" if old and new else "disabled")

    def _accept(self):
        old, new = self._selected()
        if old and new:
            self.result = (old, new)
            self.destroy()


class FamilyTreeApp:
    DESCENDANT_GENERATIONS = tuple(range(2, 13))

    def __init__(self, root):
        self.root = root
        try:
            if WINDOWS:
                root.iconbitmap(default=str(Path(__file__).with_name("symbol.ico")))
            else:
                self.icon = tk.PhotoImage(file=str(Path(__file__).with_name("symbol.png")))
                root.iconphoto(True, self.icon)
        except tk.TclError:
            pass  # Ohne Symboldatei startet das Programm mit dem Standardsymbol.
        self.document = new_document()
        self.file_path = None
        self.dirty = False
        self.selected_xref = None
        self.relation_refs = [None, None]
        self.history = History()
        self.revision = self.last_revision = self.saved_revision = 0
        self.check_outdated = self.statistics_outdated = self.descendants_outdated = self.places_outdated = True
        self.fan_outdated = True
        self.print_folder = None
        self.print_count = 0
        self._build_ui()
        self.root.bind_class("Toplevel", "<Map>", self._design_dialog, add="+")
        self._apply_design()
        self._refresh_people()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self._update_title()

    def _build_ui(self):
        self.root.title(APP_NAME)
        self.root.geometry("1100x720")
        self.root.minsize(800, 550)
        self.card_name_font = tkfont.Font(family=UI_FONT, size=10, weight="bold")
        self.card_info_font = tkfont.Font(family=UI_FONT, size=8)
        menu = tk.Menu(self.root)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Neu", command=self._new)
        file_menu.add_command(label="Öffnen…", command=self._open)
        file_menu.add_separator()
        file_menu.add_command(label="Speichern", command=self._save)
        file_menu.add_command(label="Speichern unter…", command=self._save_as)
        file_menu.add_separator()
        file_menu.add_command(label="Drucken und Exportieren…", accelerator="Strg+P", command=self._export)
        file_menu.add_command(label="Sicherungsordner öffnen", command=self._open_backups)
        file_menu.add_separator()
        file_menu.add_command(label="Beenden", command=self._close)
        menu.add_cascade(label="Datei", menu=file_menu)
        self.edit_menu = tk.Menu(menu, tearoff=False)
        self.edit_menu.add_command(label="Rückgängig", accelerator="Strg+Z", command=self._undo)
        self.edit_menu.add_command(label="Wiederherstellen", accelerator="Strg+Y", command=self._redo)
        menu.add_cascade(label="Bearbeiten", menu=self.edit_menu)
        view_menu = tk.Menu(menu, tearoff=False)
        self.design = tk.StringVar(value=theme.load_mode())
        for mode, label in theme.MODES:
            view_menu.add_radiobutton(label=label, value=mode, variable=self.design, command=self._choose_design)
        menu.add_cascade(label="Design", menu=view_menu)
        help_menu = tk.Menu(menu, tearoff=False)
        help_menu.add_command(label=f"Über {APP_NAME}", command=self._about)
        menu.add_cascade(label="Hilfe", menu=help_menu)
        self.root.config(menu=menu)
        for key, command in (("z", self._undo), ("Z", self._undo), ("y", self._redo), ("Y", self._redo), ("p", self._export), ("P", self._export)):
            self.root.bind(f"<Control-{key}>", lambda _event, action=command: action())

        toolbar = ttk.Frame(self.root, padding=(10, 8))
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="Person hinzufügen", command=self._add_person).pack(side="left")
        ttk.Button(toolbar, text="Speichern", command=self._save).pack(side="left", padx=8)
        self.undo_button = ttk.Button(toolbar, text="Rückgängig", command=self._undo)
        self.undo_button.pack(side="left")
        self.redo_button = ttk.Button(toolbar, text="Wiederherstellen", command=self._redo)
        self.redo_button.pack(side="left", padx=8)
        ttk.Button(toolbar, text="Drucken…", command=self._export).pack(side="left")
        self.status = ttk.Label(toolbar, text="Keine Datei geöffnet")
        self.status.pack(side="right")

        body = ttk.Panedwindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        left = ttk.Frame(body, padding=8)
        right = ttk.Frame(body, padding=8)
        body.add(left, weight=1)
        body.add(right, weight=4)

        ttk.Label(left, text="Personen").pack(anchor="w")
        self.search = tk.StringVar()
        search_entry = ttk.Entry(left, textvariable=self.search)
        search_entry.pack(fill="x", pady=(5, 6))
        self.search.trace_add("write", lambda *_args: self._refresh_people())
        list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        self.people_list = tk.Listbox(list_frame, exportselection=False, activestyle="dotbox")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.people_list.yview)
        self.people_list.configure(yscrollcommand=scrollbar.set)
        self.people_list.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.people_list.bind("<<ListboxSelect>>", self._list_selected)
        self.people_list.bind("<Double-Button-1>", self._edit_person)

        views = self.views = ttk.Notebook(right)
        views.pack(fill="both", expand=True)
        family_tab = ttk.Frame(views, padding=6)
        ancestor_tab = ttk.Frame(views, padding=6)
        views.add(family_tab, text="Familienansicht")
        views.add(ancestor_tab, text="Vorfahren horizontal")
        self.content_panes = ttk.Panedwindow(family_tab, orient="vertical")
        self.content_panes.pack(fill="both", expand=True)
        chart_frame = ttk.Frame(self.content_panes)
        self.canvas = ThemedCanvas(chart_frame, background="#E8E8E8", highlightthickness=0)
        x_scroll = ttk.Scrollbar(chart_frame, orient="horizontal", command=self.canvas.xview)
        y_scroll = ttk.Scrollbar(chart_frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=x_scroll.set, yscrollcommand=y_scroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        chart_frame.rowconfigure(0, weight=1)
        chart_frame.columnconfigure(0, weight=1)
        self._bind_wheel(self.canvas)

        details = ttk.Frame(self.content_panes, padding=(0, 8, 0, 0))
        summary = ttk.Frame(details)
        summary.pack(fill="x")
        self.details = ttk.Label(summary, text="Öffne eine GEDCOM-Datei oder erstelle eine neue Datei.", justify="left")
        self.details.pack(side="left", fill="x", expand=True)
        self.edit_button = ttk.Button(summary, text="Bearbeiten", command=self._edit_person, state="disabled")
        self.edit_button.pack(side="right")
        self.delete_button = ttk.Button(summary, text="Löschen", command=self._delete_person, state="disabled")
        self.delete_button.pack(side="right", padx=8)
        self.biography_button = ttk.Button(
            summary, text="Biografie bearbeiten…", command=self._edit_biography, state="disabled"
        )
        self.biography_button.pack(side="right")

        biography_panel = ttk.LabelFrame(details, text="Biografie", padding=6)
        biography_panel.pack(fill="both", expand=True, pady=(8, 0))
        biography_scroll = ttk.Scrollbar(biography_panel, orient="vertical")
        self.biography = tk.Text(
            biography_panel,
            height=12,
            wrap="word",
            font=("Arial", 11),
            background="#E8E8E8",
            yscrollcommand=biography_scroll.set,
            state="disabled",
        )
        biography_scroll.configure(command=self.biography.yview)
        self.biography.pack(side="left", fill="both", expand=True)
        biography_scroll.pack(side="right", fill="y")
        self.content_panes.add(chart_frame, weight=3)
        self.content_panes.add(details, weight=2)
        self.root.after(100, self._position_content_sash)

        self.ancestor_canvas = ThemedCanvas(ancestor_tab, background="#E8E8E8", highlightthickness=0)
        ancestor_x_scroll = ttk.Scrollbar(ancestor_tab, orient="horizontal", command=self.ancestor_canvas.xview)
        ancestor_y_scroll = ttk.Scrollbar(ancestor_tab, orient="vertical", command=self.ancestor_canvas.yview)
        self.ancestor_canvas.configure(
            xscrollcommand=ancestor_x_scroll.set,
            yscrollcommand=ancestor_y_scroll.set,
        )
        self.ancestor_canvas.grid(row=0, column=0, sticky="nsew")
        ancestor_y_scroll.grid(row=0, column=1, sticky="ns")
        ancestor_x_scroll.grid(row=1, column=0, sticky="ew")
        ancestor_tab.rowconfigure(0, weight=1)
        ancestor_tab.columnconfigure(0, weight=1)
        self._bind_wheel(self.ancestor_canvas)
        self._build_fan_tab(views)
        self._build_descendant_tab(views)
        self._build_relation_tab(views)
        self._build_birthday_tab(views)
        self._build_statistics_tab(views)
        self._build_places_tab(views)
        self._build_check_tab(views)

    def _scrolled_canvas(self, tab, row):
        canvas = ThemedCanvas(tab, background="#E8E8E8", highlightthickness=0)
        x_scroll = ttk.Scrollbar(tab, orient="horizontal", command=canvas.xview)
        y_scroll = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
        canvas.configure(xscrollcommand=x_scroll.set, yscrollcommand=y_scroll.set)
        canvas.grid(row=row, column=0, sticky="nsew")
        y_scroll.grid(row=row, column=1, sticky="ns")
        x_scroll.grid(row=row + 1, column=0, sticky="ew")
        tab.rowconfigure(row, weight=1)
        tab.columnconfigure(0, weight=1)
        self._bind_wheel(canvas)
        return canvas

    def _bind_wheel(self, canvas):
        """Mausrad blättert hoch und runter, mit gedrückter Umschalttaste nach links und rechts."""
        bind_wheel(canvas, lambda event: self._scroll_wheel(canvas, event))
        bind_wheel(canvas, lambda event: self._scroll_wheel(canvas, event, sideways=True), "Shift-")

    @staticmethod
    def _scroll_wheel(canvas, event, sideways=False):
        view, scroll = (canvas.xview, canvas.xview_scroll) if sideways else (canvas.yview, canvas.yview_scroll)
        if view() != (0.0, 1.0):
            scroll(-1 if wheel_up(event) else 1, "units")

    def _build_descendant_tab(self, views):
        tab = self.descendant_tab = ttk.Frame(views, padding=6)
        views.add(tab, text="Nachfahren")
        bar = ttk.Frame(tab)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Label(bar, text="Generationen:").pack(side="left")
        self.descendant_generations = tk.IntVar(value=4)
        box = ttk.Combobox(
            bar, values=self.DESCENDANT_GENERATIONS, textvariable=self.descendant_generations, width=3, state="readonly"
        )
        box.pack(side="left", padx=6)
        box.bind("<<ComboboxSelected>>", lambda _event: self._refresh_descendants())
        self.descendant_note = ttk.Label(bar)
        self.descendant_note.pack(side="left", padx=8)
        self.descendant_canvas = self._scrolled_canvas(tab, 1)

    def _refresh_descendants(self):
        """Der Baum wird erst gezeichnet, wenn sein Reiter sichtbar ist."""
        self.descendants_outdated = True
        self._refresh_visible_tab()

    def _draw_descendant_tree(self):
        self.descendants_outdated = False
        canvas = self.descendant_canvas
        canvas.delete("all")
        tree = None
        if self.selected_xref:
            tree = descendant_tree(self.document, self.selected_xref, self.descendant_generations.get())
        if tree is None:
            self.descendant_note.config(text="")
            canvas.configure(scrollregion=(0, 0, 700, 300))
            canvas.create_text(
                350, 145, text="Wähle links eine Person aus, um ihre Nachfahren anzuzeigen.",
                fill="#596579", font=(UI_FONT, 12),
            )
            return
        self.descendant_note.config(text=tree_summary(tree))
        people = {person.xref: person for person in self.document.persons}
        info_height = self.card_info_font.metrics("linespace")
        placed, count = arrange(tree.root)
        cards = []
        for node, row in placed:
            person = people[node.ref]
            dates = " · ".join(
                value for value in (person.event_value("BIRT", "DATE"), person.event_value("DEAT", "DATE")) if value
            )
            notes = node_notes(node, lambda ref: people[ref].given_first_name, lambda ref: people[ref].sex)
            blocks = [(person.given_first_name, self.card_name_font)]
            blocks += [(text, self.card_info_font) for text in [dates, *notes] if text]
            blocks = [
                (text, font, self._wrapped_line_count(text, font), 3 if index else 0, "#596579" if index else "#1f2937")
                for index, (text, font) in enumerate(blocks)
            ]
            height = sum(lines * font.metrics("linespace") + gap for _text, font, lines, gap, _color in blocks) + 16
            cards.append((node, row, blocks, max(height, 4 * info_height)))
        pitch = max(height for *_rest, height in cards) + 14
        positions = {id(node): (100 + (node.generation - 1) * 200, 20 + int((row + 0.5) * pitch)) for node, row in placed}
        for node, _row in placed:
            x, y = positions[id(node)]
            for child in node.children:
                child_x, child_y = positions[id(child)]
                canvas.create_line(x + 76, y, x + 100, y, x + 100, child_y, child_x - 76, child_y, fill="#94a3b8", width=2)
        for index, (node, _row, blocks, height) in enumerate(cards):
            x, y = positions[id(node)]
            selected = node.ref == self.selected_xref
            tag = f"descendant_{index}"
            canvas.create_rectangle(
                x - 76, y - height / 2, x + 76, y + height / 2, width=2, tags=(tag,),
                fill="#dbeafe" if selected else "#ffffff", outline="#2563eb" if selected else "#9aa7b8",
            )
            self._draw_card_text(canvas, tag, people[node.ref], x, y, blocks)
            canvas.tag_bind(tag, "<Button-1>", lambda _event, ref=node.ref: self._select(ref))
        height = 40 + count * pitch
        canvas.configure(scrollregion=(0, 0, 200 * max(node.generation for node, _row in placed) + 20, height))
        canvas.xview_moveto(0)
        canvas.update_idletasks()
        canvas.yview_moveto(max(0, (positions[id(tree.root)][1] - canvas.winfo_height() / 2) / height))

    def _build_statistics_tab(self, views):
        tab = self.statistics_tab = ttk.Frame(views, padding=6)
        views.add(tab, text="Statistik")
        self.statistics = []
        self.statistics_canvas = self._scrolled_canvas(tab, 0)
        self.statistics_canvas.bind("<Configure>", lambda _event: self._draw_statistics())

    def _update_statistics(self):
        self.statistics_outdated = False
        self.statistics = collect_statistics(self.document, date.today())
        self._draw_statistics()

    def _draw_statistics(self):
        """Ordnet die Abschnitte als Karten in so vielen Spalten an, wie nebeneinander passen."""
        canvas = self.statistics_canvas
        canvas.delete("all")
        available = max(canvas.winfo_width(), 340)
        columns = max(1, min(3, (available - 10) // 330))
        width = min(520, (available - 10) // columns - 10)
        line = self.card_info_font.metrics("linespace")
        text_font = tkfont.nametofont("TkDefaultFont")
        row_height = text_font.metrics("linespace") + 12
        bottoms = [10] * columns
        for number, section in enumerate(self.statistics):
            column = bottoms.index(min(bottoms))
            left, top = 10 + column * (width + 10), bottoms[column]
            height = 40 + len(section.rows) * row_height + (line + 6 if section.note else 0)
            canvas.create_rectangle(left, top, left + width, top + height, fill="#ffffff", outline="#cbd5e1")
            canvas.create_text(left + 12, top + 18, text=section.title, anchor="w", font=self.card_name_font, fill="#1f2937")
            for index, row in enumerate(section.rows):
                y = top + 36 + index * row_height
                tag = f"statistics_{number}_{index}"
                space = width - 40 - text_font.measure(row.value)
                label = row.label
                while text_font.measure(label) > space and len(label) > 1:
                    label = label.rstrip("…")[:-1] + "…"
                canvas.create_text(
                    left + 12, y + row_height / 2 - 4, text=label, anchor="w", font=text_font, tags=(tag,),
                    fill="#1d4ed8" if row.ref else "#1f2937",
                )
                canvas.create_text(
                    left + width - 12, y + row_height / 2 - 4, text=row.value, anchor="e", font=text_font, fill="#1f2937"
                )
                if row.share is not None:
                    bar = max(2, (width - 24) * row.share)
                    canvas.create_rectangle(left + 12, y + row_height - 7, left + 12 + bar, y + row_height - 3, fill="#2563eb", width=0)
                if row.ref:
                    canvas.tag_bind(tag, "<Button-1>", lambda _event, ref=row.ref: self._select(ref))
                    canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.config(cursor="hand2"))
                    canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.config(cursor=""))
            if section.note:
                canvas.create_text(
                    left + 12, top + height - 6, text=section.note, anchor="sw", font=self.card_info_font, fill="#596579"
                )
            bottoms[column] += height + 10
        canvas.configure(scrollregion=(0, 0, 10 + columns * (width + 10), max(bottoms)))

    def _build_check_tab(self, views):
        tab = self.check_tab = ttk.Frame(views, padding=6)
        views.add(tab, text="Prüfung")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        bar = ttk.Frame(tab)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.check_category = tk.StringVar(value=CATEGORIES[0])
        self.check_buttons = {}
        for category in CATEGORIES:
            button = ttk.Radiobutton(
                bar, text=category, value=category, variable=self.check_category,
                style="Toolbutton", command=self._show_issues,
            )
            button.pack(side="left", padx=(0, 6))
            self.check_buttons[category] = button
        self.issues = []
        self.issue_refs = {}
        self.issue_list = ThemedTreeview(
            tab, columns=("name", "text"), show="headings", selectmode="browse", style="Birthday.Treeview"
        )
        for column, text, width in (("name", "Nachname, Vorname", 240), ("text", "Auffälligkeit", 560)):
            self.issue_list.heading(column, text=text, anchor="w")
            self.issue_list.column(column, width=width, minwidth=120, stretch=column == "text", anchor="w")
        scrollbar = ttk.Scrollbar(tab, orient="vertical", command=self.issue_list.yview)
        self.issue_list.configure(yscrollcommand=scrollbar.set)
        self.issue_list.grid(row=1, column=0, sticky="nsew")
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.issue_list.bind("<<TreeviewSelect>>", self._issue_selected)
        self.issue_list.bind("<Double-Button-1>", self._edit_issue)
        self.check_note = ttk.Label(tab)
        self.check_note.grid(row=2, column=0, sticky="w", pady=(6, 0))
        views.bind("<<NotebookTabChanged>>", lambda _event: self._refresh_visible_tab())

    FAN_ZOOM_MIN, FAN_ZOOM_MAX, FAN_ZOOM_STEP = 0.5, 6.0, 1.2

    def _build_fan_tab(self, views):
        tab = self.fan_tab = ttk.Frame(views, padding=6)
        views.add(tab, text="Fächer")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        bar = ttk.Frame(tab)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Label(bar, text="Generationen:").pack(side="left")
        self.fan_generations = tk.IntVar(value=5)
        ttk.Spinbox(
            bar, from_=MIN_GENERATIONS, to=MAX_GENERATIONS, width=4, textvariable=self.fan_generations,
            state="readonly", command=self._draw_fan,
        ).pack(side="left", padx=(4, 12))
        ttk.Label(bar, text="Zoom:").pack(side="left")
        ttk.Button(bar, text="−", width=3, command=lambda: self._zoom_fan(1 / self.FAN_ZOOM_STEP)).pack(side="left", padx=(4, 0))
        self.fan_zoom_label = ttk.Label(bar, width=6, anchor="center")
        self.fan_zoom_label.pack(side="left")
        ttk.Button(bar, text="+", width=3, command=lambda: self._zoom_fan(self.FAN_ZOOM_STEP)).pack(side="left")
        ttk.Button(bar, text="Ganz", command=self._reset_fan_zoom).pack(side="left", padx=(4, 12))
        ttk.Button(bar, text="Drucken…", command=self._print_fan).pack(side="left")
        self.fan_info = ttk.Label(bar, foreground="#596579")
        self.fan_info.pack(side="left", padx=(12, 0))
        self.fan_zoom = 1.0
        self.fan_refs = {}
        self.fan_drag = None
        self.fan_canvas = canvas = ThemedCanvas(tab, background="#ffffff", highlightthickness=0)
        x_scroll = ttk.Scrollbar(tab, orient="horizontal", command=canvas.xview)
        y_scroll = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
        canvas.configure(xscrollcommand=x_scroll.set, yscrollcommand=y_scroll.set)
        canvas.grid(row=1, column=0, sticky="nsew")
        y_scroll.grid(row=1, column=1, sticky="ns")
        x_scroll.grid(row=2, column=0, sticky="ew")
        ttk.Label(
            tab, foreground="#596579",
            text="Links die Vaterseite, rechts die Mutterseite. Klick auf ein Feld zeigt dessen Vorfahren. "
                 "Mausrad oder + und − zoomen, mit gedrückter Maustaste verschieben.",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
        canvas.bind("<Configure>", lambda _event: self._refresh_fan())
        bind_wheel(canvas, self._fan_wheel)
        canvas.bind("<ButtonPress-1>", self._fan_press)
        canvas.bind("<B1-Motion>", self._fan_motion)
        canvas.bind("<ButtonRelease-1>", self._fan_release)
        canvas.bind("<Enter>", lambda _event: canvas.focus_set())
        for key in ("<plus>", "<KP_Add>", "<equal>"):
            canvas.bind(key, lambda _event: self._zoom_fan(self.FAN_ZOOM_STEP))
        for key in ("<minus>", "<KP_Subtract>"):
            canvas.bind(key, lambda _event: self._zoom_fan(1 / self.FAN_ZOOM_STEP))
        for key in ("<Key-0>", "<KP_0>"):
            canvas.bind(key, lambda _event: self._reset_fan_zoom())

    def _refresh_fan(self):
        """Der Fächer wird erst gezeichnet, wenn sein Reiter sichtbar ist."""
        self.fan_outdated = True
        if hasattr(self, "fan_tab"):
            self._refresh_visible_tab()

    def _fan_generations(self):
        try:
            return max(MIN_GENERATIONS, min(MAX_GENERATIONS, int(self.fan_generations.get())))
        except (tk.TclError, ValueError):
            return 5

    def _zoom_fan(self, factor, x=None, y=None):
        """Zoomt um factor; der Punkt unter (x, y) im Fenster (sonst die Fenstermitte) bleibt an seiner Stelle."""
        canvas = self.fan_canvas
        zoom = max(self.FAN_ZOOM_MIN, min(self.FAN_ZOOM_MAX, self.fan_zoom * factor))
        factor = zoom / self.fan_zoom
        if abs(factor - 1) < 1e-6:
            return
        if x is None:
            x, y = canvas.winfo_width() / 2, canvas.winfo_height() / 2
        point_x, point_y = canvas.canvasx(x) * factor, canvas.canvasy(y) * factor
        self.fan_zoom = zoom
        self._draw_fan()
        width, height = self._fan_area()
        canvas.xview_moveto(max(0.0, (point_x - x) / width))
        canvas.yview_moveto(max(0.0, (point_y - y) / height))

    def _reset_fan_zoom(self):
        self.fan_zoom = 1.0
        self._draw_fan()
        self.fan_canvas.xview_moveto(0)
        self.fan_canvas.yview_moveto(0)

    def _fan_wheel(self, event):
        self._zoom_fan(self.FAN_ZOOM_STEP if wheel_up(event) else 1 / self.FAN_ZOOM_STEP, event.x, event.y)

    def _fan_press(self, event):
        self.fan_drag = (event.x, event.y, False)
        self.fan_canvas.scan_mark(event.x, event.y)

    def _fan_motion(self, event):
        if not self.fan_drag:
            return
        start_x, start_y, moved = self.fan_drag
        if moved or abs(event.x - start_x) + abs(event.y - start_y) > 4:
            self.fan_drag = (start_x, start_y, True)
            self.fan_canvas.config(cursor="fleur")
            self.fan_canvas.scan_dragto(event.x, event.y, gain=1)

    def _fan_release(self, event):
        drag, self.fan_drag = self.fan_drag, None
        canvas = self.fan_canvas
        canvas.config(cursor="")
        if not drag or drag[2]:
            return
        for tag in canvas.gettags("current"):
            if tag in self.fan_refs:
                self._select(self.fan_refs[tag])
                return

    def _fan_area(self):
        canvas = self.fan_canvas
        width, height = max(canvas.winfo_width(), 300), max(canvas.winfo_height(), 200)
        return width * self.fan_zoom, height * self.fan_zoom

    def _draw_fan(self):
        self.fan_outdated = False
        canvas = self.fan_canvas
        view = canvas.xview()[0], canvas.yview()[0]
        canvas.delete("all")
        self.fan_refs = {}
        self.fan_zoom_label.config(text=f"{round(self.fan_zoom * 100)} %")
        width, height = self._fan_area()
        canvas.configure(scrollregion=(0, 0, width, height))
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if person is None:
            self.fan_info.config(text="")
            canvas.create_text(width / 2, height / 2, text="Wähle links eine Person aus, um ihren Ahnenfächer anzuzeigen.",
                               fill="#596579", font=(UI_FONT, 12))
            return
        radius = max(60, min(width / 2 - 12 * self.fan_zoom, height - 24 * self.fan_zoom))
        cx, cy = width / 2, (height + radius) / 2
        generations = self._fan_generations()
        # Die Schrift wächst langsamer als der Fächer: hineinzoomen zeigt mehr von langen Namen
        size = max(7, min(22, round((8 if generations > 6 else 9) * self.fan_zoom ** 0.5)))
        font = tkfont.Font(family=UI_FONT, size=size)
        bold = tkfont.Font(family=UI_FONT, size=size, weight="bold")
        wedges = fan_layout(self.document, person.xref, generations, radius,
                            char_width=font.measure("n"), line_height=font.metrics("linespace"))
        step = font.metrics("linespace")
        for wedge in wedges:
            tag = f"wedge{wedge.number}"
            points = [value for point in wedge.outline(cx, cy) for value in point]
            canvas.create_polygon(points, fill=wedge.colour, outline="#94a3b8", tags=(tag,))
            if wedge.lines:
                x, y, angle = wedge.text_position(cx, cy)
                top = -(len(wedge.lines) - 1) * step / 2
                a = math.radians(angle)
                for i, line in enumerate(wedge.lines):
                    offset = top + i * step
                    canvas.create_text(
                        x + offset * math.sin(a), y + offset * math.cos(a), text=line, angle=angle, tags=(tag,),
                        font=bold if i == 0 and wedge.generation < 4 else font, fill="#1f2937",
                    )
            if wedge.xref:
                self.fan_refs[tag] = wedge.xref
                canvas.tag_bind(tag, "<Enter>", lambda _event: self.fan_drag or canvas.config(cursor="hand2"))
                canvas.tag_bind(tag, "<Leave>", lambda _event: self.fan_drag or canvas.config(cursor=""))
        known = sum(1 for wedge in wedges if wedge.xref) - 1
        self.fan_info.config(text=f"{known} von {2 ** generations - 2} Vorfahren in {generations - 1} Generationen bekannt")
        canvas.xview_moveto(view[0])
        canvas.yview_moveto(view[1])

    def _print_fan(self):
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if person is None:
            messagebox.showinfo("Kein Fächer", "Wähle zuerst eine Person aus.", parent=self.root)
            return
        radius = 520
        wedges = fan_layout(self.document, person.xref, self._fan_generations(), radius, char_width=5.6, line_height=12.5)
        title = f"Ahnenfächer von {person.given_first_name}"
        self._open_page(html_page(title, fan_svg(wedges, radius), date.today(), print_now=True), "Drucken nicht möglich")

    def _open_page(self, page, error_title):
        try:
            path = self.print_file()
            path.write_text(page, encoding="utf-8", errors="replace")
            opened = webbrowser.open(path.as_uri(), new=2)
        except (OSError, webbrowser.Error) as error:
            messagebox.showerror(error_title, str(error), parent=self.root)
            return
        if not opened:
            messagebox.showerror(error_title, "Windows konnte keinen Browser öffnen.", parent=self.root)

    def _build_places_tab(self, views):
        tab = self.places_tab = ttk.Frame(views, padding=6)
        views.add(tab, text="Orte")
        tab.columnconfigure(0, weight=2)
        tab.columnconfigure(2, weight=3)
        tab.rowconfigure(1, weight=1)
        bar = ttk.Frame(tab)
        bar.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 6))
        ttk.Label(bar, text="Suchen:").pack(side="left")
        self.place_search = tk.StringVar()
        self.place_search.trace_add("write", lambda *_args: self._show_places())
        ttk.Entry(bar, textvariable=self.place_search, width=28).pack(side="left", padx=(4, 16))
        ttk.Label(bar, text="Sortieren:").pack(side="left")
        self.place_order = tk.StringVar(value="count")
        for value, text in (("count", "Anzahl"), ("name", "Name"), ("period", "Zeitraum")):
            ttk.Radiobutton(
                bar, text=text, value=value, variable=self.place_order, style="Toolbutton", command=self._show_places,
            ).pack(side="left", padx=(4, 0))
        self.places = {}
        self.place_list = ThemedTreeview(
            tab, columns=("name", "count", "period"), show="headings", selectmode="browse", style="Birthday.Treeview"
        )
        for column, text, width, stretch, anchor in (
            ("name", "Ort", 260, True, "w"), ("count", "Anz.", 50, False, "e"), ("period", "Zeitraum", 90, False, "center"),
        ):
            self.place_list.heading(column, text=text, anchor=anchor)
            self.place_list.column(column, width=width, minwidth=width // 2, stretch=stretch, anchor=anchor)
        scrollbar = ttk.Scrollbar(tab, orient="vertical", command=self.place_list.yview)
        self.place_list.configure(yscrollcommand=scrollbar.set)
        self.place_list.grid(row=1, column=0, sticky="nsew")
        scrollbar.grid(row=1, column=1, sticky="ns", padx=(0, 8))
        self.place_list.bind("<<TreeviewSelect>>", lambda _event: self._show_place())
        self.place_list.bind("<Button-3>", self._place_menu)
        self.place_list.bind("<F2>", lambda _event: self._rename_place())
        self.place_note = ttk.Label(tab)
        self.place_note.grid(row=2, column=0, sticky="w", pady=(6, 0))

        detail = ttk.Frame(tab)
        detail.grid(row=1, column=2, columnspan=2, sticky="nsew")
        detail.columnconfigure(0, weight=1)
        detail.rowconfigure(3, weight=1)
        self.place_title = ttk.Label(detail, font=(UI_FONT, 12, "bold"))
        self.place_title.grid(row=0, column=0, sticky="w")
        self.place_info = ttk.Label(detail, foreground="#596579")
        self.place_info.grid(row=1, column=0, sticky="w")
        hint = ttk.Frame(detail)
        hint.grid(row=2, column=0, sticky="ew", pady=(4, 6))
        hint.columnconfigure(0, weight=1)
        self.place_hint = ttk.Label(hint, foreground="#b45309", wraplength=420, justify="left")
        self.place_hint.grid(row=0, column=0, sticky="w")
        self.place_unify = ttk.Button(hint, text="Vereinheitlichen…", command=self._unify_places)
        self.place_unify.grid(row=0, column=1, sticky="e")
        self.place_unify.grid_remove()
        self.place_events = ThemedTreeview(
            detail, columns=("date", "kind", "person"), show="headings", selectmode="browse", style="Birthday.Treeview"
        )
        for column, text, width, stretch in (
            ("date", "Datum", 110, False), ("kind", "Ereignis", 110, False), ("person", "Person", 260, True),
        ):
            self.place_events.heading(column, text=text, anchor="w")
            self.place_events.column(column, width=width, minwidth=60, stretch=stretch, anchor="w")
        event_scroll = ttk.Scrollbar(detail, orient="vertical", command=self.place_events.yview)
        self.place_events.configure(yscrollcommand=event_scroll.set)
        self.place_events.grid(row=3, column=0, sticky="nsew")
        event_scroll.grid(row=3, column=1, sticky="ns")
        self.place_event_refs = {}
        self.place_events.bind("<<TreeviewSelect>>", self._place_event_selected)
        self.place_events.bind("<Double-Button-1>", self._edit_place_event)
        ttk.Label(
            tab, foreground="#596579",
            text="Klick wählt die Person aus, Doppelklick öffnet sie zum Bearbeiten. Rechtsklick auf einen Ort: umbenennen.",
        ).grid(row=2, column=2, columnspan=2, sticky="w", pady=(6, 0))
        self.place_similar = []

    def _update_places(self):
        self.places_outdated = False
        self.places = {place.name: place for place in collect_places(self.document)}
        self._show_places()

    def _show_places(self):
        if not hasattr(self, "place_list"):
            return
        selected = self._selected_place()
        query = self.place_search.get().strip().casefold()
        shown = [place for place in self.places.values() if query in place.name.casefold()]
        self.place_list.delete(*self.place_list.get_children())
        for place in sort_places(shown, self.place_order.get()):
            self.place_list.insert("", "end", iid=place.name, values=(place.name, len(place.events), place.period))
        events = sum(len(place.events) for place in self.places.values())
        places = "1 Ort" if len(self.places) == 1 else f"{len(self.places)} Orte"
        found = f"{len(shown)} von {places}" if query else places
        self.place_note.config(text=f"{found} · {events} {'Ereignis' if events == 1 else 'Ereignisse'} mit Ort")
        if selected and self.place_list.exists(selected):
            self.place_list.selection_set(selected)
            self.place_list.see(selected)
        self._show_place()

    def _selected_place(self):
        selection = self.place_list.selection()
        return selection[0] if selection else None

    def _show_place(self):
        name = self._selected_place()
        place = self.places.get(name) if name else None
        self.place_events.delete(*self.place_events.get_children())
        self.place_event_refs = {}
        self.place_similar = []
        if not place:
            self.place_title.config(text="Ort auswählen" if self.places else "Keine Orte eingetragen")
            self.place_info.config(text="")
            self.place_hint.config(text="")
            self.place_unify.grid_remove()
            return
        count = len(place.events)
        self.place_title.config(text=place.name)
        self.place_info.config(text=f"{count} {'Ereignis' if count == 1 else 'Ereignisse'}"
                               + (f", {place.period}" if place.period else ""))
        for event in place.events:
            row = self.place_events.insert("", "end", values=(event.date or "–", event.kind, event.label))
            self.place_event_refs[row] = event.ref
        self.place_similar = similar(place.name, list(self.places))
        if self.place_similar:
            names = ", ".join(f"{other} ({len(self.places[other].events)})" for other in self.place_similar)
            self.place_hint.config(text=f"Ähnliche Schreibweisen: {names}")
            self.place_unify.grid()
        else:
            self.place_hint.config(text="")
            self.place_unify.grid_remove()

    def _place_event_selected(self, _event=None):
        selection = self.place_events.selection()
        if selection and self.place_event_refs.get(selection[0]):
            self._select(self.place_event_refs[selection[0]])

    def _edit_place_event(self, event):
        ref = self.place_event_refs.get(self.place_events.identify_row(event.y))
        if ref:
            self._select(ref)
            self._edit_person()

    def _place_menu(self, event):
        row = self.place_list.identify_row(event.y)
        if not row:
            return
        self.place_list.selection_set(row)
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="Umbenennen…", command=self._rename_place)
        if similar(row, list(self.places)):
            menu.add_command(label="Vereinheitlichen…", command=self._unify_places)
        menu.tk_popup(event.x_root, event.y_root)

    def _rename_place(self):
        name = self._selected_place()
        if name:
            self._apply_place_dialog("Ort umbenennen", [name], choose=False)

    def _unify_places(self):
        name = self._selected_place()
        if name:
            names = sorted([name] + similar(name, list(self.places)), key=lambda other: -len(self.places[other].events))
            self._apply_place_dialog("Schreibweisen vereinheitlichen", names, choose=True)

    def _apply_place_dialog(self, title, names, choose):
        counts = {name: len(self.places[name].events) for name in names}
        result = PlaceDialog(self.root, title, names, counts, choose).result
        if not result:
            return
        old, new = result
        selected = self.selected_xref

        def action():
            rename_place(self.document, old, new)
            return selected

        self._change("Ort umbenennen" if len(old) == 1 else "Orte vereinheitlichen", action)
        self._update_places()
        if self.place_list.exists(new):
            self.place_list.selection_set(new)
            self.place_list.see(new)

    def _update_check(self):
        """Die Prüfung läuft erst, wenn ihr Reiter sichtbar ist."""
        self.check_outdated = self.statistics_outdated = self.places_outdated = True
        self._refresh_visible_tab()

    def _refresh_visible_tab(self):
        visible = self.views.select()
        if self.birthdays_outdated and visible == str(self.birthday_tab):
            self._update_birthdays()
        if self.check_outdated and visible == str(self.check_tab):
            self._run_check()
        if self.descendants_outdated and visible == str(self.descendant_tab):
            self._draw_descendant_tree()
        if self.statistics_outdated and visible == str(self.statistics_tab):
            self._update_statistics()
        if self.places_outdated and visible == str(self.places_tab):
            self._update_places()
        if self.fan_outdated and visible == str(self.fan_tab):
            self._draw_fan()

    def _run_check(self):
        self.check_outdated = False
        self.issues = check_document(self.document, date.today())
        for category, button in self.check_buttons.items():
            count = sum(issue.category == category for issue in self.issues)
            button.config(text=f"{category} ({count})")
        self._show_issues()

    def _show_issues(self):
        position = self.issue_list.yview()[0]
        self.issue_list.delete(*self.issue_list.get_children())
        self.issue_refs = {}
        category = self.check_category.get()
        for issue in self.issues:
            if issue.category == category:
                row = self.issue_list.insert("", "end", values=(issue.name, issue.text))
                self.issue_refs[row] = issue.xref
        self.issue_list.yview_moveto(position)
        self.check_note.config(
            text="Klick wählt die Person aus, Doppelklick öffnet sie zum Bearbeiten."
            if self.issue_refs else "Keine Auffälligkeiten gefunden."
        )

    def _issue_selected(self, _event=None):
        selection = self.issue_list.selection()
        if selection and self.issue_refs.get(selection[0]):
            self._select(self.issue_refs[selection[0]])

    def _edit_issue(self, event):
        ref = self.issue_refs.get(self.issue_list.identify_row(event.y))
        if ref:
            self._select(ref)
            self._edit_person()

    def _build_birthday_tab(self, views):
        tab = self.birthday_tab = ttk.Frame(views, padding=6)
        views.add(tab, text="Geburtstage")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(3, weight=1)
        month_bar = ttk.Frame(tab)
        month_bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.birthday_month = tk.IntVar(value=date.today().month)
        for number, name in enumerate(MONTHS + ("Ganzes Jahr",), start=1):
            month_bar.columnconfigure(number, weight=1)
            ttk.Radiobutton(
                month_bar,
                text=name if number == 13 else name[:3],
                value=number % 13,
                variable=self.birthday_month,
                style="Toolbutton",
                command=self._update_birthdays,
            ).grid(row=0, column=number, sticky="ew", padx=1)
        self.birthday_deceased = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            tab,
            text="Verstorbene anzeigen",
            variable=self.birthday_deceased,
            command=self._update_birthdays,
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.birthday_title = ttk.Label(tab, font=(UI_FONT, 12, "bold"))
        self.birthday_title.grid(row=2, column=0, sticky="w", pady=(6, 4))
        ttk.Style(self.root).configure(
            "Birthday.Treeview", rowheight=tkfont.nametofont("TkDefaultFont").metrics("linespace") + 8
        )
        self.birthday_list = ThemedTreeview(
            tab, columns=("day", "name", "year", "age"), show="headings", selectmode="browse", style="Birthday.Treeview"
        )
        for column, text, width, stretch, anchor in (
            ("day", "Tag", 60, False, "e"), ("name", "Name", 300, True, "w"),
            ("year", "Geboren", 80, False, "center"), ("age", "Alter", 180, False, "w"),
        ):
            self.birthday_list.heading(column, text=text, anchor=anchor)
            self.birthday_list.column(column, width=width, minwidth=width // 2, stretch=stretch, anchor=anchor)
        self.birthday_list.tag_configure("deceased", foreground="#7b8494")
        self.birthday_list.tag_configure("today", background="#fde68a", foreground="#1f2937")
        self.birthday_list.tag_configure("month", background="#dbeafe", font=self.card_name_font)
        scrollbar = ttk.Scrollbar(tab, orient="vertical", command=self.birthday_list.yview)
        self.birthday_list.configure(yscrollcommand=scrollbar.set)
        self.birthday_list.grid(row=3, column=0, sticky="nsew")
        scrollbar.grid(row=3, column=1, sticky="ns")
        self.birthday_list.bind("<<TreeviewSelect>>", self._birthday_selected)
        self.birthday_note = ttk.Label(tab)
        self.birthday_note.grid(row=4, column=0, sticky="w", pady=(6, 0))
        self._update_birthdays()

    def _refresh_birthdays(self):
        """Die Liste wird erst berechnet, wenn ihr Reiter sichtbar ist."""
        self.birthdays_outdated = True
        self._refresh_visible_tab()

    def _update_birthdays(self):
        self.birthdays_outdated = False
        birthdays, undated = collect_birthdays(self.document, date.today(), self.birthday_deceased.get())
        month = self.birthday_month.get()
        shown = [item for item in birthdays if month in (0, item.month)]
        self.birthday_list.delete(*self.birthday_list.get_children())
        self.birthday_refs = {}
        previous_month = None
        for item in shown:
            if month == 0 and item.month != previous_month:
                previous_month = item.month
                self.birthday_list.insert("", "end", values=("", MONTHS[item.month - 1], "", ""), tags=("month",))
            tag = "today" if item.is_today else "deceased" if item.deceased else ""
            row = self.birthday_list.insert(
                "", "end",
                values=(f"{item.day}.", item.person.given_first_name, item.year or "", item.age_text),
                tags=(tag,) if tag else (),
            )
            self.birthday_refs[row] = item.person.xref
        count = "1 Geburtstag" if len(shown) == 1 else f"{len(shown)} Geburtstage"
        self.birthday_title.config(text=f"{MONTHS[month - 1] if month else 'Ganzes Jahr'} – {count}")
        people = "1 Person" if undated == 1 else f"{undated} Personen"
        self.birthday_note.config(text=f"Ohne genaues Geburtsdatum: {people}" if undated else "")

    def _birthday_selected(self, _event=None):
        selection = self.birthday_list.selection()
        if selection and selection[0] in self.birthday_refs:
            self._select(self.birthday_refs[selection[0]])

    def _build_relation_tab(self, views):
        tab = ttk.Frame(views, padding=6)
        views.add(tab, text="Beziehung")
        controls = ttk.Frame(tab)
        controls.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        controls.columnconfigure(1, weight=1)
        self.relation_labels = []
        for index in range(2):
            ttk.Button(
                controls,
                text=f"Auswahl als Person {index + 1}",
                command=lambda slot=index: self._set_relation_person(slot),
            ).grid(row=index, column=0, sticky="ew", pady=2)
            label = ttk.Label(controls)
            label.grid(row=index, column=1, sticky="ew", padx=8)
            self.relation_labels.append(label)
        ttk.Button(controls, text="Tauschen", command=self._swap_relation).grid(row=0, column=2, sticky="ew", pady=2)
        ttk.Button(controls, text="Leeren", command=self._clear_relation).grid(row=1, column=2, sticky="ew", pady=2)
        self.relation_title = ttk.Label(tab, font=(UI_FONT, 12, "bold"), justify="left")
        self.relation_title.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.relation_details = ttk.Label(tab, justify="left")
        self.relation_details.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(2, 6))
        self.relation_canvas = ThemedCanvas(tab, background="#E8E8E8", highlightthickness=0)
        x_scroll = ttk.Scrollbar(tab, orient="horizontal", command=self.relation_canvas.xview)
        y_scroll = ttk.Scrollbar(tab, orient="vertical", command=self.relation_canvas.yview)
        self.relation_canvas.configure(xscrollcommand=x_scroll.set, yscrollcommand=y_scroll.set)
        self.relation_canvas.grid(row=3, column=0, sticky="nsew")
        y_scroll.grid(row=3, column=1, sticky="ns")
        x_scroll.grid(row=4, column=0, sticky="ew")
        tab.rowconfigure(3, weight=1)
        tab.columnconfigure(0, weight=1)
        tab.bind("<Configure>", self._wrap_relation_text)
        self._update_relation()

    def _wrap_relation_text(self, event):
        for label in (self.relation_title, self.relation_details):
            label.config(wraplength=max(200, event.width - 20))

    def _set_relation_person(self, slot):
        if not self.selected_xref:
            messagebox.showinfo("Keine Person ausgewählt", "Wähle zuerst links in der Liste eine Person aus.", parent=self.root)
            return
        self.relation_refs[slot] = self.selected_xref
        self._update_relation()

    def _swap_relation(self):
        self.relation_refs.reverse()
        self._update_relation()

    def _clear_relation(self):
        self.relation_refs = [None, None]
        self._update_relation()

    def _update_relation(self):
        """Berechnet die Beziehung neu und zeichnet den Weg zwischen den beiden Personen."""
        finder = RelationshipFinder(self.document)
        self.relation_refs = [ref if ref in finder.people else None for ref in self.relation_refs]
        for label, ref in zip(self.relation_labels, self.relation_refs):
            label.config(text=f"{finder.people[ref].given_first_name}  [{ref}]" if ref else "(noch nicht gewählt)")
        self.relation_canvas.delete("all")
        self.relation_canvas.configure(scrollregion=(0, 0, 1, 1))
        title = details = ""
        if None in self.relation_refs:
            title = "Wie sind zwei Personen verwandt?"
            details = "Wähle links in der Liste eine Person aus und übernimm sie als Person 1, danach eine zweite als Person 2."
        else:
            relationship = finder.find(*self.relation_refs)
            if relationship is None:
                title = "Keine Verbindung gefunden."
                details = "In dieser Datei führt kein Weg über Eltern, Kinder oder Partner von der einen zur anderen Person."
            else:
                title = relationship.title
                details = "\n".join(relationship.details)
                self._draw_relation(finder, relationship)
        self.relation_title.config(text=title)
        self.relation_details.config(text=details)

    def _draw_relation(self, finder, relationship):
        canvas = self.relation_canvas
        people = [finder.people[ref] for ref in relationship.path]
        # Eltern stehen eine Reihe höher, Kinder tiefer; bei Partnern und beim Richtungswechsel beginnt eine neue Spalte.
        cells = [(0, 0)]
        for index, step in enumerate(relationship.steps):
            column, row = cells[-1]
            before = relationship.steps[index - 1] if index else None
            if step == PARTNER or (before in (PARENT, CHILD) and before != step):
                column += 1
            cells.append((column, row + {PARENT: -1, CHILD: 1, PARTNER: 0}[step]))
        heights = {}
        for person, (_column, row) in zip(people, cells):
            heights[row] = max(heights.get(row, 0), self._person_card_layout(person)[0])
        row_y = {}
        top = 24
        for row in sorted(heights):
            row_y[row] = top + heights[row] / 2
            top += heights[row] + 56
        positions = [(110 + column * 250, row_y[row]) for column, row in cells]
        canvas.configure(scrollregion=(0, 0, max(x for x, _y in positions) + 110, top - 32))

        for index, step in enumerate(relationship.steps):
            (x0, y0), (x1, y1) = positions[index], positions[index + 1]
            if step == PARTNER:
                line = (x0 + 76, y0, x1 - 76, y1)
            else:
                direction = -1 if step == PARENT else 1
                line = (
                    x0, y0 + direction * self._person_card_layout(people[index])[0] / 2,
                    x1, y1 - direction * self._person_card_layout(people[index + 1])[0] / 2,
                )
            canvas.create_line(*line, fill="#94a3b8", width=2, arrow="last")
            label = canvas.create_text(
                (line[0] + line[2]) / 2, (line[1] + line[3]) / 2,
                text=finder.step_label(step, relationship.path[index + 1]),
                font=self.card_info_font, fill="#1f2937",
            )
            x_min, y_min, x_max, y_max = canvas.bbox(label)
            background = canvas.create_rectangle(x_min - 3, y_min, x_max + 3, y_max, fill="#E8E8E8", outline="")
            canvas.tag_lower(background, label)
        for index, (person, (x, y)) in enumerate(zip(people, positions)):
            height, blocks = self._person_card_layout(person)
            endpoint = index in (0, len(people) - 1)
            tag = f"relation_{index}"
            canvas.create_rectangle(
                x - 76, y - height / 2, x + 76, y + height / 2,
                fill="#dbeafe" if endpoint else "#ffffff", outline="#2563eb" if endpoint else "#9aa7b8",
                width=2, tags=(tag,),
            )
            self._draw_card_text(canvas, tag, person, x, y, blocks)
            canvas.tag_bind(tag, "<Button-1>", lambda _event, ref=person.xref: self._select(ref))
        canvas.xview_moveto(0)
        canvas.yview_moveto(0)

    def _position_content_sash(self):
        height = self.content_panes.winfo_height()
        if height > 1:
            self.content_panes.sashpos(0, int(height * 0.62))

    def _refresh_people(self):
        query = self.search.get().casefold()
        persons = sorted(self.document.persons, key=lambda person: person.sort_key)
        self.visible_xrefs = []
        self.people_list.delete(0, tk.END)
        for person in persons:
            if query in person.name.casefold():
                self.visible_xrefs.append(person.xref)
                self.people_list.insert(tk.END, person.name)
        if self.selected_xref not in self.visible_xrefs:
            self.selected_xref = None
            self._update_details()
        self._draw_tree()
        self._draw_ancestor_tree()
        self._refresh_descendants()
        self._refresh_fan()

    def _list_selected(self, _event=None):
        selection = self.people_list.curselection()
        if selection:
            self._select(self.visible_xrefs[selection[0]])

    def _select(self, xref):
        person = self.document.person(xref)
        if person is None:
            return
        self.selected_xref = xref
        self.people_list.selection_clear(0, tk.END)
        if xref in self.visible_xrefs:
            index = self.visible_xrefs.index(xref)
            self.people_list.selection_set(index)
            self.people_list.see(index)
        self._update_details()
        self._draw_tree()
        self._draw_ancestor_tree()
        self._refresh_descendants()
        self._refresh_fan()

    def _update_details(self):
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if not person:
            self.details.config(text="Wähle links eine Person aus, um Details und Familienbeziehungen zu sehen.")
            self.edit_button.config(state="disabled")
            self.delete_button.config(state="disabled")
            self.biography_button.config(state="disabled")
            self._set_biography("")
            return
        rows = [person.name, f"Kennung: {person.xref}"]
        if person.sex:
            rows.append(f"Geschlecht: {person.sex}")
        birth = " · ".join(value for value in (person.event_value("BIRT", "DATE"), person.event_value("BIRT", "PLAC")) if value)
        death = " · ".join(value for value in (person.event_value("DEAT", "DATE"), person.event_value("DEAT", "PLAC")) if value)
        if birth:
            rows.append(f"Geburt: {birth}")
        if death:
            rows.append(f"Tod: {death}")
        self.details.config(text="\n".join(rows))
        self._set_biography(person.display_biography)
        self.edit_button.config(state="normal")
        self.delete_button.config(state="normal")
        self.biography_button.config(state="normal")

    def _set_biography(self, text):
        self.biography.config(state="normal")
        self.biography.delete("1.0", tk.END)
        self.biography.insert("1.0", text or "Keine Biografie vorhanden.")
        for index, (start, end, url) in enumerate(find_web_links(text)):
            tag = f"bio_link_{index}"
            self.biography.tag_configure(tag, foreground=theme.color("#0563b1"), underline=True)
            self.biography.tag_bind(
                tag,
                "<Button-1>",
                lambda _event, target=url: self._open_biography_link(target),
            )
            self.biography.tag_bind(tag, "<Enter>", lambda _event: self.biography.config(cursor="hand2"))
            self.biography.tag_bind(tag, "<Leave>", lambda _event: self.biography.config(cursor="xterm"))
            self.biography.tag_add(tag, f"1.0+{start}c", f"1.0+{end}c")
        self.biography.config(state="disabled")
        self.biography.yview_moveto(0)

    def _open_biography_link(self, url):
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            messagebox.showwarning("Ungültiger Link", "Nur vollständige HTTP- und HTTPS-Links können geöffnet werden.", parent=self.root)
            return
        try:
            opened = webbrowser.open(url, new=2)
        except (OSError, webbrowser.Error, ValueError) as error:
            messagebox.showerror("Link konnte nicht geöffnet werden", str(error), parent=self.root)
            return
        if not opened:
            messagebox.showerror("Link konnte nicht geöffnet werden", "Windows konnte keinen Browser öffnen.", parent=self.root)

    def _draw_tree(self):
        self.canvas.delete("all")
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if person is None:
            self.canvas.configure(scrollregion=(0, 0, 700, 300))
            self.canvas.create_text(350, 145, text="Wähle eine Person aus, um ihre Familie anzuzeigen.", fill="#596579", font=(UI_FONT, 12))
            return

        valid = {item.xref: item for item in self.document.persons}
        parents = [ref for ref in self.document.parents_of(person.xref) if ref in valid]
        grandparents = [
            ref for ref in self.document.grandparents_of(person.xref)
            if ref in valid and ref not in parents and ref != person.xref
        ]
        partners = [ref for ref in self.document.partners_of(person.xref) if ref in valid]
        children = [ref for ref in self.document.children_of(person.xref) if ref in valid]
        max_row_count = max(len(grandparents), len(parents), len(children), 1)
        width = max(
            760,
            (max_row_count + 1) * 190,
            760 + max(0, len(partners) - 1) * 380,
        )
        center = width // 2
        positions = {}
        if grandparents:
            grandparent_gap = min(190, max(120, (width - 100) // len(grandparents)))
            grandparent_start = center - (len(grandparents) - 1) * grandparent_gap // 2
            for index, ref in enumerate(grandparents):
                positions[ref] = [grandparent_start + index * grandparent_gap, 0]
        if parents:
            parent_gap = min(210, width // max(len(parents), 1))
            parent_start = center - (len(parents) - 1) * parent_gap // 2
            for index, ref in enumerate(parents):
                positions[ref] = [parent_start + index * parent_gap, 0]
        positions[person.xref] = [center, 0]
        partner_start = center + 200
        for index, ref in enumerate(partners):
            positions[ref] = [partner_start + index * 190, 0]
        if children:
            child_gap = min(190, max(120, (width - 100) // len(children)))
            child_start = center - (len(children) - 1) * child_gap // 2
            for index, ref in enumerate(children):
                positions[ref] = [child_start + index * child_gap, 0]

        rows = [
            [ref for ref in grandparents if ref in positions],
            [ref for ref in parents if ref in positions],
            [person.xref] + [ref for ref in partners if ref in positions],
            [ref for ref in children if ref in positions],
        ]
        rows = [row for row in rows if row]
        previous_y = None
        previous_height = 0
        for row in rows:
            row_height = max(self._person_card_layout(valid[ref])[0] for ref in row)
            row_y = (
                24 + row_height / 2
                if previous_y is None
                else previous_y + previous_height / 2 + 40 + row_height / 2
            )
            for ref in row:
                positions[ref][1] = row_y
            previous_y = row_y
            previous_height = row_height
        canvas_height = int(previous_y + previous_height / 2 + 24) if previous_y is not None else 300
        self.canvas.configure(scrollregion=(0, 0, width, max(480, canvas_height)))

        for parent_ref in parents:
            for grandparent_ref in self.document.parents_of(parent_ref):
                if grandparent_ref in positions:
                    self._line(
                        positions[grandparent_ref],
                        positions[parent_ref],
                        valid[grandparent_ref],
                        valid[parent_ref],
                    )
        for ref in parents:
            self._line(positions[ref], positions[person.xref], valid[ref], person)
        for ref in partners:
            self._line(positions[person.xref], positions[ref], person, valid[ref])
        for ref in children:
            child_parents = [
                parent_ref
                for parent_ref in self.document.parents_of(ref)
                if parent_ref in positions
            ]
            for parent_ref in child_parents:
                self._line(
                    positions[parent_ref],
                    positions[ref],
                    valid[parent_ref],
                    valid[ref],
                )
        for ref, (x, y) in positions.items():
            self._person_card(valid[ref], x, y, ref == person.xref)
        self._center_tree(center, width)

    def _center_tree(self, x, width):
        """Schiebt die Ansicht so, dass die gewählte Person in der Mitte steht; Kinder erreicht man durch Scrollen."""
        visible = self.canvas.winfo_width()
        if visible <= 1:
            self.root.after_idle(lambda: self.canvas.winfo_width() > 1 and self._center_tree(x, width))
            return
        self.canvas.xview_moveto(max(0.0, (x - visible / 2) / width))
        self.canvas.yview_moveto(0)

    def _draw_ancestor_tree(self):
        self.ancestor_canvas.delete("all")
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if person is None:
            self.ancestor_canvas.configure(scrollregion=(0, 0, 700, 300))
            self.ancestor_canvas.create_text(
                350, 145,
                text="Wähle links eine Person aus, um ihre Vorfahren anzuzeigen.",
                fill="#596579",
                font=(UI_FONT, 12),
            )
            return

        levels, edges = self.document.ancestor_tree(person.xref, generations=6)
        max_nodes = max((len(level) for level in levels), default=1)
        height = max(520, (max_nodes + 1) * 130)
        width = max(700, len(levels) * 230 + 100)
        self.ancestor_canvas.configure(scrollregion=(0, 0, width, height))
        positions = {}
        level_positions = []
        for generation, level in enumerate(levels):
            x = 100 + generation * 220
            gap = height / (len(level) + 1)
            current_positions = []
            for index, xref in enumerate(level):
                position = (x, int(gap * (index + 1)))
                current_positions.append(position)
                positions[(generation, index)] = position
            level_positions.append(current_positions)

        for generation, generation_edges in enumerate(edges):
            for child_index, parent_index in generation_edges:
                child_position = level_positions[generation][child_index]
                parent_position = level_positions[generation + 1][parent_index]
                self.ancestor_canvas.create_line(
                    child_position[0] + 76,
                    child_position[1],
                    parent_position[0] - 76,
                    parent_position[1],
                    fill="#94a3b8",
                    width=2,
                )

        for generation, level in enumerate(levels):
            for index, xref in enumerate(level):
                self._ancestor_person_card(
                    self.document.person(xref),
                    *level_positions[generation][index],
                    xref == person.xref,
                )

    def _ancestor_person_card(self, person, x, y, selected):
        card_height, text_blocks = self._person_card_layout(person)
        x0, y0, x1, y1 = x - 76, y - card_height / 2, x + 76, y + card_height / 2
        color = "#dbeafe" if selected else "#ffffff"
        outline = "#2563eb" if selected else "#9aa7b8"
        tag = f"ancestor_{person.xref}_{x}_{y}"
        self.ancestor_canvas.create_rectangle(
            x0, y0, x1, y1, fill=color, outline=outline, width=2, tags=(tag,)
        )
        self._draw_card_text(self.ancestor_canvas, tag, person, x, y, text_blocks)
        self.ancestor_canvas.tag_bind(
            tag, "<Button-1>", lambda _event, ref=person.xref: self._select(ref)
        )

    def _person_card_layout(self, person):
        dates = " · ".join(
            value for value in (person.event_value("BIRT", "DATE"), person.event_value("DEAT", "DATE")) if value
        )
        place = person.event_value("BIRT", "PLAC")
        info_line_height = self.card_info_font.metrics("linespace")
        display_name = person.given_first_name
        name_lines = self._wrapped_line_count(display_name, self.card_name_font)
        blocks = [(display_name, self.card_name_font, name_lines, 0, "#1f2937")]
        if dates:
            blocks.append((dates, self.card_info_font, self._wrapped_line_count(dates, self.card_info_font),
                           info_line_height, "#596579"))
        if place:
            place_gap = info_line_height if dates else (info_line_height if name_lines > 1 else 0)
            blocks.append((place, self.card_info_font, self._wrapped_line_count(place, self.card_info_font),
                           place_gap, "#596579"))

        content_height = sum(
            line_count * font.metrics("linespace") + gap
            for _text, font, line_count, gap, _color in blocks
        )
        return max(120, content_height + 16), blocks

    def _wrapped_line_count(self, text, font, width=138):
        lines = 0
        current = ""
        for word in text.split():
            candidate = f"{current} {word}".strip()
            if current and font.measure(candidate) > width:
                lines += 1
                current = word
            else:
                current = candidate
        return lines + bool(current)

    def _draw_card_text(self, canvas, tag, person, x, y, blocks):
        total_height = sum(
            line_count * font.metrics("linespace") + gap
            for _text, font, line_count, gap, _color in blocks
        )
        cursor = y - total_height / 2
        for text, font, line_count, gap, color in blocks:
            cursor += gap
            block_height = line_count * font.metrics("linespace")
            canvas.create_text(
                x,
                cursor + block_height / 2,
                text=text,
                width=138,
                font=font,
                fill=color,
                justify="center",
                tags=(tag,),
            )
            cursor += block_height

    def _line(self, start, end, start_person=None, end_person=None):
        if start[1] == end[1]:
            coordinates = (start[0] + 76, start[1], end[0] - 76, end[1])
        else:
            start_height = self._person_card_layout(start_person)[0] if start_person else 120
            end_height = self._person_card_layout(end_person)[0] if end_person else 120
            coordinates = (
                start[0],
                start[1] + start_height / 2,
                end[0],
                end[1] - end_height / 2,
            )
        self.canvas.create_line(*coordinates, fill="#94a3b8", width=2)

    def _person_card(self, person, x, y, selected):
        card_height, text_blocks = self._person_card_layout(person)
        x0, y0, x1, y1 = x - 76, y - card_height / 2, x + 76, y + card_height / 2
        color = "#dbeafe" if selected else "#ffffff"
        outline = "#2563eb" if selected else "#9aa7b8"
        tag = f"person_{person.xref}"
        self.canvas.create_rectangle(x0, y0, x1, y1, fill=color, outline=outline, width=2, tags=(tag,))
        self._draw_card_text(self.canvas, tag, person, x, y, text_blocks)
        self.canvas.tag_bind(tag, "<Button-1>", lambda _event, ref=person.xref: self._select(ref))

    def _add_person(self):
        dialog = PersonDialog(self.root, "Person hinzufügen", self.document)
        if dialog.result is None:
            return

        def add():
            person = self._create_person(dialog.result)
            self._apply_relationships(person, dialog)
            return person.xref

        self._change("Person hinzufügen", add)

    def _edit_person(self, _event=None):
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if not person:
            return
        dialog = PersonDialog(self.root, "Person bearbeiten", self.document, person)
        if dialog.result is None:
            return
        values = dialog.result

        def edit():
            self.document.update_person(
                person, values["Vorname"], values["Nachname"], values["Geschlecht (M/F)"],
                values["Geburtsdatum"], values["Geburtsort"], values["Sterbedatum"], values["Sterbeort"],
                values["Ehename"],
            )
            self._apply_relationships(person, dialog)
            return person.xref

        self._change("Person bearbeiten", edit)

    def _edit_biography(self):
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if not person:
            return
        changes = BiographyDialog(self.root, person.given_first_name, self.document.editable_notes(person)).result
        if not changes:
            return

        def edit():
            for note, text in changes:
                self.document.update_note(person, note, text)
            return person.xref

        self._change("Biografie bearbeiten", edit)

    def _create_person(self, values):
        return self.document.create_person(
            values["Vorname"],
            values["Nachname"],
            values["Geschlecht (M/F)"],
            values["Geburtsdatum"],
            values["Geburtsort"],
            values["Sterbedatum"],
            values["Sterbeort"],
            values["Ehename"],
        )

    def _apply_relationships(self, person, dialog):
        new_xrefs = {}
        used_tokens = set(dialog.relationships["partners"])
        used_tokens.update(dialog.relationships["marriage_dates"])
        used_tokens.update(dialog.relationships["marriage_places"])
        for child, other_parent in dialog.relationships["children"]:
            used_tokens.add(child)
            if other_parent:
                used_tokens.add(other_parent)
        used_tokens.update(token for token in dialog.relationships.get("parents") or () if token)
        for index, values in enumerate(dialog.new_people):
            token = f"new:{index}"
            if token in used_tokens:
                new_xrefs[token] = self._create_person(values).xref

        def resolve(token):
            return new_xrefs.get(token, token)

        for partner in dialog.relationships["removed_partners"]:
            self.document.remove_partner(person.xref, partner)
        for child, family in dialog.relationships["removed_children"]:
            self.document.remove_child_link(person.xref, child, family)
        if dialog.relationships.get("parents"):
            father, mother = (resolve(token) if token else None for token in dialog.relationships["parents"])
            self.document.set_parents(person.xref, father, mother)
        for partner in dialog.relationships["partners"]:
            self.document.add_partner(person.xref, resolve(partner))
        for child, other_parent in dialog.relationships["children"]:
            self.document.add_child(
                person.xref,
                resolve(child),
                resolve(other_parent) if other_parent else None,
            )
        marriage_tokens = set(dialog.relationships["marriage_dates"])
        marriage_tokens.update(dialog.relationships["marriage_places"])
        for partner in marriage_tokens:
            if partner not in dialog.relationships["removed_partners"]:
                partner_xref = resolve(partner)
                date = dialog.relationships["marriage_dates"].get(
                    partner,
                    self.document.marriage_date(person.xref, partner_xref),
                )
                place = dialog.relationships["marriage_places"].get(
                    partner,
                    self.document.marriage_place(person.xref, partner_xref),
                )
                self.document.set_marriage_details(person.xref, partner_xref, date, place)

    def _delete_person(self):
        person = self.document.person(self.selected_xref) if self.selected_xref else None
        if not person:
            return
        if not messagebox.askyesno(
            "Person löschen",
            f"Soll {person.name} wirklich gelöscht werden? Familienverknüpfungen zu dieser Person werden entfernt.",
            parent=self.root,
        ):
            return
        self._change("Person löschen", lambda: self.document.delete_person(person.xref))

    def _snapshot(self):
        return Snapshot.take(self.document, self.selected_xref, self.revision)

    def _change(self, label, action):
        """Führt eine Änderung aus und merkt sich den Stand davor zum Rückgängigmachen."""
        before = self._snapshot()
        try:
            selected_xref = action()
        except ValueError as error:
            self._restore(before)
            messagebox.showerror("Änderung nicht möglich", str(error), parent=self.root)
            return
        self.history.record(label, before)
        self.last_revision += 1
        self.revision = self.last_revision
        self._changed(selected_xref)

    def _undo(self):
        if self.history.undo_steps:
            self._restore(self.history.undo(self._snapshot()))

    def _redo(self):
        if self.history.redo_steps:
            self._restore(self.history.redo(self._snapshot()))

    def _restore(self, snapshot):
        self.document = snapshot.restore()
        self.revision = snapshot.revision
        self._changed(snapshot.selected_xref)

    def _start_history(self):
        self.history.clear()
        self.last_revision += 1
        self.revision = self.saved_revision = self.last_revision

    def _update_history_controls(self):
        for index, title, steps, button in (
            (0, "Rückgängig", self.history.undo_steps, self.undo_button),
            (1, "Wiederherstellen", self.history.redo_steps, self.redo_button),
        ):
            state = "normal" if steps else "disabled"
            button.config(state=state)
            self.edit_menu.entryconfig(index, label=f"{title}: {steps[-1][0]}" if steps else title, state=state)

    def _export(self):
        ExportDialog(self)

    def print_file(self):
        """Druckseiten liegen in einem temporären Ordner, der beim Beenden gelöscht wird."""
        if self.print_folder is None:
            self.print_folder = tempfile.TemporaryDirectory(prefix="familienbaum-", ignore_cleanup_errors=True)
        self.print_count += 1
        return Path(self.print_folder.name) / f"druck-{self.print_count}.html"

    def _choose_design(self):
        theme.save_mode(self.design.get())
        self._apply_design()
        self._changed(self.selected_xref)

    def _apply_design(self):
        theme.apply(self.root, theme.wants_dark(self.design.get()))
        # Eigene Stile gelten je Thema und müssen nach dem Wechsel neu gesetzt werden.
        ttk.Style(self.root).configure(
            "Birthday.Treeview", rowheight=tkfont.nametofont("TkDefaultFont").metrics("linespace") + 8
        )

    def _design_dialog(self, event):
        if isinstance(event.widget, tk.Toplevel) and theme.is_dark() and not getattr(event.widget, "_themed", False):
            event.widget._themed = True
            theme.recolor_window(event.widget)

    def _about(self):
        messagebox.showinfo(
            f"Über {APP_NAME}",
            f"{APP_NAME} {APP_VERSION}\nStammbäume im GEDCOM-Format ansehen und bearbeiten\n\n"
            "© 2026 Alexander Wittkowski\n\n"
            "Freie Software unter der MIT-Lizenz: Nutzung, Weitergabe und Änderung sind erlaubt, "
            "ohne Gewähr. Der vollständige Text steht in der Datei LICENSE.",
            parent=self.root,
        )

    def _open_backups(self):
        folder = backup_folder(self.file_path) if self.file_path else None
        if not folder or not os.path.isdir(folder):
            messagebox.showinfo("Keine Sicherungen", "Für diese Datei gibt es noch keine Sicherungen.", parent=self.root)
            return
        try:
            open_path(folder)
        except OSError as error:
            messagebox.showerror("Öffnen nicht möglich", str(error), parent=self.root)

    def _changed(self, selected_xref):
        self.dirty = self.revision != self.saved_revision
        self.selected_xref = selected_xref
        self._refresh_people()
        if selected_xref in self.visible_xrefs:
            index = self.visible_xrefs.index(selected_xref)
            self.people_list.selection_set(index)
            self.people_list.see(index)
        self._update_details()
        self._update_relation()
        self._refresh_birthdays()
        self._update_check()
        self._update_title()

    def _new(self):
        if not self._confirm_discard():
            return
        self.document = new_document()
        self.file_path = None
        self.dirty = False
        self.selected_xref = None
        self.search.set("")
        self._refresh_people()
        self._clear_relation()
        self._refresh_birthdays()
        self._update_check()
        self._start_history()
        self._update_title()

    def _open(self):
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            title="GEDCOM-Datei öffnen",
            filetypes=[("GEDCOM-Dateien", "*.ged *.gedcom *.GED *.GEDCOM"), ("Alle Dateien", "*")],
        )
        if not path:
            return
        try:
            document = GedcomDocument.load(path)
        except (OSError, UnicodeError, ValueError) as error:
            messagebox.showerror("Datei konnte nicht geöffnet werden", str(error), parent=self.root)
            return
        self.document = document
        self.file_path = path
        self.dirty = False
        self.selected_xref = None
        self.search.set("")
        self._refresh_people()
        self._clear_relation()
        self._refresh_birthdays()
        self._update_check()
        self._start_history()
        self._update_title()
        self._report_loading(document)

    def _report_loading(self, document):
        """Sagt nach dem Öffnen, was umgestellt oder repariert wurde."""
        parts = []
        if document.converted_from:
            parts.append(
                f"Bisheriger Zeichensatz: {document.converted_from}. "
                "Beim Speichern wird die Datei auf das heute übliche UTF-8 umgestellt."
            )
        if document.damaged_characters:
            parts.append("Einzelne Zeichen waren beschädigt und konnten nicht sicher gelesen werden.")
        problems = document.problems
        if problems:
            count = "1 fehlerhafte Zeile" if len(problems) == 1 else f"{len(problems)} fehlerhafte Zeilen"
            shown = [
                f"Zeile {problem.line}: {problem.text[:50]}{'…' if len(problem.text) > 50 else ''}\n    {problem.action}"
                for problem in problems[:6]
            ]
            if len(problems) > len(shown):
                shown.append(f"… und {len(problems) - len(shown)} weitere")
            parts.append(f"{count} gefunden und so weit wie möglich übernommen:\n\n" + "\n".join(shown))
        if parts:
            parts.append("Die Datei selbst ist noch unverändert. Vor dem Speichern wird sie wie immer gesichert.")
            show = messagebox.showwarning if problems or document.damaged_characters else messagebox.showinfo
            show("Datei geöffnet", "\n\n".join(parts), parent=self.root)

    def _save(self):
        if not self.file_path:
            return self._save_as()
        try:
            create_backup(self.file_path)
        except OSError as error:
            if not messagebox.askyesno(
                "Sicherung fehlgeschlagen",
                f"Die bisherige Datei konnte nicht gesichert werden:\n{error}\n\nTrotzdem speichern?",
                parent=self.root,
            ):
                return False
        try:
            converted = self.document.save(self.file_path)
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Speichern fehlgeschlagen", str(error), parent=self.root)
            return False
        self.dirty = False
        self.saved_revision = self.revision
        self._update_title()
        if converted:
            messagebox.showinfo(
                "Als UTF-8 gespeichert",
                "Die Datei enthält Zeichen, die das bisherige Format Windows-1252 nicht kennt. "
                "Sie wurde deshalb im Format UTF-8 gespeichert.",
                parent=self.root,
            )
        return True

    def _save_as(self):
        path = filedialog.asksaveasfilename(
            title="GEDCOM-Datei speichern",
            defaultextension=".ged",
            filetypes=[("GEDCOM-Dateien", "*.ged"), ("Alle Dateien", "*")],
        )
        if not path:
            return False
        previous_path = self.file_path
        self.file_path = path
        if not self._save():
            self.file_path = previous_path
            self._update_title()
            return False
        return True

    def _confirm_discard(self):
        if not self.dirty:
            return True
        choice = messagebox.askyesnocancel("Ungespeicherte Änderungen", "Änderungen vor dem Fortfahren speichern?", parent=self.root)
        if choice is None:
            return False
        if choice:
            return self._save()
        return True

    def _close(self):
        if self._confirm_discard():
            self.root.destroy()

    def _update_title(self):
        name = self.file_path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] if self.file_path else "Neue GEDCOM-Datei"
        self.root.title(f"{'*' if self.dirty else ''}{name} – {APP_NAME}")
        self.status.config(text=f"{len(self.document.persons)} Personen · {self.file_path or 'Nicht gespeichert'}")
        self._update_history_controls()


if __name__ == "__main__":
    root = tk.Tk()
    FamilyTreeApp(root)
    root.mainloop()
