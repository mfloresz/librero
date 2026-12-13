#!/usr/bin/env python3
"""Extrae cuerpos de articulos/sidebars con cuerpo de NVI-EST, NTV-EST y BEE.

Fuentes (solo lectura):
- NVI: aside#sba-/sbm-/sbc-/sbmod-/sbfig- en "NVI, Biblia de Estudio/extracted/text/*.html"
- NTV: div.chart|map|profile e ids *_KeyMap_DiarioVivir en "Biblia Estudio NTV/extracted_epub/text/*.html"
- BEE: div.sidebar#sb-* y div.chapter#intro* en "Biblia de Estudio Esquematizada/extracted/OEBPS/*.html"

Salida: procesado/fixed/<VERSION>_articles.json
Uso: python3 procesado/fix_articles.py [nvi|ntv|bee|all]
"""
import glob
import json
import os
import re
import sys

from bs4 import BeautifulSoup

BOOK_NUM_USFM = {
    1: "GEN", 2: "EXO", 3: "LEV", 4: "NUM", 5: "DEU", 6: "JOS", 7: "JDG", 8: "RUT",
    9: "1SA", 10: "2SA", 11: "1KI", 12: "2KI", 13: "1CH", 14: "2CH", 15: "EZR", 16: "NEH",
    17: "EST", 18: "JOB", 19: "PSA", 20: "PRO", 21: "ECC", 22: "SNG", 23: "ISA", 24: "JER",
    25: "LAM", 26: "EZK", 27: "DAN", 28: "HOS", 29: "JOL", 30: "AMO", 31: "OBA", 32: "JON",
    33: "MIC", 34: "NAM", 35: "HAB", 36: "ZEP", 37: "HAG", 38: "ZEC", 39: "MAL", 40: "MAT",
    41: "MRK", 42: "LUK", 43: "JHN", 44: "ACT", 45: "ROM", 46: "1CO", 47: "2CO", 48: "GAL",
    49: "EPH", 50: "PHP", 51: "COL", 52: "1TH", 53: "2TH", 54: "1TI", 55: "2TI", 56: "TIT",
    57: "PHM", 58: "HEB", 59: "JAS", 60: "1PE", 61: "2PE", 62: "1JN", 63: "2JN", 64: "3JN",
    65: "JUD", 66: "REV",
}


def txt(elem):
    if elem is None:
        return ""
    return re.sub(r"\s+", " ", elem.get_text(separator=" ", strip=True)).strip()


def fix_dropcap(t):
    return re.sub(r"^([A-ZÁÉÍÓÚÑ]) ([a-záéíóúñ])", r"\1\2", t)


def flatten_table(table):
    lines = []
    for tr in table.find_all("tr"):
        cells = [txt(c) for c in tr.find_all(["td", "th"])]
        cells = [c for c in cells if c]
        if cells:
            lines.append(" | ".join(cells))
    return "\n".join(lines)


