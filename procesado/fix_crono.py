#!/usr/bin/env python3
"""Parser corregido de la Biblia Cronologica de Estudio (NBLA).

Correcciones frente a Biblias/Biblias-Estudio/Biblia Cronologica de Estudio/convert_epub.py:
1. Stream UNICO en orden del spine del EPUB (content.opf): el estado libro/capitulo y el
   buffer de versiculo persisten entre archivos (los pasajes reanudados no traen heading nuevo).
2. Headings de reanudacion class_s7c ("2 Samuel 12:15--14:33") y rangos class_s4pb cambian
   el estado ANTES de emitir el heading y de los versiculos siguientes. Antes se trataban
   como seccion y los versos heredaban el libro/capitulo anterior (966 claves duplicadas).
3. flush_verse siempre limpia el buffer (antes, sin libro, el texto se filtraba al siguiente
   libro: Rut 4:22 salio como 1SA001:22).
4. chapter_heading se emite una sola vez por (libro, capitulo).

Salida: procesado/fixed/NBLA-CRONO_fixed.csv (mismo esquema de 12 columnas).
Lee el arbol ya extraido; NO modifica ninguna fuente.
"""
import csv
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict

from bs4 import BeautifulSoup, NavigableString, Tag
import warnings
from bs4 import XMLParsedAsHTMLWarning
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

BASE_DIR = os.path.join("Biblias", "Biblias-Estudio", "Biblia Cronológica de Estudio", "epub_extracted", "OEBPS")
OPF_FILE = os.path.join("Biblias", "Biblias-Estudio", "Biblia Cronológica de Estudio", "epub_extracted", "content.opf")
INDEX_FILE = os.path.join(BASE_DIR, "part0097.xhtml")
OUTPUT_CSV = os.path.join("procesado", "fixed", "NBLA-CRONO_fixed.csv")

BOOK_MAP = {
    "Génesis": "GEN", "Éxodo": "EXO", "Levítico": "LEV", "Números": "NUM",
    "Deuteronomio": "DEU", "Josué": "JOS", "Jueces": "JDG", "Rut": "RUT",
    "1 Samuel": "1SA", "2 Samuel": "2SA", "1 Reyes": "1KI", "2 Reyes": "2KI",
    "1 Crónicas": "1CH", "2 Crónicas": "2CH", "Esdras": "EZR", "Nehemías": "NEH",
    "Ester": "EST", "Job": "JOB", "Salmos": "PSA", "Proverbios": "PRO",
    "Eclesiastés": "ECC", "Cantares": "SNG", "Isaías": "ISA", "Jeremías": "JER",
    "Lamentaciones": "LAM", "Ezequiel": "EZK", "Daniel": "DAN", "Oseas": "HOS",
    "Joel": "JOL", "Amós": "AMO", "Abdías": "OBA", "Jonás": "JON",
    "Miqueas": "MIC", "Nahúm": "NAM", "Habacuc": "HAB", "Sofonías": "ZEP",
    "Hageo": "HAG", "Zacarías": "ZEC", "Malaquías": "MAL",
    "Mateo": "MAT", "Marcos": "MRK", "Lucas": "LUK", "Juan": "JHN",
    "Hechos": "ACT", "Romanos": "ROM", "1 Corintios": "1CO", "2 Corintios": "2CO",
    "Gálatas": "GAL", "Efesios": "EPH", "Filipenses": "PHP", "Colosenses": "COL",
    "1 Tesalonicenses": "1TH", "2 Tesalonicenses": "2TH", "1 Timoteo": "1TI",
    "2 Timoteo": "2TI", "Tito": "TIT", "Filemón": "PHM", "Hebreos": "HEB",
    "Santiago": "JAS", "1 Pedro": "1PE", "2 Pedro": "2PE", "1 Juan": "1JN",
    "2 Juan": "2JN", "3 Juan": "3JN", "Judas": "JUD", "El Apocalipsis": "REV",
    "Apocalipsis": "REV",
}
BOOK_ALIAS = {"Salmo": "Salmos", "Cantar de los cantares": "Cantares"}
BOOK_NAMES_SORTED = sorted(list(BOOK_MAP) + list(BOOK_ALIAS), key=len, reverse=True)

