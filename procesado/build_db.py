#!/usr/bin/env python3
"""Construye procesado/librero.db (canonica, SQLite) desde todas las fuentes en Biblias/.

Fuentes:
- Generales: Biblias/bible-data-es-spa-main.zip (12 JSON) -> tabla verses/headings/red_words
- Griegos Mateo: Biblias/46-MATgrc*.json (verses + titles + footnotes de grctcgnt)
- Estudio CSV: NVI-EST, NTV-EST, BEE (originales normalizados) + BEP y NBLA-CRONO (fixed/)
- Articulos JSON: procesado/fixed/{BEP,NVI-EST,NTV-EST,BEE}_articles.json (+ anchors BEP)
- Cross-refs: citas parseadas de notas/intros/articulos (validado vs canon) + OpenBible CC BY
Salida: procesado/librero.db + procesado/fixed/conflicts.json. No modifica fuentes.
"""
import csv
import json
import os
import re
import sqlite3
import sys
import zipfile
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from citations import fold, parse_citations  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "procesado", "librero.db")
SCHEMA = os.path.join(ROOT, "procesado", "schema.sql")
CANON = json.load(open(os.path.join(ROOT, "procesado", "canon_books.json"), encoding="utf-8"))
FIXED = os.path.join(ROOT, "procesado", "fixed")

BOOK_ORDER = ["GEN","EXO","LEV","NUM","DEU","JOS","JDG","RUT","1SA","2SA","1KI","2KI","1CH","2CH","EZR","NEH","EST","JOB","PSA","PRO","ECC","SNG","ISA","JER","LAM","EZK","DAN","HOS","JOL","AMO","OBA","JON","MIC","NAM","HAB","ZEP","HAG","ZEC","MAL","MAT","MRK","LUK","JHN","ACT","ROM","1CO","2CO","GAL","EPH","PHP","COL","1TH","2TH","1TI","2TI","TIT","PHM","HEB","JAS","1PE","2PE","1JN","2JN","3JN","JUD","REV"]
SINGLE_CHAPTER = {b for b, v in CANON.items() if v["chapters"] == 1}

# --- oraculo de validacion: maximo verso por (libro, capitulo) desde NBLA general ---
VERSE_MAX = {}
with open(os.path.join(ROOT, "Biblias", "Biblias-Generales", "NBLA_vid_103.csv"), encoding="utf-8-sig") as fh:
    for r in csv.DictReader(fh):
        if r["item_type"] == "verse" and r["verse_numbers"].isdigit():
            k = (r["book_usfm"], int(r["chapter_usfm"].split(".")[-1]))
            VERSE_MAX[k] = max(VERSE_MAX.get(k, 0), int(r["verse_numbers"]))


def clean_ws(t):
    return re.sub(r"\s+", " ", t or "").strip()


def clean_punct(t):
    t = re.sub(r"\s+([.,;:!?])", r"\1", t or "")
    t = re.sub(r"\(\s+", "(", t)
    t = re.sub(r"\s+\)", ")", t)
    return t.strip()


def clean_text(t):
    return clean_punct(clean_ws(t))


def chapter_of(chapter_usfm, book):
    m = re.search(r"(\d+)$", chapter_usfm or "")
    if m:
        return int(m.group(1))
    return 1 if book in SINGLE_CHAPTER else None


def parse_verses(s):
    s = (s or "").strip()
    if not s:
        return None
    parts = [p for p in re.split(r"[,\u2013-]", s) if p.strip().isdigit()]
    if not parts or len(parts) != len(re.split(r"[,\u2013-]", s)):
        return None
    nums = [int(p) for p in parts]
    return min(nums), max(nums)


def norm_title(t):
    return re.sub(r"[^a-z0-9 ]", "", fold(t or "")).strip()


# ---------------------------------------------------------------- stemming ES ligero
STEM_SUFFIXES = ["amientos", "amiento", "aciones", "acion", "adores", "adoras", "adora", "ador",
                 "idades", "idad", "ancia", "encias", "encia", "imiento", "miento", "able", "ible",
                 "antes", "ando", "iendo", "aron", "aban", "ados", "adas", "ado", "ada", "idos", "idas",
                 "ido", "ida", "aba", "ais", "eis", "or", "ora", "ores", "ar", "er", "ir",
                 "as", "os", "es", "a", "o", "e", "s"]


