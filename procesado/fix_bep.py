#!/usr/bin/env python3
"""Re-extraccion corregida de la Biblia de Estudio de Patristica (BEP).

Correcciones frente a convert_bep_to_csv.py:
1. Regex de capitulo (Capitulo|Salmo) — los Salmos dicen "Salmo N": antes 2312 versos
   quedaban sin capitulo y el v1 de cada salmo se pegaba al ultimo verso del anterior.
2. Orden de archivos por spine del content.opf (antes: 1-55 -> 99-150 -> 56-98).
3. Libros de un capitulo sin elemento EP (PHM/JUD/2JN/3JN): capitulo inicial = 1.
4. heading1 previo a un chapter_heading hereda el capitulo del heading (orden fuente H1->EP).
5. article_ref captura el href (TODO-N#anchor) y la posicion (verso previo) -> sidecar JSON.
6. Articulos: extrae los 68 cuerpos TODO-01..68 (titulo/autor/cuerpo/notas al pie) -> JSON.

Salidas en procesado/fixed/: BEP_fixed.csv, BEP_articles.json, BEP_article_anchors.json
Lee el arbol ya extraido; NO modifica ninguna fuente.
"""
import csv
import glob
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString

_candidates = glob.glob(os.path.join("Biblias", "Biblias-Estudio", "Bublia de Estudio Patrística", "*", "OEBPS"))
BASE_DIR = Path(_candidates[0])
OUT_DIR = Path("procesado") / "fixed"
OUT_CSV = OUT_DIR / "BEP_fixed.csv"
OUT_ARTICLES = OUT_DIR / "BEP_articles.json"
OUT_ANCHORS = OUT_DIR / "BEP_article_anchors.json"

VERSION_ID = "BEP"; VERSION_ABBR = "BEP"; VERSION_TITLE = "Biblia de Estudio de Patrística"
BOOK_MAP = {
    1: ("GEN", "Génesis"), 2: ("EXO", "Éxodo"), 3: ("LEV", "Levítico"), 4: ("NUM", "Números"),
    5: ("DEU", "Deuteronomio"), 6: ("JOS", "Josué"), 7: ("JDG", "Jueces"), 8: ("RUT", "Rut"),
    9: ("1SA", "1 Samuel"), 10: ("2SA", "2 Samuel"), 11: ("1KI", "1 Reyes"), 12: ("2KI", "2 Reyes"),
    13: ("1CH", "1 Crónicas"), 14: ("2CH", "2 Crónicas"), 15: ("EZR", "Esdras"), 16: ("NEH", "Nehemías"),
    17: ("EST", "Ester"), 18: ("JOB", "Job"), 19: ("PSA", "Salmos"), 20: ("PRO", "Proverbios"),
    21: ("ECC", "Eclesiastés"), 22: ("SNG", "Cantares"), 23: ("ISA", "Isaías"), 24: ("JER", "Jeremías"),
    25: ("LAM", "Lamentaciones"), 26: ("EZK", "Ezequiel"), 27: ("DAN", "Daniel"), 28: ("HOS", "Oseas"),
    29: ("JOL", "Joel"), 30: ("AMO", "Amós"), 31: ("OBA", "Abdías"), 32: ("JON", "Jonás"),
    33: ("MIC", "Miqueas"), 34: ("NAM", "Nahúm"), 35: ("HAB", "Habacuc"), 36: ("ZEP", "Sofonías"),
    37: ("HAG", "Hageo"), 38: ("ZEC", "Zacarías"), 39: ("MAL", "Malaquías"), 40: ("MAT", "Mateo"),
    41: ("MRK", "Marcos"), 42: ("LUK", "Lucas"), 43: ("JHN", "Juan"), 44: ("ACT", "Hechos"),
    45: ("ROM", "Romanos"), 46: ("1CO", "1 Corintios"), 47: ("2CO", "2 Corintios"), 48: ("GAL", "Gálatas"),
    49: ("EPH", "Efesios"), 50: ("PHP", "Filipenses"), 51: ("COL", "Colosenses"), 52: ("1TH", "1 Tesalonicenses"),
    53: ("2TH", "2 Tesalonicenses"), 54: ("1TI", "1 Timoteo"), 55: ("2TI", "2 Timoteo"), 56: ("TIT", "Tito"),
    57: ("PHM", "Filemón"), 58: ("HEB", "Hebreos"), 59: ("JAS", "Santiago"), 60: ("1PE", "1 Pedro"),
    61: ("2PE", "2 Pedro"), 62: ("1JN", "1 Juan"), 63: ("2JN", "2 Juan"), 64: ("3JN", "3 Juan"),
    65: ("JUD", "Judas"), 66: ("REV", "Apocalipsis"),
}
SINGLE_CHAPTER = {"OBA", "PHM", "JUD", "2JN", "3JN"}


