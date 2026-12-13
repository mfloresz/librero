#!/usr/bin/env python3
"""Catalogo de imagenes v2 -> images / image_occurrences / images_fts en librero.db.

Tres capas:
1. Assets: 1 fila por (version, sha256), copia en procesado/images/<version>/
   (iconos/reglas diminutos a _iconos/ compartido, una sola copia por hash).
2. Occurrences: caminata ESTRUCTURAL BeautifulSoup dentro de cada EPUB (zip),
   con anclas por fuente (aside id, p.com, div sidebar, maquina de estados
   cronologica, href a articulo...) etiquetadas anchor_source/kind/confidence.
   Figcaption SOLO del <figure> dueño. heading_before = heading real; la cola
   de prosa previa va a context_before.
3. images_fts: 1 doc por asset con contenido (chrome excluido por
   search_policy), campos title_text>alt>figcaption>ocr>contexto, porter.

Iconos semanticos: BEP nota-tipo (faceta sobre notas), NVI xref-tipo segun
leyenda interna (rama=aplicacion, siluetas=personaje, pala=arqueologia),
NBLA cabeceras de sidebar por tema, NTV perfil generico (significado en el alt).
Reglas/logos/filigranas/banners: search_policy=exclude.

Idempotente: borra images/occurrences/FTS y recarga. Fuentes intactas.
"""
import hashlib
import importlib.util
import io
import json
import os
import posixpath
import re
import sqlite3
import sys
import zipfile
from collections import Counter, defaultdict

from bs4 import BeautifulSoup
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from citations import fold, parse_citations  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "procesado", "librero.db")
IMG_ROOT = os.path.join(ROOT, "procesado", "images")
BIBLIAS = os.path.join(ROOT, "Biblias")
CANON = json.load(open(os.path.join(ROOT, "procesado", "canon_books.json"), encoding="utf-8"))
BOOK_NUM_USFM = {1:"GEN",2:"EXO",3:"LEV",4:"NUM",5:"DEU",6:"JOS",7:"JDG",8:"RUT",9:"1SA",10:"2SA",11:"1KI",12:"2KI",13:"1CH",14:"2CH",15:"EZR",16:"NEH",17:"EST",18:"JOB",19:"PSA",20:"PRO",21:"ECC",22:"SNG",23:"ISA",24:"JER",25:"LAM",26:"EZK",27:"DAN",28:"HOS",29:"JOL",30:"AMO",31:"OBA",32:"JON",33:"MIC",34:"NAM",35:"HAB",36:"ZEP",37:"HAG",38:"ZEC",39:"MAL",40:"MAT",41:"MRK",42:"LUK",43:"JHN",44:"ACT",45:"ROM",46:"1CO",47:"2CO",48:"GAL",49:"EPH",50:"PHP",51:"COL",52:"1TH",53:"2TH",54:"1TI",55:"2TI",56:"TIT",57:"PHM",58:"HEB",59:"JAS",60:"1PE",61:"2PE",62:"1JN",63:"2JN",64:"3Jn",65:"JUD",66:"REV"}
BOOK_NUM_USFM[64] = "3JN"
ABBR_EN = {"Gen":"GEN","Exod":"EXO","Lev":"LEV","Num":"NUM","Deut":"DEU","Josh":"JOS","Judg":"JDG","Ruth":"RUT","1Sam":"1SA","2Sam":"2SA","1Kgs":"1KI","2Kgs":"2KI","1Chr":"1CH","2Chr":"2CH","Ezra":"EZR","Neh":"NEH","Esth":"EST","Job":"JOB","Ps":"PSA","Pr":"PRO","Eccl":"ECC","Song":"SNG","Isa":"ISA","Jer":"JER","Lam":"LAM","Ezek":"EZK","Dan":"DAN","Hos":"HOS","Joel":"JOL","Amos":"AMO","Obad":"OBA","Jon":"JON","Mic":"MIC","Nah":"NAM","Hab":"HAB","Zeph":"ZEP","Hagg":"HAG","Zech":"ZEC","Mal":"MAL","Matt":"MAT","Mark":"MRK","Luke":"LUK","John":"JHN","Acts":"ACT","Rom":"ROM","1Cor":"1CO","2Cor":"2CO","Gal":"GAL","Eph":"EPH","Phil":"PHP","Col":"COL","1Thes":"1TH","2Thes":"2TH","1Tim":"1TI","2Tim":"2TI","Titus":"TIT","Phlm":"PHM","Heb":"HEB","Jas":"JAS","1Pet":"1PE","2Pet":"2PE","1Jn":"1JN","2Jn":"2JN","3Jn":"3JN","Jude":"JUD","Rev":"REV"}
EPUB_VERSION = [("Patrística","BEP"),("diario vivir","NTV-EST"),("esquematizada","BEE"),
                ("Cronológica de Estudio, Interior","NBLA-CRONO"),("NVI, Biblia de Estudio","NVI-EST"),
                ("Reina Valera Revisada","RVR-EST"),("KJV Reese","REESE"),("Diccionario griego","LEX-GRK")]