def stem_es(w):
    w = fold(w)
    if len(w) <= 3:
        return w
    for suf in STEM_SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 2:  # >=2: raices cortas (am-or, am-ar, am-ando)
            w = w[: -len(suf)]
            break
    if len(w) > 3 and w[-1] in "aeo":
        w = w[:-1]
    return w


TOPIC_TERMS = {
    "amor": ["amor", "ama", "amó", "amado", "amar", "agape", "caridad", "amados", "amando", "améis", "amará", "bienaventurado"],
    "fe": ["fe", "creer", "cree", "creyó", "creyentes", "confíar", "confianza", "fidelidad", "fiel"],
    "esperanza": ["esperanza", "esperar", "espera", "promesa", "prometió", "confianza"],
    "gracia": ["gracia", "gracias", "favor", "misericordia", "bondad", "benignidad", "don"],
    "salvacion": ["salvacion", "salvar", "salva", "salvó", "redencion", "redit", "rescate", "vida eterna"],
    "pecado": ["pecado", "pecados", "pecar", "pecó", "pecador", "maldad", "iniquidad", "transgresion"],
    "arrepentimiento": ["arrepentimiento", "arrepentir", "arrepentió", "convertios", "volverse", "confesar"],
    "perdon": ["perdon", "perdonar", "perdonó", "perdonados", "misericordia", "olvidar"],
    "oracion": ["oracion", "orar", "oró", "ruega", "suplica", "invoca", "clama", "bendecid"],
    "consuelo": ["consuelo", "consolar", "consolador", "confortar", "paz", "descanso", "refugio"],
    "sufrimiento": ["sufrimiento", "sufrir", "dolor", "afliccion", "sufr", "prueba", "tribulacion", "lagrimas"],
    "muerte": ["muerte", "morir", "murió", "sepultura", "polvo", "aqui", "vida eterna", "resurreccion"],
    "resurreccion": ["resurreccion", "resucito", "resucitado", "levantó de los muertos", "despertar"],
    "santidad": ["santidad", "santo", "santos", "santificado", "puro", "pureza", "consagrado"],
    "adoracion": ["adoracion", "adorar", "adoró", "alabanza", "alabad", "gloria", "cantad", "temor"],
    "temor de dios": ["temor", "temer", "teme", "reverencia", "temor de Jehova"],
    "humildad": ["humildad", "humilde", "humill", "mansedumbre", "sencillo"],
    "orgullo": ["orgullo", "soberbia", "soberbio", "altivez", "engreido"],
    "sabiduria": ["sabiduria", "sabio", "entendimiento", "discernimiento", "conocimiento", "prudencia"],
    "justicia": ["justicia", "justo", "justificar", "derecho", "imparcialidad"],
    "misericordia": ["misericordia", "misericordioso", "clemencia", "bondad", "compasion"],
    "familia": ["familia", "padre", "madre", "hijos", "hogar", "casa", "hermanos"],
    "matrimonio": ["matrimonio", "esposo", "esposa", "esposos", "casamiento", "union", "una sola carne"],
    "dinero": ["dinero", "riqueza", "rico", "tesoro", "oro", "plata", "codicia", "avaricia", "bienes"],
    "trabajo": ["trabajo", "trabajad", "esfuerzo", "obra", "labrar", "diligencia"],
    "tentacion": ["tentacion", "tentar", "tentó", "engano", "satanas", "diablo", "prueba"],
    "espiritu santo": ["espiritu", "espiritu santo", "consolador", "paracletos", "don del espiritu"],
}