def spine_order():
    ns = {"opf": "http://www.idpf.org/2007/opf"}
    tree = ET.parse(BASE_DIR / "content.opf")
    manifest = {i.get("id"): i.get("href") for i in tree.getroot().findall(".//opf:manifest/opf:item", ns)}
    order = {}
    for idx, ref in enumerate(tree.getroot().findall(".//opf:spine/opf:itemref", ns)):
        href = manifest.get(ref.get("idref"), "")
        order[os.path.basename(href)] = idx
    return order


def get_text(elem):
    if elem is None:
        return ""
    return re.sub(r"\s+", " ", elem.get_text(separator=" ", strip=True)).strip()


def get_inline_text(elem):
    if elem is None:
        return ""
    text = elem.get_text(separator=" ", strip=True)
    text = re.sub(r"^([A-ZÁÉÍÓÚÑ]) ([a-záéíóúñ])", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_rich_text(elem):
    def _recursive(node):
        parts = []
        for child in node.children:
            if isinstance(child, NavigableString):
                parts.append(str(child))
            elif child.name == "img":
                continue
            elif child.name == "span" and child.get("class"):
                classes = " ".join(child.get("class"))
                inner = _recursive(child)
                stripped = inner.strip()
                if not stripped:
                    parts.append(inner); continue
                prefix = inner[:len(inner) - len(inner.lstrip())]
                suffix = inner[len(inner.rstrip()):]
                if "Notas_Notas-Bold" in classes:
                    parts.append(f"{prefix}**{stripped}**{suffix}")
                elif "Notas_Notas-Italic" in classes or "Notas_Notas-Griego" in classes:
                    parts.append(f"{prefix}*{stripped}*{suffix}")
                else:
                    parts.append(inner)
            elif child.name in ("b", "strong"):
                inner = _recursive(child); s = inner.strip()
                parts.append(f"{inner[:len(inner)-len(inner.lstrip())]}**{s}**{inner[len(inner.rstrip()):]}")
            elif child.name in ("i", "em"):
                inner = _recursive(child); s = inner.strip()
                parts.append(f"{inner[:len(inner)-len(inner.lstrip())]}*{s}*{inner[len(inner.rstrip()):]}")
            else:
                parts.append(_recursive(child))
        return "".join(parts)
    return re.sub(r"\s+", " ", _recursive(elem)).strip()


def parse_endnotes(soup):
    endnotes = {}
    for p in soup.find_all("p", class_="Notas"):
        a = p.find("a", class_="_idEndnoteAnchor")
        if not a:
            continue
        m = re.search(r"endnote-(\d+)-backlink", a.get("href", ""))
        if not m:
            continue
        img = a.find("img")
        note_type = "C??"
        if img:
            mi = re.search(r"BEP-iconos-(\d+)\.jpg", img.get("src", ""))
            if mi:
                note_type = f"C{mi.group(1).zfill(2)}"
        note_text = re.sub(r"^\d+\s+", "", extract_rich_text(a))
        endnotes[int(m.group(1))] = (note_text, note_type)
    return endnotes


def extract_verse_number_and_text(p_elem):
    # El numero puede venir partido en dos spans (ej. "1"+"2" = versiculo 12)
    verse_num = "".join(get_text(sp) for sp in p_elem.find_all("span", class_=re.compile(r"Text-Bib_Text-Bib-Num-versic"))).strip()
    note_ids = []
    for a in p_elem.find_all("a", class_="_idEndnoteLink"):
        m = re.search(r"endnote-(\d+)", a.get("href", ""))
        if m:
            note_ids.append(int(m.group(1)))
    text_parts = []
    for child in p_elem.children:
        if isinstance(child, NavigableString):
            text_parts.append(str(child)); continue
        if child.name == "span" and child.get("class") and "Text-Bib_Text-Bib-Num-versic" in " ".join(child.get("class")):
            continue
        if child.find("a", class_="_idEndnoteLink"):
            text_parts.append(" "); continue
        if child.name == "a" and child.get("class") and "_idEndnoteLink" in " ".join(child.get("class")):
            text_parts.append(" "); continue
        text_parts.append(get_text(child))
    return verse_num, re.sub(r"\s+", " ", "".join(text_parts)).strip(), note_ids


def get_book_files(book_num, order):
    files = []
    for f in BASE_DIR.iterdir():
        if f.is_file() and f.suffix == ".xhtml" and re.match(rf"CLIE_BEP_{book_num}_(.+?)_vF_FW_Bs(-?\d*)?(?:_split(\d+))?\.xhtml$", f.name):
            files.append(f)
    files.sort(key=lambda f: order.get(f.name, 9999))
    return files


def parse_book(book_num, book_usfm, book_name, writer, order, anchors):
    files = get_book_files(book_num, order)
    all_items = []
    endnotes_global = {}
    current_chapter = 1 if book_usfm in SINGLE_CHAPTER else None

    for filepath in files:
        soup = BeautifulSoup(open(filepath, encoding="utf-8").read(), "html.parser")
        endnotes_global.update(parse_endnotes(soup))
        body = soup.find("body")
        if not body:
            continue
        for tag in body.find_all(["p", "ul"]):
            cls = " ".join(tag.get("class", []))
            if "EP-Capitulo-y-Num" in cls:
                text = get_inline_text(tag)
                m = re.search(r"(?:Capítulo|Salmo)\s+(\d+)", text)
                if m:
                    current_chapter = int(m.group(1))
                    all_items.append({"type": "chapter_heading", "chapter": current_chapter, "verse": "", "text": text, "notes": [], "href": ""})
                continue
            if "SUBt-tulos_SUBT-1--linea1" in cls:
                all_items.append({"type": "heading1", "chapter": current_chapter, "verse": "", "text": get_inline_text(tag), "notes": [], "href": ""})
                continue
            if tag.name == "ul":
                li = tag.find("li", class_=re.compile(r"SUBt-tulos_Ver-articulo"))
                if li:
                    a = li.find("a", href=True)
                    if a:
                        link_text = get_inline_text(a)
                        prev_verse = next((it["verse"] for it in reversed(all_items) if it["type"] == "verse"), "")
                        anchors.append({
                            "book_usfm": book_usfm, "chapter": current_chapter,
                            "prev_verse": prev_verse, "href": a.get("href", ""), "link_text": link_text,
                        })
                        all_items.append({"type": "article_ref", "chapter": current_chapter, "verse": "", "text": link_text, "notes": [], "href": a.get("href", "")})
                continue
            if "Normal" in cls and "Notas" not in cls:
                verse_num, verse_text, note_ids = extract_verse_number_and_text(tag)
                # Heading de capitulo sin clase EP (ej. Josue 19: <p Normal><a>Capítulo 19</a></p>)
                mh = re.fullmatch(r"(Capítulo|Salmo)\s*(\d+)", verse_text or "")
                if mh and not verse_num:
                    current_chapter = int(mh.group(2))
                    all_items.append({"type": "chapter_heading", "chapter": current_chapter, "verse": "", "text": f"{mh.group(1)} {mh.group(2)}", "notes": [], "href": ""})
                    continue
                # Numero partido entre spans: num="2" y texto que empieza "1 ..." (deberia ser 21)
                if verse_num.isdigit() and len(verse_num) == 1 and verse_text[:1].isdigit() and verse_text[1:2] == " ":
                    prev_num = next((int(it["verse"]) for it in reversed(all_items) if it["type"] == "verse" and str(it["verse"]).isdigit()), None)
                    if prev_num is not None and int(verse_num + verse_text[0]) == prev_num + 1:
                        verse_num = verse_num + verse_text[0]
                        verse_text = verse_text[2:].lstrip()
                if not verse_num and verse_text:
                    last_verse = None
                    for prev in reversed(all_items):
                        if prev["type"] == "verse":
                            last_verse = prev; break
                        if prev["type"] == "chapter_heading":
                            break
                    if last_verse:
                        last_verse["text"] += " " + verse_text
                        last_verse["notes"].extend(note_ids)
                        continue
                    verse_num = "1"
                if verse_text:
                    all_items.append({"type": "verse", "chapter": current_chapter, "verse": verse_num, "text": verse_text, "notes": note_ids, "href": ""})
                continue

    # heading1 inmediatamente previo a un chapter_heading hereda su capitulo
    for i, item in enumerate(all_items[:-1]):
        if item["type"] == "heading1" and all_items[i + 1]["type"] == "chapter_heading":
            item["chapter"] = all_items[i + 1]["chapter"]

    for item in all_items:
        if item["notes"]:
            texts, types = [], []
            for nid in item["notes"]:
                if nid in endnotes_global:
                    t, ty = endnotes_global[nid]
                    texts.append(f"[{ty}] {t}"); types.append(ty)
            item["note_text"] = " | ".join(texts); item["note_type"] = "|".join(types)
        else:
            item["note_text"] = ""; item["note_type"] = ""

    for item in all_items:
        ch = item["chapter"] if item["chapter"] else ""
        writer.writerow({
            "version_id": VERSION_ID, "version_abbreviation": VERSION_ABBR, "version_title": VERSION_TITLE,
            "book_usfm": book_usfm, "book_name": book_name,
            "chapter_usfm": f"{book_usfm}.{ch}" if ch else "",
            "is_chapter": "True" if item["type"] == "chapter_heading" else "False",
            "item_type": item["type"], "verse_numbers": item["verse"], "text": item["text"],
            "rlw_text": item.get("note_text", ""), "rlw_type": item.get("note_type", ""),
        })
    return all_items


def extract_articles():
    """68 cuerpos TODO-01..68 + titulos del indice como control cruzado."""
    index_titles = {}
    idx_file = BASE_DIR / "BEP_Articulos_INDEX_TODO.xhtml"
    if idx_file.exists():
        soup = BeautifulSoup(open(idx_file, encoding="utf-8").read(), "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "TODO-" in href:
                fname = os.path.basename(href.split("#")[0])
                index_titles.setdefault(fname, []).append(get_text(a))

    articles = []
    for n in range(1, 200):
        path = BASE_DIR / f"BEP_Articulos_INDEX_TODO-{n}.xhtml"
        if not path.exists():
            continue
        soup = BeautifulSoup(open(path, encoding="utf-8").read(), "html.parser")
        body = soup.find("body")
        title_parts, body_parts, author_parts, footnotes = [], [], [], []
        for p in body.find_all("p"):
            cls = " ".join(p.get("class", []))
            if "Tit-ARTICULOS---Copia" in cls:
                t = re.sub(r"\s+", " ", p.get_text(separator="")).strip()
                if t:
                    title_parts.append(t)
                continue
            if "OCULTO" in cls or "Tit-ARTICULOS" in cls:
                continue
            if "EP-AUTOR" in cls or "AUTOR-detalle" in cls or "AUTOR" in cls:
                t = extract_rich_text(p)
                if t:
                    author_parts.append(t)
                continue
            if "Bibliograf" in cls:
                continue
            if "NOTAS-PIE" in cls or "Notas_pie" in cls:
                t = extract_rich_text(p)
                if t:
                    footnotes.append(t)
                continue
            if "EP-Subtit" in cls:
                t = extract_rich_text(p)
                if t:
                    body_parts.append(f"\n### {t}\n")
                continue
            if any(k in cls for k in ("EP-normal", "Coment-Artic-EP-normal", "Linea-Sangrado")):
                t = extract_rich_text(p)
                if t:
                    if not body_parts:
                        t = re.sub(r"^([A-ZÁÉÍÓÚÑ]) ([a-záéíóúñ])", r"\1\2", t)
                    body_parts.append(t)
                continue
        title = " ".join(title_parts).strip()
        if not title and index_titles.get(path.name):
            title = index_titles[path.name][0]
        body_text = "\n\n".join(x for x in body_parts if x.strip())
        if footnotes:
            body_text += "\n\nNotas al pie:\n" + "\n".join(footnotes)
        articles.append({
            "file": path.name, "title": title,
            "author": " ".join(author_parts) or None,
            "body": body_text, "index_titles": index_titles.get(path.name, []),
        })
    return articles


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    order = spine_order()
    anchors = []
    fields = ["version_id", "version_abbreviation", "version_title", "book_usfm", "book_name",
              "chapter_usfm", "is_chapter", "item_type", "verse_numbers", "text", "rlw_text", "rlw_type"]
    with open(OUT_CSV, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for num in sorted(BOOK_MAP):
            usfm, name = BOOK_MAP[num]
            parse_book(num, usfm, name, writer, order, anchors)
    articles = extract_articles()
    json.dump(articles, open(OUT_ARTICLES, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(anchors, open(OUT_ANCHORS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # verificacion rapida
    rows = list(csv.DictReader(open(OUT_CSV, encoding="utf-8-sig")))
    verses = [r for r in rows if r["item_type"] == "verse"]
    empty_ch = [r for r in verses if not r["chapter_usfm"]]
    chaps = set(r["chapter_usfm"] for r in verses)
    print(f"BEP fixed: versiculos={len(verses)} sin_capitulo={len(empty_ch)} capitulos={len(chaps)} "
          f"article_refs={sum(1 for r in rows if r['item_type']=='article_ref')} anchors={len(anchors)} articulos={len(articles)} "
          f"con_cuerpo={sum(1 for a in articles if a['body'])}")
    print(f"OK -> {OUT_CSV} | {OUT_ARTICLES} | {OUT_ANCHORS}")


if __name__ == "__main__":
    main()