def save(name, records):
    out = os.path.join("procesado", "fixed", name)
    json.dump(records, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    bodies = sum(1 for r in records if r["body"])
    print(f"{name}: {len(records)} registros, {bodies} con cuerpo -> {out}")


# --------------------------------------------------------------------- NVI
def fix_nvi():
    base = os.path.join("Biblias", "Biblias-Estudio", "NVI, Biblia de Estudio", "extracted", "text")
    found = {}
    kindmap = {"sba-": "article", "sbm-": "map", "sbc-": "chart", "sbmod-": "model", "sbfig-": "figure"}
    for path in sorted(glob.glob(os.path.join(base, "part*.html"))):
        soup = BeautifulSoup(open(path, encoding="utf-8", errors="replace").read(), "html.parser")
        for aside in soup.find_all("aside"):
            aid = aside.get("id", "")
            prefix = next((p for p in kindmap if aid.startswith(p)), None)
            if not prefix:
                continue
            kind = kindmap[prefix]
            title = aside.get("title") or aside.get("aria-label") or ""
            ref_text = ""
            body = ""
            if prefix == "sba-":
                head = aside.find("div", class_="sba_head")
                if head:
                    title = txt(head.find("p", class_="sbh_sba")) or title
                    ref_p = head.find("p", class_="sb1h_sba")
                    ref_text = txt(ref_p)
                parts = []
                first = aside.find("p", class_="sbaft")
                if first:
                    parts.append(fix_dropcap(txt(first)))
                for p in aside.find_all("p", class_="sb"):
                    t = txt(p)
                    if t:
                        parts.append(t)
                body = "\n\n".join(parts)
            elif prefix == "sbfig-":
                cap = aside.find("p", class_="figcap")
                body = txt(cap)
                atr = aside.find("p", class_="figatr")
                if atr and txt(atr):
                    body = (body + "\n" + txt(atr)).strip()
                title = title.replace("Imagen", "Figura").strip() or txt(cap)[:80]
            elif prefix == "sbc-":
                table = aside.find("table")
                body = flatten_table(table) if table else ""
                cap_link = aside.find("caption")
                if cap_link and not title:
                    title = txt(cap_link)
            else:  # sbm-, sbmod-: mapa/modelo (la imagen vive en el catalogo de imagenes)
                h = aside.find("p", class_=re.compile(r"figh"))
                title = txt(h) or title
                cap = aside.find("p", class_="figcap")
                body = txt(cap)
            rec = {
                "version_id": "NVI-EST", "source_id": aid, "kind": kind,
                "title": title, "author": None, "body": body or None,
                "ref_text": ref_text, "anchor_book": None, "anchor_chapter": None, "anchor_verse": None,
                "source_file": os.path.basename(path),
            }
            prev = found.get(aid)
            if prev is None or len(body) > len(prev["body"] or ""):
                found[aid] = rec
    save("NVI-EST_articles.json", sorted(found.values(), key=lambda r: r["source_id"]))


# --------------------------------------------------------------------- NTV
def fix_ntv():
    base = os.path.join("Biblias", "Biblias-Estudio", "Biblia Estudio NTV", "extracted_epub", "text")
    found = {}
    for path in sorted(glob.glob(os.path.join(base, "part*.html"))):
        soup = BeautifulSoup(open(path, encoding="utf-8", errors="replace").read(), "html.parser")
        divs = []
        for d in soup.find_all("div"):
            classes = set(d.get("class", []))
            did = d.get("id", "")
            if classes & {"chart", "map", "profile"} and did:
                divs.append((d, did))
            elif did.endswith("_KeyMap_DiarioVivir"):
                divs.append((d, did))
        for div, did in divs:
            classes = set(div.get("class", []))
            if "chart" in classes:
                kind = "chart"
            elif "map" in classes:
                kind = "map"
            elif "profile" in classes:
                kind = "profile"
            else:
                kind = "keymap"
            title = ""
            ref_text = ""
            if kind == "chart":
                title = txt(div.find("p", class_="div-chart-chart-title"))
                ref_text = txt(div.find("p", class_="div-chart-chart-ref"))
            elif kind == "profile":
                title = txt(div.find("p", class_="div-profile-pro-name"))
            elif kind == "keymap":
                title = txt(div.find("p", class_="div-keymap-mapkey-title"))
            elif kind == "map":
                first_p = div.find("p", class_="div-map-map") or div.find("p")
                if first_p:
                    links = first_p.find_all("a")
                    if links:
                        title = txt(links[0])
                    for a in links[1:]:
                        if ":" in txt(a):
                            ref_text = txt(a)
                            break
            parts = []
            for p in div.find_all("p"):
                cls = " ".join(p.get("class", []))
                if any(k in cls for k in ("div-chart-chart-title", "div-chart-chart-ref",
                                          "div-profile-pro-name", "div-keymap-mapkey-title")):
                    continue
                t = txt(p)
                if t and t != title:
                    parts.append(t)
            for table in div.find_all("table"):
                ft = flatten_table(table)
                if ft:
                    parts.append(ft)
            body = "\n\n".join(parts)
            if not title:
                title = (parts[0][:80] if parts else did)
            rec = {
                "version_id": "NTV-EST", "source_id": did, "kind": kind,
                "title": title, "author": None, "body": body or None,
                "ref_text": ref_text, "anchor_book": None, "anchor_chapter": None, "anchor_verse": None,
                "source_file": os.path.basename(path),
            }
            prev = found.get(did)
            if prev is None or len(body) > len(prev["body"] or ""):
                found[did] = rec
    save("NTV-EST_articles.json", sorted(found.values(), key=lambda r: r["source_id"]))


# --------------------------------------------------------------------- BEE
def fix_bee():
    base = os.path.join("Biblias", "Biblias-Estudio", "Biblia de Estudio Esquematizada", "extracted", "OEBPS")
    records = []
    for path in sorted(glob.glob(os.path.join(base, "sbu-studioesq-*.html"))):
        soup = BeautifulSoup(open(path, encoding="utf-8", errors="replace").read(), "html.parser")
        for div in soup.find_all("div", class_="sidebar"):
            did = div.get("id", "")
            m = re.match(r"sb-(\d{2})(\d{3})(\d{3})", did)
            if not m:
                continue  # map-* y otros: solo imagenes, van al catalogo de imagenes
            book = BOOK_NUM_USFM.get(int(m.group(1)))
            title = txt(div.find("p", class_="sbh"))
            parts = []
            for p in div.find_all("p"):
                cls = " ".join(p.get("class", []))
                if "sbh" in cls and "sbah" not in cls:
                    continue
                t = txt(p)
                if not t:
                    continue
                if "sbah" in cls:
                    parts.append(f"### {t}")
                else:
                    parts.append(t)
            records.append({
                "version_id": "BEE", "source_id": did, "kind": "article",
                "title": title, "author": None, "body": "\n\n".join(parts) or None,
                "ref_text": "", "anchor_book": book, "anchor_chapter": int(m.group(2)),
                "anchor_verse": int(m.group(3)), "source_file": os.path.basename(path),
            })
        for div in soup.find_all("div", class_="chapter"):
            did = div.get("id", "")
            if not did.startswith("intro"):
                continue
            title = txt(div.find("p", class_="ct")) or did
            parts = []
            for p in div.find_all("p"):
                if "ct" in " ".join(p.get("class", [])):
                    continue
                t = txt(p)
                if t:
                    parts.append(t)
            mb = re.match(r"intro(\d{1,2})(?:-|$)", did)
            book = BOOK_NUM_USFM.get(int(mb.group(1))) if mb else None
            records.append({
                "version_id": "BEE", "source_id": did, "kind": "book_intro",
                "title": title, "author": None, "body": "\n\n".join(parts) or None,
                "ref_text": "", "anchor_book": book, "anchor_chapter": None, "anchor_verse": None,
                "source_file": os.path.basename(path),
            })
    save("BEE_articles.json", records)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("nvi", "all"):
        fix_nvi()
    if mode in ("ntv", "all"):
        fix_ntv()
    if mode in ("bee", "all"):
        fix_bee()