VERSE_CLASSES = {
    "class_s2a", "class_ssu", "class_s4va", "class_s4vc",
    "class_s4vf", "class_s4vy", "class_s2a1", "class_s2a2",
    "class_s59k", "class_s1dmp", "class_s1t3w", "class_s1xcm",
    "class_s7wj", "class_sbet", "class_snab",
}
CHAPTER_CLASSES = {"class_s2h1", "class_s4pb"}
SECTION_CLASSES = {"class_s4pe", "class_ssx"}  # s7c se trata aparte (reanudacion)
RESUME_CLASSES = {"class_s7c"}
NOTE_LINK_CLASSES = {"class_s2prk", "class_s2prd"}
VERSE_NUM_CLASSES = {"class_s2prh", "class_s2prd", "class_s2prn", "class_s2rv", "class_s2rxc"}
ARTICLE_TITLE_CLASSES = {"class_s4r", "class_s4nx1", "class_s229y"}
ARTICLE_BODY_CLASSES = {"class_s4p", "class_s4p1", "class_s4p2", "class_s4kk", "class_s79s", "class_sber", "class_s210r"}
TRANSITION_CLASSES = {"class_s4nx", "class_s4nz", "class_s4nv", "class_s4nn", "class_stw1", "class_stw2", "class_s1tj", "class_s4nr"}


def parse_index():
    soup = BeautifulSoup(open(INDEX_FILE, encoding="utf-8"), "lxml")
    books = OrderedDict()
    anchor_map = {}
    current_book = None
    for p in soup.find_all("p"):
        cls = p.get("class", [])
        if "class_s210r" in cls:
            text = p.get_text(strip=True)
            current_book = text if text in BOOK_MAP else None
            if current_book:
                books[current_book] = []
        elif current_book and ("class_stu" in cls or "class_s12" in cls):
            for a in p.find_all("a", href=True):
                href = a["href"]
                if "#" not in href:
                    continue
                file_name, anchor = href.split("#", 1)
                try:
                    ch_num = int(a.get_text(strip=True))
                except ValueError:
                    continue
                books[current_book].append({"chapter": ch_num, "file": file_name, "anchor": anchor})
                anchor_map[anchor] = {"book": current_book, "chapter": ch_num}
    return books, anchor_map


def spine_files(biblical_files):
    """Archivos biblicos (+ sus splits de Calibre) en orden de spine."""
    ns = {"opf": "http://www.idpf.org/2007/opf"}
    tree = ET.parse(OPF_FILE)
    manifest = {}
    for item in tree.getroot().findall(".//opf:manifest/opf:item", ns):
        manifest[item.get("id")] = item.get("href")
    stems = {re.split(r"_split", f)[0] for f in biblical_files}
    ordered = []
    for idref in tree.getroot().findall(".//opf:spine/opf:itemref", ns):
        href = manifest.get(idref.get("idref"), "")
        base = os.path.basename(href)
        if re.split(r"_split", base)[0] in stems and base.endswith(".xhtml"):
            ordered.append(base)
    # fallback: si el opf no resolviera, orden lexicografico de los biblicos conocidos
    return ordered or sorted(biblical_files)