class Builder:
    def __init__(self, conn):
        self.c = conn
        self.conflicts = []
        self.seen_verses = set()
        self.seen_chapter_headings = set()
        self.verses_fts = []
        self.notes_fts = []
        self.articles_fts = []
        self.citation_sources = []  # (vid, book, chapter, verse, text, kind)
        self.stats = Counter()

    # -- low-level inserts -------------------------------------------------
    def add_version(self, vid, abbr, title, lang, kind, testament, desc):
        self.c.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?,?,?,?,?)",
                       (vid, abbr, title, lang, kind, testament, desc))

    def add_verse(self, vid, book, ch, vs, ve, text, red_words=None):
        key = (vid, book, ch, vs)
        if key in self.seen_verses:
            self.conflicts.append({"version": vid, "book": book, "chapter": ch, "verse": vs, "reason": "dup_key", "text": text[:120]})
            self.stats["verse_dup_dropped"] += 1
            return False
        self.seen_verses.add(key)
        self.c.execute("INSERT INTO verses(version_id,book_usfm,chapter,verse_start,verse_end,text,red_words) VALUES (?,?,?,?,?,?,?)",
                       (vid, book, ch, vs, ve, text, red_words))
        self.verses_fts.append((text, vid, book, ch, vs))
        return True

    def add_heading(self, vid, book, ch, verse_after, level, kind, text):
        self.c.execute("INSERT INTO headings(version_id,book_usfm,chapter,verse_after,level,kind,text,seq) VALUES (?,?,?,?,?,?,?,0)",
                       (vid, book, ch, verse_after, level, kind, clean_text(text)))

    def add_note(self, vid, book, ch, vs, ve, raw, ntype, body):
        cur = self.c.execute("INSERT INTO notes(version_id,book_usfm,chapter,verse_start,verse_end,raw_code,note_type,body,seq) VALUES (?,?,?,?,?,?,?,?,0)",
                             (vid, book, ch, vs, ve, raw, ntype, body))
        self.notes_fts.append((body, vid, book, ch, vs, ntype))
        return cur.lastrowid

    def add_article(self, vid, title, author, body, kind, anchor_book, anchor_ch, anchor_v, desc=""):
        cur = self.c.execute("INSERT INTO articles(version_id,title,author,body,kind,anchor_book,anchor_chapter,anchor_verse,source_desc) VALUES (?,?,?,?,?,?,?,?,?)",
                             (vid, clean_text(title), author, body, kind, anchor_book, anchor_ch, anchor_v, desc))
        self.articles_fts.append((clean_text(title), body or "", vid, anchor_book, anchor_ch))
        return cur.lastrowid

    # -- fuentes -----------------------------------------------------------
    def ingest_general_json(self, data, vid):
        abbr = data.get("local_abbreviation", vid)
        self.add_version(vid, abbr, data.get("local_title", abbr), "es", "general", "both",
                         f"bible-data-es-spa vid={data.get('version_id')}")
        for book in data["books"]:
            busfm = book["book_usfm"]
            if busfm not in CANON:  # deuterocanonicos (DHH): fuera del canon de 66, se excluyen y se cuentan
                self.stats[f"deuterocanon_skip:{vid}"] += sum(1 for chp in book["chapters"] for it in chp["items"] if it["type"] == "verse")
                continue
            for chapter in book["chapters"]:
                tail = chapter["chapter_usfm"].split(".")[-1]
                m_tail = re.match(r"(\d+)", tail)  # '42', '42_1' (DHH), '1'...; 'INTRO1' no matchea
                if not m_tail:  # pseudo-capitulos INTRO de TLA/DHH: solo headings
                    self.stats[f"intro_chapter_skip:{vid}"] += 1
                    for item in chapter["items"]:
                        if item["type"] != "verse":
                            self.add_heading(vid, busfm, None, None, 1, "chapter_intro", "\n".join(item["lines"]))
                    continue
                ch_num = int(m_tail.group(1))
                for item in chapter["items"]:
                    itype = item["type"]
                    if itype == "verse":
                        if not item["verse_numbers"]:
                            self.stats[f"verse_empty_numbers:{vid}"] += 1
                            continue
                        nums = item["verse_numbers"]
                        text = clean_punct("\n".join(clean_ws(ln) for ln in item["lines"])).strip()
                        red = None
                        segs = []
                        for rlw_line in item.get("rlw_lines") or []:
                            for seg in rlw_line:
                                if seg.get("rl"):
                                    segs.append(seg.get("text", ""))
                        if segs:
                            red = clean_text(" ".join(segs))
                        if self.add_verse(vid, busfm, ch_num, min(nums), max(nums), text, red):
                            self.stats["verses"] += 1
                    else:
                        kind = {"heading1": "heading", "heading2": "heading", "label": "label",
                                "section1": "section", "section2": "section"}.get(itype, "heading")
                        level = 2 if itype in ("heading2", "section2") else 1
                        self.add_heading(vid, busfm, ch_num, None, level, kind, "\n".join(item["lines"]))

    def ingest_greek_json(self, path, vid, abbr, title):
        d = json.load(open(path, encoding="utf-8"))
        self.add_version(vid, abbr, title, "grc", "original", "NT", str(path))
        tag_re = re.compile(r"<[^>]+>")
        for v in d.get("verses", []):
            text = clean_text(tag_re.sub(" ", v["text"]))
            try:
                ch, vn = int(v["chapter"]), int(v["verse_number"])
            except (KeyError, ValueError):
                continue
            if self.add_verse(vid, "MAT", ch, vn, vn, text):
                self.stats["verses"] += 1
        for t in d.get("titles", []):
            try:
                ch = int(t["chapter"]); va = int(t.get("last_verse") or 0) or None
            except (KeyError, ValueError):
                continue
            self.add_heading(vid, "MAT", ch, va, 1, "heading", t.get("content", ""))
        for fn in d.get("footnotes", []):
            try:
                ch, vn = int(fn["references_chapter"]), int(fn["references_verse"])
            except (KeyError, ValueError):
                continue
            body = clean_punct(fn.get("text", ""))
            if body:
                self.add_note(vid, "MAT", ch, vn, vn, "F01", "textual_variant", body)

    def ingest_study_csv(self, cfg, bee_trunc):
        vid = cfg["vid"]
        self.add_version(vid, cfg["abbr"], cfg["title"], "es", "study", "both", cfg["path"])
        type_map = cfg["note_types"]
        skip_codes = cfg.get("skip_note_codes", set())
        title_anchors = {}
        with open(cfg["path"], encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                itype = row["item_type"]
                book = row["book_usfm"]
                ch = chapter_of(row["chapter_usfm"], book)
                if itype == "verse":
                    if ch is None:
                        self.conflicts.append({"version": vid, "book": book, "chapter": row["chapter_usfm"], "verse": row["verse_numbers"], "reason": "no_chapter", "text": row["text"][:80]})
                        self.stats["verse_no_chapter"] += 1
                        continue
                    pv = parse_verses(row["verse_numbers"])
                    if pv is None:
                        self.conflicts.append({"version": vid, "book": book, "chapter": ch, "verse": row["verse_numbers"], "reason": "bad_verse_numbers", "text": row["text"][:80]})
                        self.stats["verse_bad_numbers"] += 1
                        continue
                    text = clean_text(row["text"])
                    trunc_title = bee_trunc.get((book, ch, pv[0]))
                    if trunc_title and trunc_title in text:
                        text = text[: text.index(trunc_title)].strip()
                        self.stats["bee_sidebar_truncated"] += 1
                    if not self.add_verse(vid, book, ch, pv[0], pv[1], text):
                        continue
                    self.stats["verses"] += 1
                    # notas separadas por fila
                    for part in (row.get("rlw_text") or "").split(" | "):
                        if not part.strip():
                            continue
                        m = re.match(r"\[([A-Z]+\d+)\]\s*(.*)", part, re.S)
                        raw, body = (m.group(1), m.group(2)) if m else (None, part)
                        if raw in skip_codes:
                            self.stats["notes_diverted_articles"] += 1
                            continue
                        body = clean_text(body)
                        if not body:
                            continue
                        self.add_note(vid, book, ch, pv[0], pv[1], raw, type_map.get(raw or "", "comment"), body)
                        self.citation_sources.append((vid, book, ch, pv[0], body, "note"))
                        self.stats["notes"] += 1
                elif itype == "chapter_heading":
                    if ch is None:
                        continue
                    key = (vid, book, ch)
                    if key not in self.seen_chapter_headings:
                        self.seen_chapter_headings.add(key)
                        self.add_heading(vid, book, ch, None, 1, "chapter_heading", row["text"])
                elif itype in ("heading1", "heading2"):
                    self.add_heading(vid, book, ch, None, 1 if itype == "heading1" else 2, itype.replace("heading", "heading"), row["text"])
                elif itype == "article_ref":
                    self._handle_article_ref(cfg, row, book, ch, title_anchors)
        return title_anchors

    def _handle_article_ref(self, cfg, row, book, ch, title_anchors):
        vid = cfg["vid"]
        mode = cfg["article_mode"]
        raw_title = (row["text"] or "").strip()
        if mode == "intro":  # BEE: en realidad intros de capitulo/pericopa

            if ch is not None:
                self.add_heading(vid, book, ch, None, 1, "chapter_intro", raw_title)
                self.citation_sources.append((vid, book, ch, 1, clean_text(raw_title), "chapter_intro"))
            return
        if mode == "inline":  # Cronologica: "Titulo\n\nCuerpo"
            parts = raw_title.split("\n\n", 1)
            title = clean_ws(parts[0])
            body = clean_punct(clean_ws(parts[1])) if len(parts) > 1 else None
            kind = "timeline" if title.lower().startswith("cápsula") else "article"
            vm = re.search(r"(\d+)\s*$", row.get("verse_numbers") or "")
            anchor_v = int(vm.group(1)) if vm else None
            aid = self.add_article(vid, title, None, body, kind, book, ch, anchor_v, "cronologica:inline")
            if ch:
                self.c.execute("INSERT OR IGNORE INTO article_refs VALUES (?,?,?,?,?,?)",
                               (aid, vid, book, ch, anchor_v, anchor_v))
            self.citation_sources.append((vid, book, ch or 1, anchor_v or 1, (title + " " + (body or "")), "article"))
            self.stats["articles"] += 1
            return
        # modos title/sidecar: solo registrar el ancla; el cuerpo viene del extractor JSON
        title = raw_title
        title = re.sub(r"^Artículo:\s*", "", title)
        title = re.sub(r"^Ver Artículo:\s*", "", title)
        title = re.sub(r",?\s*pág\.?\s*\d+\s*$", "", title)
        title = title.replace("\uf0ae", "").strip()
        vm = re.search(r"(\d+)\s*$", row.get("verse_numbers") or "")
        title_anchors[norm_title(title)] = (book, ch, int(vm.group(1)) if vm else None)

    def ingest_articles_json(self, vid, path, title_anchors=None, anchors_sidecar=None, by_file=None):
        if not os.path.exists(path):
            print(f"  [warn] falta {path}")
            return
        records = json.load(open(path, encoding="utf-8"))
        for rec in records:
            aid = self.add_article(vid, rec["title"], rec.get("author"), rec.get("body"), rec.get("kind", "article"),
                                   rec.get("anchor_book"), rec.get("anchor_chapter"), rec.get("anchor_verse"),
                                   rec.get("source_file", ""))
            self.stats["articles"] += 1
            anchors = []
            if rec.get("anchor_book") and rec.get("anchor_chapter"):
                anchors.append((rec["anchor_book"], rec["anchor_chapter"], rec.get("anchor_verse")))
            ta = title_anchors.get(norm_title(rec["title"])) if title_anchors else None
            if ta and ta[0] and ta[1]:
                anchors.append(ta)
            if anchors_sidecar:
                for a in anchors_sidecar.get(rec.get("source_file") or rec.get("file"), []):
                    anchors.append(a)
            if by_file and rec.get("file") in by_file:
                anchors.extend(by_file[rec["file"]])
            for (bk, ch, vv) in anchors:
                if bk and ch:
                    self.c.execute("INSERT OR IGNORE INTO article_refs VALUES (?,?,?,?,?,?)",
                                   (aid, vid, bk, ch, vv, vv))
            # citas dentro del cuerpo/titulo -> cross_refs (ancla = primer ancla o ref del titulo)
            host = anchors[0] if anchors else (None, None, None)
            text_all = (rec["title"] + " " + (rec.get("body") or ""))
            if host[0]:
                self.citation_sources.append((vid, host[0], host[1], host[2] or 1, text_all, "article"))
            elif rec.get("ref_text"):
                # sin ancla de libro: el primer ref del propio ref_text actua de ancla
                refs = parse_citations(rec["ref_text"], vid)
                if refs:
                    r0 = refs[0]
                    self.citation_sources.append((vid, r0["book"], r0["chapter"], r0["verse_start"] or 1, text_all, "article"))
            elif rec.get("ref_text"):
                pass


def validate_and_resolve(ref):
    book, ch, vs, ch2, ve = ref["book"], ref["chapter"], ref["verse_start"], ref["chapter_end"], ref["verse_end"]
    if book not in CANON or not (1 <= ch <= CANON[book]["chapters"]):
        return None
    ch_end = ch2 or ch
    if not (1 <= ch_end <= CANON[book]["chapters"]) or ch_end < ch:
        return None
    max_start = VERSE_MAX.get((book, ch), 0)
    max_end = VERSE_MAX.get((book, ch_end), 0)
    if vs is not None and max_start and vs > max_start + 2:
        return None
    if ve is not None and max_end and ve > max_end + 2:
        return None
    vs_r = vs or 1
    ve_r = ve or max_end or vs_r
    return book, ch, ch_end, vs_r, ve_r


EN2USFM = {"Gen": "GEN","Exod": "EXO","Lev": "LEV","Num": "NUM","Deut": "DEU","Josh": "JOS","Judg": "JDG","Ruth": "RUT","1Sam": "1SA","2Sam": "2SA","1Kgs": "1KI","2Kgs": "2KI","1Chr": "1CH","2Chr": "2CH","Ezra": "EZR","Neh": "NEH","Esth": "EST","Job": "JOB","Ps": "PSA","Prov": "PRO","Eccl": "ECC","Song": "SNG","Isa": "ISA","Jer": "JER","Lam": "LAM","Ezek": "EZK","Dan": "DAN","Hos": "HOS","Joel": "JOL","Obad": "OBA","Jon": "JON","Mic": "MIC","Nah": "NAM","Hab": "HAB","Zeph": "ZEP","Hag": "HAG","Zech": "ZEC","Mal": "MAL","Matt": "MAT","Mark": "MRK","Luke": "LUK","John": "JHN","Acts": "ACT","Rom": "ROM","1Cor": "1CO","2Cor": "2CO","Gal": "GAL","Eph": "EPH","Phil": "PHP","Col": "COL","1Thess": "1TH","2Thess": "2TH","1Tim": "1TI","2Tim": "2TI","Titus": "TIT","Phlm": "PHM","Heb": "HEB","Jas": "JAS","1Pet": "1PE","2Pet": "2PE","1John": "1JN","2John": "2JN","3John": "3JN","Jude": "JUD","Rev": "REV"}


def ingest_openbible(b: Builder):
    zpath = os.path.join(FIXED, "cross-references.zip")
    if not os.path.exists(zpath):
        print("  [warn] sin cross-references.zip (OpenBible), se omiten edges externos")
        return
    added = dropped = 0
    with zipfile.ZipFile(zpath) as z:
        name = [n for n in z.namelist() if n.endswith(".txt")][0]
        lines = z.read(name).decode("utf-8", errors="replace").splitlines()[1:]
    edges = set()
    for line in lines:
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        try:
            votes = int(parts[2])
        except ValueError:
            continue
        if votes < 0:
            continue

        def parse_en(s):
            m = re.match(r"^([A-Za-z0-9]+)\.(\d+)\.(\d+)", s.strip())
            if not m or m.group(1) not in EN2USFM:
                return None
            return EN2USFM[m.group(1)], int(m.group(2)), int(m.group(3))

        frm = parse_en(parts[0]); to = parse_en(parts[1])
        if not frm or not to:
            dropped += 1
            continue
        ch_end = None
        book = to[0]
        m2 = re.search(r"-([A-Za-z0-9]+)\.(\d+)\.(\d+)$", parts[1].strip())
        ve = to[2]
        if m2 and m2.group(1) in EN2USFM:
            if EN2USFM[m2.group(1)] != book:
                continue
            if int(m2.group(2)) != to[1]:
                ch_end = int(m2.group(2))
            ve = int(m2.group(3))
        ref = {"book": book, "chapter": to[1], "verse_start": to[2], "chapter_end": ch_end, "verse_end": ve}
        resolved = validate_and_resolve(ref)
        if not resolved or not validate_and_resolve({"book": frm[0], "chapter": frm[1], "verse_start": frm[2], "chapter_end": None, "verse_end": None}):
            dropped += 1
            continue
        edges.add((frm[0], frm[1], frm[2], resolved[0], resolved[1], resolved[2] if resolved[2] != resolved[1] else None, resolved[3], resolved[4]))
    for e in edges:
        b.c.execute("INSERT OR IGNORE INTO cross_refs(from_book,from_chapter,from_verse,to_book,to_chapter,to_chapter_end,to_verse_start,to_verse_end,origin,from_version) VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                    (*e, "OpenBible-CCBY4.0"))
    print(f"  OpenBible: edges={len(edges)} dropped={dropped}")


def build_word_forms(b: Builder):
    counter = Counter()
    word_re = re.compile(r"[a-záéíóúñü]{3,}")
    for sql in ("SELECT text FROM verses", "SELECT body FROM notes", "SELECT COALESCE(body,'') FROM articles"):
        for (t,) in b.c.execute(sql):
            for tok in word_re.findall(fold(t or "")):
                counter[tok] += 1
    pairs = defaultdict(set)
    for tok, freq in counter.items():
        if freq >= 3:
            pairs[stem_es(tok)].add(tok)
    rows = [(stem, form) for stem, forms in pairs.items() for form in forms]
    b.c.executemany("INSERT OR IGNORE INTO word_forms VALUES (?,?)", rows)
    print(f"  word_forms: {len(rows)} pares ({len(pairs)} stems)")


def main():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(open(SCHEMA, encoding="utf-8").read())
    b = Builder(conn)

    for idx, code in enumerate(BOOK_ORDER):
        info = CANON[code]
        conn.execute("INSERT INTO books VALUES (?,?,?,?,?,?)",
                     (code, idx + 1, info["name_es"], None, "AT" if idx < 39 else "NT", info["chapters"]))

    # ---- Generales (zip bible-data-es-spa) ----
    used_abbr = {}
    zip_path = os.path.join(ROOT, "Biblias", "bible-data-es-spa-main.zip")
    with zipfile.ZipFile(zip_path) as z:
        for name in sorted(n for n in z.namelist() if n.endswith(".json")):
            data = json.loads(z.read(name))
            abbr = data.get("local_abbreviation", "UNK")
            if abbr in used_abbr:
                vid = f"{abbr}-{data.get('version_id')}"
            else:
                vid = abbr
                used_abbr[abbr] = vid
            print(f"general: {vid} <- {os.path.basename(name)}")
            b.ingest_general_json(data, vid)
    conn.commit()

    # ---- Griegos Mateo ----
    b.ingest_greek_json(os.path.join(ROOT, "Biblias", "46-MATgrctcgnt.json"), "GRCTCG", "GRCTCG", "Text-Critical Greek NT (Mateo)")
    b.ingest_greek_json(os.path.join(ROOT, "Biblias", "46-MATgrcmt.json"), "GRCMT", "GRCMT", "Greek Majority Text NT (Mateo)")
    print("griegos: GRCTCG, GRCMT")
    conn.commit()

    # ---- Estudio ----
    bee_articles = json.load(open(os.path.join(FIXED, "BEE_articles.json"), encoding="utf-8")) if os.path.exists(os.path.join(FIXED, "BEE_articles.json")) else []
    bee_trunc = {}
    for rec in bee_articles:
        if rec["kind"] == "article" and rec.get("anchor_book"):
            bee_trunc[(rec["anchor_book"], rec["anchor_chapter"], rec["anchor_verse"])] = rec["title"]

    bep_tax = {"C01": "filologica", "C02": "contextual", "C03": "doctrinal", "C04": "devocional",
               "C05": "profetica", "C06": "exegetica", "C07": "teologica"}
    study_cfgs = [
        {"vid": "NVI-EST", "abbr": "NVI-E", "title": "NVI Biblia de Estudio 2022",
         "path": "Biblias/Biblias-Estudio/NVI, Biblia de Estudio/NVI_Biblia_de_Estudio.csv",
         "note_types": {"C01": "comment", "C02": "comment", "F01": "footnote", "E01": "endnote"},
         "skip_note_codes": {"A01"}, "article_mode": "title"},
        {"vid": "NTV-EST", "abbr": "NTV-DV", "title": "Biblia de estudio del diario vivir NTV",
         "path": "Biblias/Biblias-Estudio/Biblia Estudio NTV/ntv_diario_vivir.csv",
         "note_types": {"C01": "comment", "T01": "text_note"}, "article_mode": "title"},
        {"vid": "BEE", "abbr": "BEE", "title": "Biblia de estudio esquematizada",
         "path": "Biblias/Biblias-Estudio/Biblia de Estudio Esquematizada/biblia_estudio_esquematizada.csv",
         "note_types": {"C01": "comment", "C02": "footnote"}, "article_mode": "intro"},
        {"vid": "BEP", "abbr": "BEP", "title": "Biblia de Estudio de Patrística",
         "path": "procesado/fixed/BEP_fixed.csv",
         "note_types": bep_tax, "article_mode": "title"},
        {"vid": "NBLA-CRONO", "abbr": "NBLA-CR", "title": "NBLA Biblia Cronológica de Estudio",
         "path": "procesado/fixed/NBLA-CRONO_fixed.csv",
         "note_types": {"C01": "comment"}, "article_mode": "inline"},
    ]
    title_anchors = {}
    for cfg in study_cfgs:
        cfg["path"] = os.path.join(ROOT, cfg["path"])
        print(f"estudio: {cfg['vid']} <- {os.path.basename(cfg['path'])}")
        title_anchors[cfg["vid"]] = b.ingest_study_csv(cfg, bee_trunc)
        conn.commit()

    # ---- Articulos extraidos ----
    b.ingest_articles_json("NVI-EST", os.path.join(FIXED, "NVI-EST_articles.json"), title_anchors.get("NVI-EST"))
    b.ingest_articles_json("NTV-EST", os.path.join(FIXED, "NTV-EST_articles.json"), title_anchors.get("NTV-EST"))
    b.ingest_articles_json("BEE", os.path.join(FIXED, "BEE_articles.json"))
    bep_by_file = {}
    anchors_path = os.path.join(FIXED, "BEP_article_anchors.json")
    if os.path.exists(anchors_path):
        for a in json.load(open(anchors_path, encoding="utf-8")):
            fname = os.path.basename(a["href"].split("#")[0])
            bep_by_file.setdefault(fname, []).append((a["book_usfm"], a["chapter"], int(a["prev_verse"]) if str(a["prev_verse"]).isdigit() else None))
    b.ingest_articles_json("BEP", os.path.join(FIXED, "BEP_articles.json"), title_anchors.get("BEP"), by_file=bep_by_file)
    conn.commit()

    # ---- Cross-refs internos (parseo validado) ----
    edges = set()
    dropped = 0
    for (vid, book, ch, vv, text, kind) in b.citation_sources:
        for ref in parse_citations(text, vid):
            resolved = validate_and_resolve(ref)
            if not resolved:
                dropped += 1
                continue
            edges.add((book, ch, vv, resolved[0], resolved[1], resolved[2] if resolved[2] != resolved[1] else None,
                       resolved[3], resolved[4], f"parsed:{vid}:{kind}", vid))
    for e in edges:
        conn.execute("INSERT OR IGNORE INTO cross_refs VALUES (?,?,?,?,?,?,?,?,?,?)", e)
    print(f"cross_refs internos: {len(edges)} edges, {dropped} refs invalidas descartadas")
    conn.commit()

    ingest_openbible(b)
    conn.commit()

    # ---- FTS ----
    conn.executemany("INSERT INTO verses_fts(text,version_id,book_usfm,chapter,verse_start) VALUES (?,?,?,?,?)", b.verses_fts)
    conn.executemany("INSERT INTO notes_fts(body,version_id,book_usfm,chapter,verse_start,note_type) VALUES (?,?,?,?,?,?)", b.notes_fts)
    conn.executemany("INSERT INTO articles_fts(title,body,version_id,anchor_book,anchor_chapter) VALUES (?,?,?,?,?)", b.articles_fts)
    conn.commit()
    print(f"FTS: verses={len(b.verses_fts)} notes={len(b.notes_fts)} articles={len(b.articles_fts)}")

    # ---- temas + formas lexicas ----
    conn.executemany("INSERT OR IGNORE INTO topic_terms VALUES (?,?,?)",
                     [(t, term, 1.0 if i == 0 else 0.6) for t, terms in TOPIC_TERMS.items() for i, term in enumerate(terms)])
    build_word_forms(b)
    conn.commit()

    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("versions", "verses", "notes", "headings", "articles", "article_refs", "cross_refs", "images")}
    print("conteos:", counts)
    print("stats:", dict(b.stats))
    json.dump(b.conflicts, open(os.path.join(FIXED, "conflicts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"conflictos registrados: {len(b.conflicts)} -> procesado/fixed/conflicts.json")
    print(f"OK -> {DB_PATH}")
    conn.close()


if __name__ == "__main__":
    main()