BEP_ICON_MEANING = {1:"filologica",2:"contextual",3:"doctrinal",4:"devocional",5:"profetica",6:"exegetica",7:"teologica"}
NBLA_TOPIC_ICONS = {"52":("transicion","Transición"),"54":("capsula_de_tiempo","Cápsula de tiempo"),"5A":("graficos_de_tiempo","Gráficos de tiempo"),
    "60":("creencias_e_ideas","Creencias e ideas"),"6M":("cultura_y_sociedad","Cultura y sociedad"),"5M":("religion_y_adoracion","Religión y adoración"),
    "61":("politica_y_gobierno","Política y gobierno"),"78":("arte_y_literatura","Arte y literatura"),"6K":("geografia_y_entorno","Geografía y entorno"),
    "56":("ciencia_y_tecnologia","Ciencia y tecnología"),"6C":("comercio_y_economia","Comercio y economía"),"5Y":("arquitectura_y_construccion","Arquitectura y construcción"),
    "5S":("matrimonio_y_familia","Matrimonio y familia"),"5G":("vida_cotidiana_y_costumbres","Vida cotidiana y costumbres"),"53":("plantas_y_animales","Plantas y animales"),
    "70":("los_cultos_y_lo_sobrenatural","Los cultos y lo sobrenatural"),"59":("agricultura_y_pastoreo","Agricultura y pastoreo"),"5U":("salud_y_medicina","Salud y medicina"),
    "8P":("alimentos_y_bebidas","Alimentos y bebidas")}
NAME_ES_TO_USFM = {fold(v["name_es"]): k for k, v in CANON.items()}
VERSE_MAX = {}


def clean(t):
    return re.sub(r"\s+", " ", t or "").strip()


def txt(elem):
    return clean(elem.get_text(separator=" ", strip=True)) if elem is not None else ""


def finalize_anchor(book, ch, v):
    if not book or book not in CANON:
        return None, None, None
    if ch == 0:
        ch = None
    if v == 0:
        v = None
    if ch is not None and ch > CANON[book]["chapters"]:
        if CANON[book]["chapters"] == 1 and v is None:  # "Judas 13" = verso 13
            v, ch = ch, 1
        else:
            ch, v = None, None
    if v is not None and ch is not None:
        mx = VERSE_MAX.get((book, ch), 0)
        if mx and v > mx + 2:
            v = None
    return book, ch, v


def context_tail(img):
    parts = []
    for el in img.find_all_previous(["p", "div", "li", "h1", "h2", "h3", "h4", "span"]):
        t = txt(el)
        if t:
            parts.append(t)
        if len(parts) >= 4:
            break
    return clean(" ".join(reversed(parts)))[-160:] or None


def real_heading_before(img, limit=40):
    n = 0
    for el in img.find_all_previous(["h1", "h2", "h3", "h4"]):
        t = txt(el)
        if t and len(t) <= 160:
            return t
        n += 1
        if n >= limit:
            break
    return None


def snippet_after(img):
    for sib in img.find_next_siblings(True):
        t = txt(sib)
        if t:
            return t[:200]
        if sib.name == "img":
            continue
    # siguiente bloque fuera del contenedor inmediato
    nxt = img.find_next(["p", "div", "li", "figcaption", "aside"])
    return txt(nxt)[:200] if nxt is not None else None


def caption_owner(img):
    fig = img.find_parent("figure")
    if fig is not None:
        cap = fig.find("figcaption")
        if cap is not None:
            return txt(cap) or None
    return None


def first_citation(text, vid):
    if not text:
        return None
    refs = parse_citations(text, vid)
    if not refs:
        return None
    r = refs[0]
    return finalize_anchor(r["book"], r["chapter"], r["verse_start"])


def version_for(fname):
    for key, vid in EPUB_VERSION:
        if key.lower() in fname.lower():
            return vid
    return "UNK"


def role_from_name(name, size, w, h):
    n = name.lower()
    if "icon" in n or "icono" in n:
        return "icon", "filename"
    if "map" in n or "colormap" in n:
        return "map", "filename"
    if "sb-table" in n or "chart" in n:
        return "chart", "filename"
    if "cover" in n or "cubierta" in n or "portada" in n:
        return "cover", "filename"
    if h is not None and h <= 30 and (w or 0) >= 200:
        return "ornament", "heuristic"
    if size < 5000:
        return "icon", "heuristic"
    return "unknown", "heuristic"


def dims_of(data, name):
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.format.lower(), im.size[0], im.size[1]
    except Exception:
        return os.path.splitext(name)[1].lstrip(".").lower() or None, None, None