def extract_all_notes(books):
    biblical_files = set(c["file"] for chaps in books.values() for c in chaps)
    note_files = []
    for fname in sorted(os.listdir(BASE_DIR)):
        if not fname.endswith(".xhtml") or fname in biblical_files:
            continue
        sample = open(os.path.join(BASE_DIR, fname), encoding="utf-8").read(5000)
        if "class_s5hg" in sample or "class_s5hj" in sample:
            note_files.append(fname)
    notes = {}
    for fname in note_files:
        soup = BeautifulSoup(open(os.path.join(BASE_DIR, fname), encoding="utf-8"), "lxml")
        for p in soup.find_all("p"):
            cls = p.get("class", [])
            if "class_s5hg" not in cls and "class_s5hj" not in cls:
                continue
            anchor = p.get("id")
            if not anchor:
                continue
            for a in p.find_all("a", class_="class_s2prz"):
                a.decompose()
            text = element_to_markdown(p).strip()
            if len(text) > 2 and text[1] == " " and text[0].isalpha() and text[0].islower():
                text = text[2:].strip()
            notes[anchor] = {"text": text, "type": "C01"}
    return notes


def element_to_markdown(elem):
    parts = []
    for child in elem.children:
        if isinstance(child, NavigableString):
            parts.append(str(child))
        elif isinstance(child, Tag):
            tag_name = child.name
            if tag_name in ("b", "strong"):
                parts.append(f"**{element_to_markdown(child)}**")
            elif tag_name in ("i", "em"):
                parts.append(f"*{element_to_markdown(child)}*")
            elif tag_name == "span":
                cls = child.get("class", [])
                txt = element_to_markdown(child)
                if "class_s2prj" in cls or "class_s2psk" in cls or "class_s2prz" in cls:
                    parts.append(f"*{txt}*")
                elif "class_s2ps" in cls:
                    parts.append(f"**{txt}**")
                else:
                    parts.append(txt)
            elif tag_name == "a":
                parts.append(element_to_markdown(child))
            elif tag_name == "br":
                parts.append(" ")
            elif tag_name == "sup":
                parts.append(f"^{element_to_markdown(child)}")
            elif tag_name == "sub":
                parts.append(f"~{element_to_markdown(child)}~")
            else:
                parts.append(element_to_markdown(child))
    return "".join(parts)


def clean_ws(text):
    return re.sub(r"\s+", " ", text.replace("\n", " ")).strip()


def parse_ref_prefix(text):
    """'<Libro> <cap>[:<ver>]...' -> (nombre_libro_canonico, cap, ver|None) o None."""
    text = clean_ws(text)
    for name in BOOK_NAMES_SORTED:
        if text == name or text.startswith(name + " "):
            rest = text[len(name):].strip()
            m = re.match(r"(\d+)(?::(\d+))?", rest)
            if m:
                canon = BOOK_ALIAS.get(name, name)
                return canon, int(m.group(1)), (int(m.group(2)) if m.group(2) else None)
            return None
    return None


