"""Zeichensatz einer GEDCOM-Datei erkennen: UTF-8, UTF-16, ANSEL oder Windows-1252."""
import re
import unicodedata
from dataclasses import dataclass

DECLARED = re.compile(rb"(?:^|[\r\n])[ \t]*1[ \t]+CHAR[ \t]+([^\r\n]*?)[ \t]*(?=[\r\n]|$)")

# ANSEL (Z39.47) mit den Ergänzungen aus dem GEDCOM-Standard
ANSEL_CHARACTERS = {
    0xA1: "Ł", 0xA2: "Ø", 0xA3: "Đ", 0xA4: "Þ", 0xA5: "Æ", 0xA6: "Œ", 0xA7: "ʹ", 0xA8: "·", 0xA9: "♭", 0xAA: "®",
    0xAB: "±", 0xAC: "Ơ", 0xAD: "Ư", 0xAE: "ʼ", 0xB0: "ʻ", 0xB1: "ł", 0xB2: "ø", 0xB3: "đ", 0xB4: "þ", 0xB5: "æ",
    0xB6: "œ", 0xB7: "ʺ", 0xB8: "ı", 0xB9: "£", 0xBA: "ð", 0xBC: "ơ", 0xBD: "ư", 0xBE: "□", 0xBF: "■", 0xC0: "°",
    0xC1: "ℓ", 0xC2: "℗", 0xC3: "©", 0xC4: "♯", 0xC5: "¿", 0xC6: "¡", 0xC7: "ß", 0xC8: "€", 0xCF: "ß",
}
# In ANSEL stehen diese Zeichen vor ihrem Buchstaben, in Unicode dahinter.
ANSEL_MARKS = {
    0xE0: "\u0309", 0xE1: "\u0300", 0xE2: "\u0301", 0xE3: "\u0302", 0xE4: "\u0303", 0xE5: "\u0304", 0xE6: "\u0306",
    0xE7: "\u0307", 0xE8: "\u0308", 0xE9: "\u030c", 0xEA: "\u030a", 0xEB: "\ufe20", 0xEC: "\ufe21", 0xED: "\u0315",
    0xEE: "\u030b", 0xEF: "\u0310", 0xF0: "\u0327", 0xF1: "\u0328", 0xF2: "\u0323", 0xF3: "\u0324", 0xF4: "\u0325",
    0xF5: "\u0333", 0xF6: "\u0332", 0xF7: "\u0326", 0xF8: "\u031c", 0xF9: "\u032e", 0xFA: "\ufe22", 0xFB: "\ufe23",
    0xFC: "\u0338", 0xFE: "\u0313",
}


@dataclass
class Decoded:
    text: str
    # Zeichensatz, in dem die Datei später gespeichert wird
    encoding: str
    errors: str = "strict"
    # Name des bisherigen Zeichensatzes, wenn die Datei auf UTF-8 umgestellt wird
    converted_from: str = ""
    damaged: bool = False


def decode_gedcom(data: bytes) -> Decoded:
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            return Decoded(data.decode("utf-8-sig"), "utf-8-sig")
        except UnicodeDecodeError:
            return Decoded(data.decode("utf-8-sig", "surrogateescape"), "utf-8-sig", "surrogateescape")
    utf16 = _utf16_variant(data)
    if utf16:
        try:
            return Decoded(data.decode(utf16).lstrip("\ufeff"), "utf-8", converted_from="UTF-16")
        except UnicodeDecodeError:
            text = data.decode(utf16, "replace").lstrip("\ufeff")
            return Decoded(text, "utf-8", converted_from="UTF-16", damaged=True)

    match = DECLARED.search(data[:20000])
    declared = match.group(1).upper() if match else b""
    ansel = declared == b"ANSEL"
    try:
        text = data.decode("utf-8")
        if ansel:
            return Decoded(text, "utf-8", converted_from="ANSEL")
        # Reines ASCII ohne Umlaute: spätere Umlaute müssen zur Angabe in der Datei passen.
        return Decoded(text, "cp1252" if text.isascii() and declared in (b"ANSI", b"WINDOWS-1252") else "utf-8")
    except UnicodeDecodeError:
        pass
    if ansel:
        text, plausible, implausible = decode_ansel(data)
        if plausible >= implausible:
            return Decoded(text, "utf-8", converted_from="ANSEL")
        # Manche Programme schreiben Windows-Text und geben trotzdem ANSEL an.
        try:
            return Decoded(data.decode("cp1252"), "utf-8", converted_from="Windows-1252, falsch als ANSEL bezeichnet")
        except UnicodeDecodeError:
            return Decoded(text, "utf-8", converted_from="ANSEL", damaged=True)
    try:
        return Decoded(data.decode("cp1252"), "cp1252")
    except UnicodeDecodeError:
        return Decoded(data.decode("utf-8", "surrogateescape"), "utf-8", "surrogateescape")


def _utf16_variant(data):
    if data.startswith(b"\xff\xfe") or data[1:2] == b"\0" != data[:1]:
        return "utf-16-le"
    if data.startswith(b"\xfe\xff") or data[:1] == b"\0" and data[1:2] not in (b"", b"\0"):
        return "utf-16-be"
    return ""


def decode_ansel(data: bytes) -> tuple[str, int, int]:
    """Liefert den Text sowie die Zahl der in ANSEL sinnvollen und unsinnigen Sonderzeichen."""
    parts, marks = [], []
    plausible = implausible = 0
    for piece in re.findall(rb"[\x00-\x7f]+|[\x80-\xff]", data):
        code = piece[0]
        if code in ANSEL_MARKS:
            marks.append(ANSEL_MARKS[code])
            continue
        if code < 0x80:
            text = piece.decode("ascii")
        elif code in ANSEL_CHARACTERS:
            text = ANSEL_CHARACTERS[code]
            plausible += 1
        else:
            text = piece.decode("cp1252", "replace")
            implausible += 1
        if marks:
            if text[0].isspace():
                combined = "".join(marks) + text[0]
            else:
                combined = unicodedata.normalize("NFC", text[0] + "".join(marks))
            if len(combined) == 1:
                plausible += len(marks)
            else:
                implausible += len(marks)
            text = combined + text[1:]
            marks = []
        parts.append(text)
    return "".join(parts + marks), plausible, implausible + len(marks)