class Catalog:
    def __init__(self, conn):
        self.c = conn
        self.totals = Counter()
        self.missing = 0

    def resolve(self, asset_by_path, base_dir, src):
        if not src or src.startswith(("http", "data:")):
            return None
        resolved = posixpath.normpath(posixpath.join(base_dir, src.split("#")[0].split("?")[0]))
        if resolved in asset_by_path:
            return asset_by_path[resolved]
        cand = [iid for pth, iid in asset_by_path.items() if posixpath.basename(pth) == posixpath.basename(resolved)]
        return cand[0] if len(cand) == 1 else None

    def parse(self, raw):
        return BeautifulSoup(raw, "lxml") if raw else BeautifulSoup("", "html.parser")

    # ------------------------------------------------------------------ assets
    def ingest_assets(self, z, vid):
        by_path = {}
        for name in z.namelist():
            if not name.lower().endswith((".jpg", ".jpeg", ".png", ".gif")):
                continue
            data = z.read(name)
            sha = hashlib.sha256(data).hexdigest()
            fmt, w, h = dims_of(data, name)
            role, role_src = role_from_name(name, len(data), w, h)
            tiny = len(data) < 5000 or (h is not None and h <= 30) or (w and h and max(w, h) < 100)
            base = os.path.basename(name)
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", base)
            if tiny:
                rel = os.path.join("_iconos", sha[:12] + os.path.splitext(base)[1].lower())
            else:
                rel = os.path.join(vid, sha[:12] + "_" + safe)
            dst = os.path.join(IMG_ROOT, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not os.path.exists(dst):
                open(dst, "wb").write(data)
            cur = self.c.execute(
                "INSERT OR IGNORE INTO images(version_id,sha256,rel_path,fmt,width,height,bytes,role,role_source,source_path,occurrence_count,search_policy) VALUES (?,?,?,?,?,?,?,?,?,?,0,'index')",
                (vid, sha, rel, fmt, w, h, len(data), role, role_src, name))
            if cur.rowcount:
                by_path[name] = cur.lastrowid
            else:
                by_path[name] = self.c.execute("SELECT id FROM images WHERE version_id=? AND sha256=?", (vid, sha)).fetchone()[0]
        self.c.commit()
        return by_path

    # ------------------------------------------------------------- occurrence base
    def occ_row(self, image_id, vid, xhtml, idx, img, asset_base, anchor=(None, None, None),
                source="none", kind=None, conf=None, meaning=None, article_link=None, caption=None,
                heading=None):
        bk, ch, vv = finalize_anchor(*anchor)
        return (image_id, vid, xhtml, idx, img.get("alt") or None, caption or caption_owner(img),
                heading if heading is not None else real_heading_before(img), context_tail(img),
                snippet_after(img), bk, ch, vv, source, kind, conf, meaning, article_link)

    # ------------------------------------------------------------------ NVI
    def walk_nvi(self, z, vid, asset_by_path, asset_meta):
        rows = []
        for name in z.namelist():
            if not name.lower().endswith((".html", ".xhtml")):
                continue
            rawb = z.read(name)
            if b"<img" not in rawb.lower():
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            base_dir = posixpath.dirname(name)
            for idx, img in enumerate(soup.find_all("img")):
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                if iid is None:
                    self.missing += 1
                    continue
                meta = asset_meta.get(iid, {})
                anchor, source, kind, conf, meaning, link = (None, None, None), "none", None, None, meta.get("symbol_meaning"), None
                aside = img.find_parent("aside")
                aside_id = aside.get("id", "") if aside else ""
                pcom = img.find_parent("p")
                com_id = pcom.get("id", "") if pcom else ""
                if meta.get("icon_kind") == "ornament_rule":
                    pass  # excluir ancla (regla 500x30)
                elif aside is not None:
                    link = aside_id or None
                    m = re.match(r"^(sba|sbm|sbc|sbmod|sbfig)-(\d{2})(\d{3})(\d{3})", aside_id)
                    mq = re.match(r"^(ql|timeline)(\d{2})$", aside_id)
                    if m:
                        anchor = (BOOK_NUM_USFM.get(int(m.group(2))), int(m.group(3)), int(m.group(4)))
                        source = "aside_id"; conf = "high"
                        kind = "subject" if m.group(1) in ("sba", "sbfig") else "insertion_position"
                    elif mq and BOOK_NUM_USFM.get(int(mq.group(2))):
                        anchor = (BOOK_NUM_USFM[int(mq.group(2))], None, None)
                        source, kind, conf = "aside_book", "container_book", "medium"
                    else:
                        cap = caption_owner(img)
                        ref = first_citation(cap, vid) if cap else None
                        if ref and ref[0]:
                            anchor, source, kind, conf = ref, "caption_citation", "subject", "medium"
                if source == "none" and pcom is not None and meta.get("icon_kind") != "ornament_rule":
                    m = re.match(r"^com(\d{2})(\d{3})(\d{3})[a-z]?$", com_id)
                    if m:
                        anchor = (BOOK_NUM_USFM.get(int(m.group(1))), int(m.group(2)), int(m.group(3)))
                        source, kind, conf = "note_paragraph_id", "subject", "high"
                    else:
                        for a in pcom.find_all("a", href=True):
                            mv = re.search(r"#v(\d{2})(\d{3})(\d{3})$", a["href"])
                            if mv:
                                anchor = (BOOK_NUM_USFM.get(int(mv.group(1))), int(mv.group(2)), int(mv.group(3)))
                                source, kind, conf = "verse_link_in_note", "subject", "medium"
                                break
                if source == "none" and meta.get("icon_kind") != "ornament_rule":
                    sec = img.find_parent("section")
                    ms = re.match(r"^(anc|bk|intro)(\d{2})", sec.get("id", "")) if sec else None
                    if ms and BOOK_NUM_USFM.get(int(ms.group(2))):
                        anchor = (BOOK_NUM_USFM[int(ms.group(2))], None, None)
                        source, kind, conf = "section_book", "container_book", "medium"
                rows.append(self.occ_row(iid, vid, name, idx, img, asset_by_path, anchor, source, kind, conf, meaning, link))
        return rows

    # ------------------------------------------------------------------ NTV
    def ntv_harvest_refs(self, z):
        refs = {}
        vs_re = re.compile(r"#vs-([A-Za-z0-9]+)\.(\d+)\.(\d+)")

        def ref_from_link(link):
            if link is None:
                return None
            m = vs_re.search(link.get("href", ""))
            if m and m.group(1) in ABBR_EN:
                return ABBR_EN[m.group(1)], int(m.group(2)), int(m.group(3))
            return None

        for name in z.namelist():
            if not name.lower().endswith((".html", ".xhtml")):
                continue
            rawb = z.read(name)
            if b"DiarioVivir" not in rawb:
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            for div in soup.find_all("div"):
                did = div.get("id", "")
                classes = set(div.get("class", []))
                is_keymap = did.endswith("_KeyMap_DiarioVivir")
                if not (classes & {"chart", "map", "profile"}) and not is_keymap:
                    continue
                if is_keymap:
                    t = txt(div.find("p", class_="div-keymap-mapkey-title"))
                    mbk = re.search(r"EN\s+(.+)$", fold(t))
                    book = NAME_ES_TO_USFM.get(mbk.group(1).strip()) if mbk else None
                    refs[did] = (book, None, None, "keymap")
                    continue
                ref = None
                refp = div.find("p", class_=re.compile(r"div-(chart|profile)-.*-ref"))
                if refp is not None:
                    ref = ref_from_link(refp.find("a", href=True)) or first_citation(txt(refp), "NTV-EST")
                if ref is None and "map" in classes:
                    mp = div.find("p", class_="div-map-map")
                    if mp is not None:
                        for a in mp.find_all("a", href=True):
                            ref = ref_from_link(a)
                            if ref:
                                break
                if ref and ref[0]:
                    kind = "map" if "map" in classes else ("profile" if "profile" in classes else "chart")
                    refs[did] = (*ref, kind)
        return refs

    def walk_ntv(self, z, vid, asset_by_path, asset_meta):
        div_refs = self.ntv_harvest_refs(z)
        rows = []
        intro_re = re.compile(r"(?:arte de la introducci[oó]n a|cronolog[ií]a de)\s+(.+?)(?:\s+\d+)?$")
        for name in z.namelist():
            if not name.lower().endswith((".html", ".xhtml")):
                continue
            rawb = z.read(name)
            if b"<img" not in rawb.lower():
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            base_dir = posixpath.dirname(name)
            for idx, img in enumerate(soup.find_all("img")):
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                if iid is None:
                    self.missing += 1
                    continue
                meta = asset_meta.get(iid, {})
                anchor, source, kind, conf, link = (None, None, None), "none", None, None, None
                meaning = (img.get("alt") or None) if meta.get("icon_kind") == "profile_header" else None
                div = img.find_parent("div")
                art_id = None
                while div is not None:
                    did = div.get("id", "")
                    if did in div_refs:
                        art_id = did
                        break
                    div = div.parent if hasattr(div, "parent") else None
                    if div is not None and div.name == "div" and did in refs_safe(div_refs):
                        art_id = did
                        break
                if art_id is not None:
                    r = div_refs[art_id]
                    anchor = r[:3]
                    link = art_id
                    if r[3] == "keymap":
                        source, kind, conf = "article_title_book", "container_book", "medium"
                    else:
                        source, kind, conf = "article_ref", "subject", "high"
                if source == "none":
                    a = img.find_parent("a", href=True)
                    if a is not None:
                        frag = a["href"].split("#")[-1]
                        if frag in div_refs:
                            r = div_refs[frag]
                            anchor = r[:3]
                            link = frag
                            if r[3] == "keymap":
                                source, kind, conf = "thumbnail_link", "container_book", "medium"
                            else:
                                source, kind, conf = "thumbnail_link", "subject", "high"
                if source == "none" and img.get("alt"):
                    m = intro_re.match(fold(img.get("alt")))
                    if m:
                        book = NAME_ES_TO_USFM.get(m.group(1).strip())
                        if book:
                            anchor = (book, None, None)
                            source, kind, conf = "alt_book_name", "container_book", "medium"
                rows.append(self.occ_row(iid, vid, name, idx, img, asset_by_path, anchor, source, kind, conf, meaning, link))
        return rows

    # ------------------------------------------------------------------ BEE
    def walk_bee(self, z, vid, asset_by_path, asset_meta):
        rows = []
        code_re = re.compile(r"sb-(?:map-)?(\d{2})(\d{3})(\d{3})")
        for name in z.namelist():
            if not name.lower().endswith((".html", ".xhtml")):
                continue
            rawb = z.read(name)
            if b"<img" not in rawb.lower():
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            base_dir = posixpath.dirname(name)
            # secuencia viva: capitulo -> ultimo a#v visto
            last_v = {}

            def note_id(el):
                m = re.match(r"^v(\d{2})(\d{3})(\d{3})$", el.get("id", "") or "")
                return (BOOK_NUM_USFM.get(int(m.group(1))), int(m.group(2)), int(m.group(3))) if m else None

            img_counter = defaultdict(int)
            chapter_divs = soup.find_all("div", class_="chapter") or [soup]
            for cdiv in chapter_divs:
                last = None
                for el in cdiv.descendants:
                    if getattr(el, "name", None) == "a":
                        ref = note_id(el)
                        if ref:
                            last = ref
                    elif getattr(el, "name", None) == "img":
                        src = el.get("src", "")
                        iid = self.resolve(asset_by_path, base_dir, src)
                        idx = img_counter[name]
                        img_counter[name] += 1
                        if iid is None:
                            self.missing += 1
                            continue
                        anchor, source, kind, conf, caption = (None, None, None), "none", None, None, None
                        m = code_re.search(posixpath.basename(src))
                        sidebar = el.find_parent("div", class_="sidebar")
                        sbh = sidebar.find("p", class_="sbh") if sidebar else None
                        if sbh is not None:
                            caption = txt(sbh) or None
                        if m and BOOK_NUM_USFM.get(int(m.group(1))):
                            anchor = (BOOK_NUM_USFM[int(m.group(1))], int(m.group(2)), int(m.group(3)))
                            source = "filename_code"
                            kind = "subject" if "-map-" not in posixpath.basename(src) else "insertion_position"
                            conf = "high"
                        elif sidebar is not None:
                            ms = re.match(r"^sb-(\d{2})(\d{3})(\d{3})", sidebar.get("id", ""))
                            if ms and BOOK_NUM_USFM.get(int(ms.group(1))):
                                anchor = (BOOK_NUM_USFM[int(ms.group(1))], int(ms.group(2)), int(ms.group(3)))
                                source, kind, conf = "sidebar_id", "subject", "high"
                        if source == "none" and last is not None:
                            anchor, source, kind, conf = last, "preceding_verse_anchor", "insertion_position", "medium"
                        rows.append(self.occ_row(iid, vid, name, idx, el, asset_by_path, anchor, source, kind, conf, None, None, caption=caption))
            # imgs fuera de div.chapter (apendices): sin ancla
            seen_idx = set()
            for idx2, img in enumerate(soup.find_all("img")):
                if idx2 < img_counter[name]:
                    continue
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                if iid is None:
                    continue
                rows.append(self.occ_row(iid, vid, name, idx2, img, asset_by_path))
        return rows

    # ------------------------------------------------------------------ BEP
    def walk_bep(self, z, vid, asset_by_path, asset_meta):
        rows = []
        for name in z.namelist():
            if not name.lower().endswith((".xhtml", ".html")):
                continue
            rawb = z.read(name)
            if b"<img" not in rawb.lower():
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            base_dir = posixpath.dirname(name)
            bname = posixpath.basename(name)
            mb = re.match(r"CLIE_BEP_(\d+)_", bname)
            book = BOOK_NUM_USFM.get(int(mb.group(1))) if mb else None
            for idx, img in enumerate(soup.find_all("img")):
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                if iid is None:
                    self.missing += 1
                    continue
                meta = asset_meta.get(iid, {})
                anchor, source, kind, conf, meaning, link, heading = (None, None, None), "none", None, None, meta.get("symbol_meaning"), None, None
                if meta.get("icon_kind") == "note_type_marker":
                    meaning = meta.get("symbol_meaning")
                    if book:
                        anchor = (book, None, None)
                        source, kind, conf = "filename_book_container", "container_book", "low"
                elif bname.startswith("BEP_MAPAS"):
                    for el in img.find_all_previous("p"):
                        t = txt(el)
                        if t.startswith("Mapa"):
                            heading = t
                            break
                elif bname.startswith("BEP_Articulos"):
                    link = bname
                    for el in img.find_all_previous("p"):
                        cls = " ".join(el.get("class", []))
                        if "Tit-ARTICULOS---Copia" in cls:
                            heading = txt(el)
                            break
                elif book:
                    anchor = (book, None, None)
                    source, kind, conf = "filename_book_container", "container_book", "low"
                rows.append(self.occ_row(iid, vid, name, idx, img, asset_by_path, anchor, source, kind, conf, meaning, link, heading=heading))
        return rows

    # ------------------------------------------------------------- NBLA-CRONO
    def walk_crono(self, z, vid, asset_by_path, asset_meta):
        spec = importlib.util.spec_from_file_location("fix_crono", os.path.join(ROOT, "procesado", "fix_crono.py"))
        fc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fc)
        books, anchor_map = fc.parse_index()
        biblical = sorted(set(c["file"] for chaps in books.values() for c in chaps))
        spine = fc.spine_files(biblical)
        rows = []
        # stream global de tops en orden spine
        stream = []  # (file, top, soup)
        for fname in spine:
            soup = self.parse(z.read(posixpath.join("OEBPS", fname)).decode("utf-8", errors="replace"))
            body = soup.find("body")
            if body is None:
                continue
            for top in body.children:
                if getattr(top, "name", None):
                    stream.append((posixpath.join("OEBPS", fname), top))
        spine_set = set(spine)
        book_name = chapter = last_verse = None
        pending = []  # indices en rows esperando forward-fill
        counters = defaultdict(int)
        meta_by_id = asset_meta

        def resolve_pending(state):
            for ri in pending:
                r = rows[ri]
                rows[ri] = r[:9] + (state[0], state[1], state[2], "forward_fill", "subject", "medium") + r[15:]
            pending.clear()

        for si, (fname, top) in enumerate(stream):
            base_dir = "OEBPS"
            for img in top.find_all("img"):
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                idx = counters[fname]
                counters[fname] += 1
                if iid is None:
                    self.missing += 1
                    continue
                meta = meta_by_id.get(iid, {})
                anchor, source, kind, conf = (None, None, None), "none", None, None
                meaning = None
                cls_img = set(img.get("class", []))
                parent_cls = set(img.parent.get("class", [])) if img.parent else set()
                is_transition = "class_s4nv1" in cls_img or posixpath.basename(img.get("src", "")) == "image_rsrc3M52.jpg"
                if meta.get("icon_kind") == "ornament_rule":
                    pass
                elif is_transition:
                    meaning = "transicion"
                    ri = len(rows)
                    rows.append(self.occ_row(iid, vid, fname, idx, img, asset_by_path, anchor, source, kind, conf, meaning, None))
                    pending.append(ri)
                    continue
                else:
                    if book_name:
                        anchor = (fc.BOOK_MAP.get(book_name), chapter, last_verse)
                        source, kind, conf = "preceding_state", "insertion_position", "high" if chapter else "medium"
                    if parent_cls & {"class_s4nv"} or meta.get("symbol_meaning"):
                        # etiqueta siguiente en el mismo archivo (uso s4nx)
                        nxt_txt = ""
                        for t2 in list(top.find_next_siblings(True))[:2]:
                            nxt_txt = txt(t2)
                            if nxt_txt:
                                break
                        meaning = nxt_txt[:80] or meta.get("symbol_meaning")
                rows.append(self.occ_row(iid, vid, fname, idx, img, asset_by_path, anchor, source, kind, conf, meaning, None))
            # aplicar heading del top (despues de emitir sus imgs)
            top_id = top.get("id", "")
            cls = set(top.get("class", []))
            new_state = None
            if top_id in anchor_map:
                info = anchor_map[top_id]
                book_name, chapter, last_verse = info["book"], info["chapter"], None
                new_state = (fc.BOOK_MAP.get(book_name), chapter, None)
            elif cls & {"class_s7c", "class_s4pb", "class_s2h1"}:
                parsed = fc.parse_ref_prefix(top.get_text(strip=True))
                if parsed:
                    bn, chn, vn = parsed
                    book_name, chapter = bn, chn
                    last_verse = (vn - 1) if vn else None
                    new_state = (fc.BOOK_MAP.get(bn), chn, vn)
            if new_state and pending:
                resolve_pending(new_state)
            if cls & fc.VERSE_CLASSES:
                for sp in top.find_all("span"):
                    if set(sp.get("class", [])) & fc.VERSE_NUM_CLASSES:
                        try:
                            last_verse = int(sp.get_text(strip=True))
                        except ValueError:
                            pass
        # archivos no-spine: occurrences sin ancla
        for name in z.namelist():
            if not name.lower().endswith(".xhtml") or posixpath.basename(name) in spine_set:
                continue
            rawb = z.read(name)
            if b"<img" not in rawb.lower():
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            base_dir = posixpath.dirname(name)
            for idx, img in enumerate(soup.find_all("img")):
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                if iid is None:
                    continue
                rows.append(self.occ_row(iid, vid, name, idx, img, asset_by_path))
        return rows

    # ------------------------------------------------------------------ RVR
    def walk_rvr(self, z, vid, asset_by_path, asset_meta):
        rows = []
        sb_re = re.compile(r"^(sbws|sba|sbc|sbmap|sbbt)-(\d{2})(\d{3})(\d{3})-")
        for name in z.namelist():
            if not name.lower().endswith((".xhtml", ".html")):
                continue
            rawb = z.read(name)
            if b"<img" not in rawb.lower():
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            base_dir = posixpath.dirname(name)
            figh_text = ""
            figh = soup.find("p", class_="figh")
            if figh is not None:
                figh_text = txt(figh)
            for idx, img in enumerate(soup.find_all("img")):
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                if iid is None:
                    self.missing += 1
                    continue
                meta = asset_meta.get(iid, {})
                anchor, source, kind, conf, link, caption = (None, None, None), "none", None, None, None, caption_owner(img)
                heading = None
                if meta.get("icon_kind") != "ornament_rule":
                    anc = img.find_parent("div")
                    while anc is not None:
                        m = sb_re.match(anc.get("id", "") or "")
                        if m:
                            anchor = (BOOK_NUM_USFM.get(int(m.group(2))), int(m.group(3)), int(m.group(4)))
                            source, kind, conf = "sidebar_div_id", "insertion_position", "high"
                            link = anc.get("id", "")
                            h = anc.find("p", class_=re.compile(r"sbh|sbt"))
                            heading = txt(h) if h is not None else None
                            break
                        anc = anc.parent
                if source == "none" and meta.get("icon_kind") != "ornament_rule":
                    for el in img.find_all_previous(["p", "span", "a"]):
                        m = re.match(r"^(?:com|v)(\d{2})(\d{3})(\d{3})$", el.get("id", "") or "")
                        if m:
                            anchor = (BOOK_NUM_USFM.get(int(m.group(1))), int(m.group(2)), int(m.group(3)))
                            source, kind, conf = "preceding_ref_id", "insertion_position", "medium"
                            break
                if source == "none" and caption:
                    ref = first_citation(caption, vid)
                    if ref and ref[0]:
                        anchor, source, kind, conf = ref, "caption_citation", "subject", "medium"
                if source == "none" and figh_text:
                    ref = first_citation(figh_text, vid)
                    if ref and ref[0]:
                        anchor, source, kind, conf = ref, "appendix_title", "subject", "medium"
                        heading = figh_text
                rows.append(self.occ_row(iid, vid, name, idx, img, asset_by_path, anchor, source, kind, conf, None, link, caption=caption, heading=heading))
        return rows

    # ------------------------------------------------------------------ generic
    def walk_generic(self, z, vid, asset_by_path, asset_meta):
        rows = []
        for name in z.namelist():
            if not name.lower().endswith((".html", ".xhtml")):
                continue
            rawb = z.read(name)
            if b"<img" not in rawb.lower():
                continue
            soup = self.parse(rawb.decode("utf-8", errors="replace"))
            base_dir = posixpath.dirname(name)
            for idx, img in enumerate(soup.find_all("img")):
                iid = self.resolve(asset_by_path, base_dir, img.get("src", ""))
                if iid is None:
                    self.missing += 1
                    continue
                heading = None if vid == "REESE" else real_heading_before(img)
                rows.append(self.occ_row(iid, vid, name, idx, img, asset_by_path, heading=heading))
        return rows

    # ------------------------------------------------------------- classification
    def classify_assets(self):
        def upd(iid, role=None, icon_kind=None, meaning=None, msource=None, policy=None):
            sets, vals = [], []
            if role:
                sets.append("role=?"); vals.append(role)
            if icon_kind:
                sets.append("icon_kind=?"); vals.append(icon_kind)
            if meaning is not None:
                sets.append("symbol_meaning=?"); vals.append(meaning)
            if msource:
                sets.append("meaning_source=?"); vals.append(msource)
            if policy:
                sets.append("search_policy=?"); vals.append(policy)
            if sets:
                self.c.execute(f"UPDATE images SET {','.join(sets)} WHERE id=?", (*vals, iid))

        for iid, vid, spath, w, h in self.c.execute("SELECT id, version_id, source_path, width, height FROM images").fetchall():
            base = posixpath.basename(spath or "")
            low = base.lower()
            if vid == "BEP":
                m = re.search(r"BEP-iconos-0(\d)", base)
                if m:
                    upd(iid, "icon", "note_type_marker", BEP_ICON_MEANING.get(int(m.group(1))), "readme_csv", "index_symbolic")
                elif "filigrana" in low:
                    upd(iid, None, "series_watermark", None, "filename", "exclude")
            elif vid == "NVI-EST":
                if base == "00009.jpeg":
                    upd(iid, "icon", "xref_type_marker", "arqueologia", "epub_legend", "index_symbolic")
                elif base == "00010.jpeg":
                    upd(iid, "icon", "xref_type_marker", "aplicacion_personal", "epub_legend", "index_symbolic")
                elif base == "00011.jpeg":
                    upd(iid, "icon", "xref_type_marker", "personaje", "epub_legend", "index_symbolic")
                elif base == "00025.jpeg":
                    upd(iid, "ornament", "ornament_rule", None, "filename", "exclude")
                elif w == 900 and h == 160:
                    upd(iid, None, "section_banner", None, "heuristic_size", "exclude")
            elif vid == "NTV-EST":
                if base == "00017.jpeg":
                    upd(iid, None, "profile_header", None, "epub_alt", "index_occurrence")
            elif vid == "NBLA-CRONO":
                m = re.match(r"image_rsrc3M(.+)\.jpg$", base)
                code = m.group(1).upper() if m else None
                if code == "51":
                    upd(iid, "ornament", "ornament_rule", None, "filename", "exclude")
                elif code in NBLA_TOPIC_ICONS:
                    meaning, _label = NBLA_TOPIC_ICONS[code]
                    policy = "index_occurrence" if code == "5A" else "index_symbolic"
                    upd(iid, "icon", "sidebar_category_header", meaning, "epub_following_label", policy)
            elif vid == "RVR-EST":
                if "hcp-rule" in low:
                    upd(iid, "ornament", "ornament_rule", None, "filename", "exclude")
                elif "logo" in low:
                    upd(iid, None, "logo", None, "filename", "exclude")
            if "logo" in low and vid in ("BEE", "NVI-EST", "NBLA-CRONO"):
                upd(iid, None, "logo", None, "filename", "exclude")
        self.c.commit()

    # ------------------------------------------------------------------ FTS
    def build_fts(self):
        self.c.execute("DROP TABLE IF EXISTS images_fts")
        self.c.execute("""CREATE VIRTUAL TABLE images_fts USING fts5(
            title_text, alt_text, figcaption_text, ocr_text, context_text,
            image_id UNINDEXED, version_id UNINDEXED, role UNINDEXED, rel_path UNINDEXED, anchor_refs UNINDEXED,
            tokenize='porter unicode61 remove_diacritics 2')""")
        excluded_kinds = {"note_type_marker", "xref_type_marker", "sidebar_category_header",
                          "ornament_rule", "logo", "series_watermark", "section_banner", "profile_header"}
        docs = 0
        for (iid, vid, role, rel, policy, ikind, nocc, spath) in self.c.execute(
                "SELECT id, version_id, role, rel_path, search_policy, icon_kind, occurrence_count, source_path FROM images").fetchall():
            if policy == "exclude" or ikind in excluded_kinds or role in ("icon", "ornament"):
                continue
            occs = self.c.execute(
                "SELECT alt_text, figcaption_text, heading_before, context_before, snippet_after, anchor_book, anchor_chapter, anchor_verse FROM image_occurrences WHERE image_id=?",
                (iid,)).fetchall()
            headings = [clean(o[2]) for o in occs if o[2]]
            map_title = next((h for h in headings if re.match(r"mapa\s*\d+", fold(h))), None)
            alts = [clean(o[0]) for o in occs if o[0] and fold(o[0]) not in ("image", "images") and not fold(o[0]).startswith("logotipo")]
            alts_distinct = list(dict.fromkeys(alts))
            figs = list(dict.fromkeys(clean(o[1]) for o in occs if o[1]))
            title = map_title or (alts_distinct[0] if alts_distinct else "")
            if not title and figs:
                title = re.split(r"(?<=[.!?])\s+", figs[0])[0][:120]
            context = ""
            if nocc <= 2 and vid != "REESE":
                parts = []
                for o in occs:
                    parts.append(" ".join(x for x in (o[2], o[3], o[4]) if x))
                context = clean(" ".join(dict.fromkeys(parts)))[:1000]
            anchors = []
            for o in occs:
                if o[5]:
                    s = f"{o[5]} {o[6] or ''}:{o[7] or ''}".strip()
                    if s not in anchors:
                        anchors.append(s)
            self.c.execute("INSERT INTO images_fts VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (title, " ".join(alts_distinct), " ".join(figs)[:600], "", context,
                            iid, vid, role, rel, "; ".join(anchors[:8])))
            docs += 1
            # backfill title + credit
            credit = None
            for f in figs:
                m = re.findall(r"(©[^\n]{0,70}|Foto de [^\n]{0,60})", f)
                if m:
                    credit = m[-1].strip(" .")
            if title or credit:
                self.c.execute("UPDATE images SET title=?, credit=COALESCE(?, credit) WHERE id=?", (title or None, credit, iid))
        self.c.commit()
        print(f"images_fts: {docs} docs")
        for q in ("mapa viajes Abraham", "torre de Babel", "templo Jerusalén", "viaje misionero Pablo"):
            try:
                hits = self.c.execute(
                    "SELECT i.version_id, f.title_text, i.rel_path FROM images_fts f JOIN images i ON i.id=f.image_id "
                    "WHERE images_fts MATCH ? ORDER BY bm25(images_fts, 10.0, 8.0, 6.0, 2.0, 1.0) LIMIT 3", (q,)).fetchall()
                print(f"  smoke '{q}': {[(h[0], (h[1] or '')[:40]) for h in hits]}")
            except sqlite3.OperationalError as e:
                print(f"  smoke '{q}': FAIL {e}")