class Processor:
    def __init__(self, anchor_map, notes_map):
        self.anchor_map = anchor_map
        self.notes_map = notes_map
        self.rows = []
        self.book = None
        self.chapter = None
        self.verse_num = None
        self.verse_text = []
        self.verse_notes = []
        self.verse_types = []
        self.emitted_chapters = set()
        self.marker_ok = 0
        self.marker_bad = 0
        self.pending_marker_verse = None

    @property
    def book_usfm(self):
        return BOOK_MAP.get(self.book or "", "")

    def set_book(self, book_name):
        self.book = BOOK_ALIAS.get(book_name, book_name)

    def flush_verse(self):
        # SIEMPRE limpia el buffer: esa era la fuga Rut -> 1 Samuel
        try:
            if self.verse_num is None or not self.book or not self.chapter:
                return
            text = clean_ws("".join(self.verse_text))
            if text:
                self.rows.append({
                    "version_id": "NBLA-BCE", "version_abbreviation": "NBLA",
                    "version_title": "NBLA, Biblia Cronológica de Estudio",
                    "book_usfm": self.book_usfm, "book_name": self.book,
                    "chapter_usfm": f"{self.book_usfm}{self.chapter:03d}",
                    "is_chapter": 0, "item_type": "verse",
                    "verse_numbers": str(self.verse_num), "text": text,
                    "rlw_text": " | ".join(self.verse_notes), "rlw_type": "|".join(self.verse_types),
                })
        finally:
            self.verse_num = None
            self.verse_text = []
            self.verse_notes = []
            self.verse_types = []

    def emit_chapter_heading(self, text):
        key = (self.book_usfm, self.chapter)
        if not self.book or self.chapter is None or key in self.emitted_chapters:
            return
        self.emitted_chapters.add(key)
        self.rows.append({
            "version_id": "NBLA-BCE", "version_abbreviation": "NBLA",
            "version_title": "NBLA, Biblia Cronológica de Estudio",
            "book_usfm": self.book_usfm, "book_name": self.book,
            "chapter_usfm": f"{self.book_usfm}{self.chapter:03d}",
            "is_chapter": 1, "item_type": "chapter_heading", "verse_numbers": "",
            "text": clean_ws(text), "rlw_text": "", "rlw_type": "",
        })

    def emit_heading(self, text, kind="heading1"):
        if not self.book:
            return
        self.rows.append({
            "version_id": "NBLA-BCE", "version_abbreviation": "NBLA",
            "version_title": "NBLA, Biblia Cronológica de Estudio",
            "book_usfm": self.book_usfm, "book_name": self.book,
            "chapter_usfm": f"{self.book_usfm}{self.chapter:03d}" if self.chapter else "",
            "is_chapter": 0, "item_type": kind, "verse_numbers": "",
            "text": clean_ws(text), "rlw_text": "", "rlw_type": "",
        })

    def emit_article(self, title, body, verse_ref=""):
        if not self.book:
            return
        self.rows.append({
            "version_id": "NBLA-BCE", "version_abbreviation": "NBLA",
            "version_title": "NBLA, Biblia Cronológica de Estudio",
            "book_usfm": self.book_usfm, "book_name": self.book,
            "chapter_usfm": f"{self.book_usfm}{self.chapter:03d}" if self.chapter else "",
            "is_chapter": 0, "item_type": "article_ref", "verse_numbers": verse_ref,
            "text": f"{title}\n\n{body}".strip(), "rlw_text": "", "rlw_type": "",
        })

    def apply_marker(self, text, emit_chapter=False):
        """Heading de segmento/reanudacion: cambia estado y deja heading bajo el NUEVO estado."""
        parsed = parse_ref_prefix(text)
        if not parsed:
            return False
        self.flush_verse()
        book_name, chapter, verse = parsed
        self.set_book(book_name)
        self.chapter = chapter
        self.pending_marker_verse = verse
        if emit_chapter:
            self.emit_chapter_heading(text)
        else:
            self.emit_heading(text)
        return True

    def tokenize(self, node):
        tokens = []
        for child in node.children:
            if isinstance(child, NavigableString):
                tokens.append(("text", str(child)))
            elif isinstance(child, Tag):
                cls = set(child.get("class", []))
                if child.name == "a" and cls & NOTE_LINK_CLASSES:
                    href = child.get("href", "")
                    if "#" in href:
                        tokens.append(("note", href.split("#")[1]))
                    continue
                if child.name == "span" and cls & VERSE_NUM_CLASSES:
                    try:
                        tokens.append(("verse_num", int(child.get_text(strip=True))))
                    except ValueError:
                        tokens.append(("text", element_to_markdown(child)))
                    continue
                tokens.extend(self.tokenize(child))
        return tokens

    def process_file(self, file_name):
        soup = BeautifulSoup(open(os.path.join(BASE_DIR, file_name), encoding="utf-8"), "lxml")
        body = soup.find("body")
        if not body:
            return
        for elem in body.children:
            if not isinstance(elem, Tag):
                continue
            eid = elem.get("id", "")
            cls = set(elem.get("class", []))
            text = elem.get_text(strip=True)

            if eid in self.anchor_map:  # autoridad maxima: indice de capitulos
                self.flush_verse()
                info = self.anchor_map[eid]
                self.set_book(info["book"])
                self.chapter = info["chapter"]
                self.pending_marker_verse = None
                self.emit_chapter_heading(text)
                continue

            if cls & RESUME_CLASSES:  # class_s7c: reanudacion cronologica
                if self.apply_marker(text):
                    continue
                self.flush_verse(); self.emit_heading(text); continue

            if cls & CHAPTER_CLASSES:  # s2h1 / s4pb (incl. rangos)
                parsed = parse_ref_prefix(text)
                if parsed:
                    is_range = ":" in text.split(parsed[0], 1)[-1]
                    self.apply_marker(text, emit_chapter=not is_range)
                else:
                    self.flush_verse()
                    self.emit_chapter_heading(text)
                continue

            if cls & SECTION_CLASSES:
                self.flush_verse(); self.emit_heading(text); continue

            if cls & TRANSITION_CLASSES:
                continue

            if cls & ARTICLE_TITLE_CLASSES:
                self.flush_verse()
                title = clean_ws(text)
                m = re.search(r"\(([A-Za-zÁÉÍÓÚÑáéíóúñ]+)\s+(\d+):(\d+)[^)]*\)", title)
                verse_ref = f"{m.group(2)}:{m.group(3)}" if m else ""
                parts = []
                sib = elem.find_next_sibling()
                while sib and isinstance(sib, Tag):
                    if set(sib.get("class", [])) & ARTICLE_BODY_CLASSES:
                        parts.append(clean_ws(element_to_markdown(sib)))
                        sib = sib.find_next_sibling()
                    else:
                        break
                self.emit_article(title, " ".join(parts), verse_ref)
                continue

            if cls & VERSE_CLASSES:
                if self.verse_num is not None and self.verse_text:
                    self.verse_text.append(" ")
                for typ, val in self.tokenize(elem):
                    if typ == "verse_num":
                        if self.pending_marker_verse is not None:
                            if val == self.pending_marker_verse:
                                self.marker_ok += 1
                            else:
                                self.marker_bad += 1
                            self.pending_marker_verse = None
                        self.flush_verse()
                        self.verse_num = val
                    elif typ == "note":
                        if val in self.notes_map:
                            self.verse_notes.append(self.notes_map[val]["text"])
                            self.verse_types.append(self.notes_map[val]["type"])
                    else:
                        self.verse_text.append(val)
                continue
        # SIN flush al final del archivo: el estado y el buffer cruzan archivos (spine)


