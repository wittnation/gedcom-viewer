# Gedcom Viewer

Eine kleine Windows-Desktop-App zum Anzeigen und Bearbeiten von GEDCOM-Dateien.

![Familienansicht mit Biografie](bilder/familie.png)

## Download und Start

Für Windows gibt es das fertige Programm unter [Releases](https://github.com/wittnation/gedcom-viewer/releases/latest): ZIP herunterladen, entpacken und `Gedcom Viewer.exe` doppelklicken. Eine Installation ist nicht nötig.

Beim ersten Start meldet Windows möglicherweise „Der Computer wurde durch Windows geschützt“, weil das Programm nicht signiert ist. Mit „Weitere Informationen“ und „Trotzdem ausführen“ startet es.

Wer lieber den Quellcode verwendet, braucht Python 3.10 oder neuer und startet `start.bat` oder `app.pyw`. Die App verwendet nur Python-Standardbibliotheken.

### Linux

Unter Linux läuft der Quellcode: Python 3.10 oder neuer mit Tkinter installieren, z. B. unter Debian oder Ubuntu mit `sudo apt install python3 python3-tk`, dann den Quellcode herunterladen und `./start.sh` (oder `python3 app.pyw`) starten. „Als PDF speichern…“ braucht Chromium, Google Chrome oder Microsoft Edge; „Als Word speichern…“ gibt es nur unter Windows mit Microsoft Word.

Zum Ausprobieren liegt `beispiel.ged` bei. Die Familie darin ist frei erfunden und enthält für den Reiter „Prüfung“ zwei absichtliche Fehler.

Alle Daten bleiben auf dem eigenen Rechner. Die App überträgt nichts ins Internet; nur angeklickte Links öffnen sich im Browser.

## Bildschirmfotos

| Nachfahren | Beziehung |
| --- | --- |
| ![Nachfahrenbaum](bilder/nachfahren.png) | ![Beziehung zwischen zwei Personen](bilder/beziehung.png) |
| **Vorfahren** | **Statistik** |
| ![Vorfahrenbaum](bilder/vorfahren.png) | ![Statistik](bilder/statistik.png) |
| **Geburtstage** | **Prüfung** |
| ![Geburtstagsliste](bilder/geburtstage.png) | ![Datenprüfung](bilder/pruefung.png) |

## Funktionen

- GEDCOM-Dateien (`.ged`, `.gedcom`) öffnen, als GEDCOM speichern und neue Dateien erstellen
- Personenliste durchsuchen und Familienbeziehungen in einer anklickbaren Übersicht ansehen
- Familienansicht in einem eigenen Reiter sowie horizontalen Vorfahrenbaum für bis zu sechs Generationen; die gewählte Person steht in der Mitte, das Mausrad blättert hoch und runter, mit Umschalttaste nach links und rechts
- Reiter „Nachfahren“: Kinder, Enkel und weitere Generationen (bis zu zwölf) mit Partnern als Baum; höchstens 400 Personen auf einmal
- Reiter „Beziehung“: zwei Personen auswählen und sehen, wie sie verwandt oder über Partner verbunden sind, mit Bezeichnung und anklickbarem Weg
- Reiter „Geburtstage“: Geburtstage nach Monat und Tag sortiert, mit Alter oder Sterbejahr; Personen ohne Sterbeeintrag gelten ab 110 Jahren als verstorben
- Reiter „Prüfung“: Widersprüche (z. B. Tod vor der Geburt, Taufe vor der Geburt, Beerdigung vor dem Tod, Eltern zu jung oder zu alt, Geburt nach dem Tod der Mutter, Geschwister weniger als ein halbes Jahr auseinander geboren), mögliche Doppelte und fehlende Angaben (auch ein Paar ohne Hochzeitseintrag, wenn die Datei Hochzeiten sonst einträgt) finden; Doppelklick öffnet die Person zum Bearbeiten
- Reiter „Statistik“: häufigste Namen und Geburtsorte, Lebensalter, Kinder je Familie, Heiratsalter und Geburten nach Jahrhundert
- Reiter „Orte“: alle Orte mit Anzahl und Zeitraum, je Ort alle Geburten, Heiraten, Todesfälle und weiteren Ereignisse; ähnliche Schreibweisen („Frankfurt a.M.“, „Frankfurt am Main“) werden erkannt und lassen sich vereinheitlichen, Orte überall auf einmal umbenennen (rückgängig machbar)
- Reiter „Fächer“: Ahnenfächer als Halbkreis mit 2 bis 9 Generationen, Vaterseite links, Mutterseite rechts; zoomen mit Mausrad oder + und −, mit gedrückter Maustaste verschieben; Klick zeigt die Vorfahren dieser Person, „Drucken…“ gibt ihn als Seite für Drucker oder PDF aus
- Familienbuch (im Druckdialog): Vorfahren oder Nachfahren der ausgewählten Person oder alle Personen als ein Dokument mit Titelseite, Inhaltsverzeichnis, Ahnen- bzw. Nachfahrenliste, Fächer bzw. Nachfahrenbaum, Personenblättern, Namens- und Ortsverzeichnis und Statistik; wahlweise als Fließtext im Stil genealogischer Sammelwerke (fortlaufende Nummern, Geschwistergruppen „Kinder von … 12:“, * ~ ∞ † □ mit deutschem Datum und Ort, „Kinder: 5–8“, Rufname gesperrt, wenn mit * oder _RUFNAME gekennzeichnet, Kolumnentitel und Seitenzahl) oder mit Tabellen; Kapitel einzeln wählbar, jüngste oder älteste Generation zuerst, auf Wunsch jede Person auf einer eigenen Seite; alles verweist über feste Personennummern (bei Vorfahren nach Kekule); als Ehe (∞, „verh.“) gilt ein Paar mit Hochzeitseintrag (MARR, auch ohne Datum); fehlt er bei einem Paar in einer Datei, die Hochzeiten sonst fast immer einträgt (ab 75 % der Paare, z. B. WikiTree), steht der andere Elternteil als „Partner:“ bzw. „Partnerin:“ – trägt die Datei Hochzeiten kaum ein, zählt jedes Paar als Ehe
- „Als PDF speichern…“ im Druckdialog: erzeugt die PDF über Microsoft Edge (oder Chrome) direkt, ohne Dateiname und Pfad in Kopf- und Fußzeile
- „Als Word speichern…“ im Druckdialog: speichert die Seite als Word-Dokument (.docx) zum Weiterbearbeiten, z. B. das Familienbuch; Bäume und Fächer kommen als Grafik mit, jedes Kapitel beginnt auf einer neuen Seite; dafür muss Microsoft Word installiert sein
- Eltern im Dialog „Bearbeiten“ bzw. „Person hinzufügen“: Vater und Mutter aus der Liste wählen oder neu anlegen; die Eltern müssen nicht verheiratet sein (es wird kein Hochzeitseintrag angelegt); „Beziehung löschen“ bei einem Paar mit gemeinsamen Kindern lässt beide als Eltern der Kinder stehen und entfernt nur die Partnerschaft samt Hochzeitsangaben (in der Datei als `1 _NOPARTNER Y` an der Familie vermerkt)
- Menü „Design“: Hell, Dunkel oder wie in Windows eingestellt; die Wahl wird gemerkt
- Die letzten 30 Änderungen rückgängig machen (Strg+Z) und wiederherstellen (Strg+Y), auch nach dem Speichern
- Vor jedem Speichern wird die bisherige Datei in den Unterordner `Sicherungen` kopiert; die 10 neuesten Kopien je Datei bleiben erhalten
- Drucken und Exportieren (Strg+P): Personenblatt, Vorfahrenbaum, Nachfahrenbaum (große Bäume als nummerierte Liste), Beziehung, Geburtstage, Personenliste, Prüfliste und Statistik als Druckseite im Browser (auch als PDF), Listen zusätzlich als CSV für Excel; lebende Personen lassen sich ausblenden
- Biografien aus GEDCOM-Notizen bei Auswahl einer Person lesen; HTML-`<br>`-Tags und WikiTree-Aufzählungszeichen (`* `) werden als Zeilenanfang dargestellt
- Biografien bearbeiten, neu schreiben oder entfernen; gemeinsam genutzte Notizen werden dabei gekennzeichnet
- HTTP- und HTTPS-Links in Biografien anklicken und im Standardbrowser öffnen
- Personen hinzufügen, bearbeiten und löschen
- Partner und Kinder beim Bearbeiten auswählen, neu anlegen oder ihre Beziehung entfernen
- Ehename (`_MARN`), Hochzeitsdatum und -ort je Partner sowie Name, Geschlecht, Geburts- und Sterbedaten und Orte bearbeiten
- Vor Änderungen wird beim Öffnen, Erstellen oder Beenden das Speichern angeboten

Die Familienübersicht zeigt für eine ausgewählte Person Großeltern, Eltern, Partner und Kinder. Die Trennlinie zwischen Übersicht und Biografie lässt sich verschieben. Beim Löschen einer Person werden ihre Verknüpfungen aus den Familiendatensätzen entfernt. Unbekannte GEDCOM-Tags bleiben beim Einlesen und Speichern erhalten.

GEDCOM-Dateien können je nach Quelle unterschiedliche Zeichensatz-Kodierungen verwenden. Die App liest UTF-8, Windows-1252, UTF-16 und ANSEL. Dateien in UTF-16 oder ANSEL werden beim Speichern auf UTF-8 umgestellt; darauf weist die App beim Öffnen hin. Wenn eine UTF-8-Datei einzelne ungültige Bytes enthält, bleiben gültige UTF-8-Zeichen korrekt lesbar; die ungültigen Bytes werden beim Speichern verlustfrei erhalten. Enthält eine Windows-1252-Datei beim Speichern Zeichen, die dieses Format nicht kennt, wird sie auf UTF-8 umgestellt.

Enthält eine Datei fehlerhafte Zeilen, wird sie trotzdem geöffnet: Falsche Ebenen und fehlende Leerzeichen werden korrigiert, nicht zuordenbare Zeilen bleiben als Text beim vorherigen Eintrag erhalten. Die App zeigt danach, welche Zeilen betroffen waren.

Beim Speichern wird zuerst eine temporäre Datei geschrieben, die danach die bisherige ersetzt. Schlägt das Speichern fehl, bleibt die bisherige Datei unverändert.

## Tests

`python -m unittest` im Projektordner ausführen.

## Lizenz

Copyright (c) 2026 Alexander Wittkowski. Veröffentlicht unter der MIT-Lizenz, siehe [LICENSE](LICENSE).