def refs_safe(d):
    return d.keys()


def ensure_columns(conn, table, cols):
    existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for name, typ in cols:
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(open(os.path.join(ROOT, "procesado", "schema.sql"), encoding="utf-8").read())
    ensure_columns(conn, "images", [("icon_kind", "TEXT"), ("symbol_meaning", "TEXT"), ("meaning_source", "TEXT"),
                                     ("search_policy", "TEXT NOT NULL DEFAULT 'index'"), ("ocr_text", "TEXT")])
    ensure_columns(conn, "image_occurrences", [("occ_index_in_file", "INTEGER"), ("anchor_source", "TEXT"),
                                                 ("anchor_kind", "TEXT"), ("anchor_confidence", "TEXT"),
                                                 ("occurrence_meaning", "TEXT"), ("article_link", "TEXT"), ("context_before", "TEXT")])
    conn.commit()
    for (bk, ch, mx) in conn.execute("SELECT book_usfm, chapter, MAX(verse_end) FROM verses GROUP BY book_usfm, chapter"):
        VERSE_MAX[(bk, ch)] = mx
    conn.execute("DELETE FROM image_occurrences")
    conn.execute("DELETE FROM images")
    conn.commit()
    cat = Catalog(conn)
    os.makedirs(IMG_ROOT, exist_ok=True)
    walkers = {"NVI-EST": Catalog.walk_nvi, "NTV-EST": Catalog.walk_ntv, "BEE": Catalog.walk_bee,
               "BEP": Catalog.walk_bep, "NBLA-CRONO": Catalog.walk_crono, "RVR-EST": Catalog.walk_rvr}
    epubs = sorted(f for f in os.listdir(BIBLIAS) if f.lower().endswith(".epub"))
    for epub_name in epubs:
        vid = version_for(epub_name)
        print(f"{vid} <- {epub_name[:64]}")
        with zipfile.ZipFile(os.path.join(BIBLIAS, epub_name)) as z:
            by_path = cat.ingest_assets(z, vid)
            conn.commit()
            cat.classify_assets()  # los walkers consultan icon_kind/symbol_meaning en meta
            meta = {r[0]: {"icon_kind": r[1], "symbol_meaning": r[2]}
                    for r in conn.execute("SELECT id, icon_kind, symbol_meaning FROM images WHERE version_id=?", (vid,))}
            fn = walkers.get(vid, Catalog.walk_generic)
            rows = fn(cat, z, vid, by_path, meta)
            cols = ("image_id,version_id,xhtml_path,occ_index_in_file,alt_text,figcaption_text,"
                    "heading_before,context_before,snippet_after,anchor_book,anchor_chapter,anchor_verse,"
                    "anchor_source,anchor_kind,anchor_confidence,occurrence_meaning,article_link")
            conn.executemany(f"INSERT INTO image_occurrences({cols}) VALUES ({','.join('?'*17)})", rows)
            conn.commit()
            print(f"  occurrences={len(rows)}")
    cat.classify_assets()
    # meta de iconos (symbol_meaning) no estaba disponible durante los walkers:
    # se corrige occurrence_meaning para iconos por asset ya clasificado
    conn.execute("""UPDATE image_occurrences SET occurrence_meaning = (SELECT symbol_meaning FROM images WHERE images.id=image_occurrences.image_id)
                    WHERE occurrence_meaning IS NULL AND image_id IN (SELECT id FROM images WHERE symbol_meaning IS NOT NULL)""")
    conn.commit()
    conn.execute("UPDATE images SET occurrence_count = (SELECT COUNT(*) FROM image_occurrences o WHERE o.image_id = images.id)")
    conn.commit()
    cat.build_fts()
    print("missing_src:", cat.missing)
    print("images:", conn.execute("SELECT COUNT(*) FROM images").fetchone()[0],
          "occ:", conn.execute("SELECT COUNT(*) FROM image_occurrences").fetchone()[0])
    print("anchored by source:", conn.execute(
        "SELECT anchor_source, COUNT(*) FROM image_occurrences GROUP BY anchor_source ORDER BY 2 DESC").fetchall())
    print("icon_kind:", conn.execute("SELECT icon_kind, COUNT(*) FROM images GROUP BY icon_kind").fetchall())
    print("search_policy:", conn.execute("SELECT search_policy, COUNT(*) FROM images GROUP BY search_policy").fetchall())
    conn.close()
    print("OK catalog_images v2")


if __name__ == "__main__":
    main()