def main():
    books, anchor_map = parse_index()
    notes_map = extract_all_notes(books)
    biblical = sorted(set(c["file"] for chaps in books.values() for c in chaps))
    files = spine_files(biblical)
    print(f"Libros: {len(books)} | notas: {len(notes_map)} | archivos en spine: {len(files)}")
    proc = Processor(anchor_map, notes_map)
    for f in files:
        proc.process_file(f)
    proc.flush_verse()

    verses = [r for r in proc.rows if r["item_type"] == "verse"]
    keys = [(r["book_usfm"], r["chapter_usfm"], r["verse_numbers"]) for r in verses]
    from collections import Counter
    dups = [k for k, c in Counter(keys).items() if c > 1]
    chapters = set((r["book_usfm"], r["chapter_usfm"]) for r in verses)
    print(f"Filas: {len(proc.rows)} | versiculos: {len(verses)} | claves distintas: {len(set(keys))} "
          f"| duplicadas: {len(dups)} | capitulos: {len(chapters)} | markers ok/bad: {proc.marker_ok}/{proc.marker_bad}")

    os.makedirs(os.path.dirname(OUTPUT_CSV), exist_ok=True)
    fields = ["version_id", "version_abbreviation", "version_title", "book_usfm", "book_name",
              "chapter_usfm", "is_chapter", "item_type", "verse_numbers", "text", "rlw_text", "rlw_type"]
    with open(OUTPUT_CSV, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, quoting=csv.QUOTE_ALL)
        w.writeheader(); w.writerows(proc.rows)
    print(f"OK -> {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
