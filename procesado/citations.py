#!/usr/bin/env python3
"""Parser de citas biblicas en prosa en espanol -> referencias USFM validadas contra canon.

Superficies observadas en el corpus (unicode plegado, sin diacriticos):
  "Ro 5.12", "(Gn 1:16)", "1 S 6:12", "1 Cor 15:21", "Jn 1:1-2; Job 38:4; Sal 90:2",
  "Is 42:5; 44:24; 45:12, 18", "Gn 1:1-2:4a", "(ver 3:22; 11:7)", rangos con - – —.
Estrategia: diccionario union de tokens por libro (abreviaturas de cada editorial +
nombres completos) + regex estricta (token + capitulo) + continuaciones ,/; que heredan
libro/capitulo. La PRECISION se garantiza en build_db validando cada destino contra el
indice canonico de versiculos; lo que no valida se descarta y se cuenta.

Uso: parse_citations(text, version_id) -> [{book, chapter, verse_start, chapter_end, verse_end}]
     verse_start/verse_end pueden ser None (referencia solo a capitulo; build los resuelve).
"""
import re
import unicodedata

# token plegado (sin acentos, minusculas) -> USFM. Tokens numerados se generan abajo.
PLAIN = {
    # AT
    "gen": "GEN", "genesis": "GEN", "gn": "GEN", "ge": "GEN",
    "exo": "EXO", "exod": "EXO", "exodo": "EXO", "ex": "EXO", "exo.": "EXO",
    "lev": "LEV", "levitico": "LEV", "lv": "LEV",
    "num": "NUM", "numeros": "NUM", "nm": "NUM", "nu": "NUM",
    "deu": "DEU", "deut": "DEU", "deuteronomio": "DEU", "dt": "DEU",
    "jos": "JOS", "josue": "JOS",
    "jdg": "JDG", "jue": "JDG", "jueces": "JDG",
    "rut": "RUT",
    "ezr": "EZR", "esd": "EZR", "esdras": "EZR",
    "neh": "NEH", "nehemias": "NEH",
    "est": "EST", "ester": "EST",
    "job": "JOB",
    "psa": "PSA", "sal": "PSA", "salmo": "PSA", "salmos": "PSA", "ps": "PSA",
    "pro": "PRO", "prov": "PRO", "proverbios": "PRO",
    "ecc": "ECC", "ecl": "ECC", "eclesiastes": "ECC", "ecles": "ECC",
    "sng": "SNG", "cnt": "SNG", "cant": "SNG", "cantares": "SNG", "cantar": "SNG", "cant de los cantares": "SNG",
    "isa": "ISA", "isaias": "ISA", "is": "ISA",
    "jer": "JER", "jeremias": "JER", "jr": "JER",
    "lam": "LAM", "lamentaciones": "LAM", "lm": "LAM",
    "ezk": "EZK", "ezq": "EZK", "ezequiel": "EZK", "ez": "EZK",
    "dan": "DAN", "daniel": "DAN", "dn": "DAN",
    "hos": "HOS", "ose": "HOS", "oseas": "HOS", "os": "HOS",
    "jol": "JOL", "joel": "JOL", "jl": "JOL",
    "amo": "AMO", "amos": "AMO", "am": "AMO",
    "oba": "OBA", "obad": "OBA", "abdias": "OBA", "abd": "OBA",
    "jon": "JON", "jonas": "JON",
    "mic": "NAM",  # placeholder corregido abajo
    "miqueas": "MIC", "miq": "MIC",
    "nahum": "NAM", "nah": "NAM",
    "hab": "HAB", "habacuc": "HAB",
    "zaharanias": "ZEC",
    "zacarías": "ZEC",
    "zac": "ZEC", "zacar": "ZEC",
    "hag": "HAG", "hageo": "HAG",
    "zep": "ZEP", "sof": "ZEP", "sofonias": "ZEP",
    "mal": "MAL", "malaquias": "MAL",
    # NT
    "mat": "MAT", "mateo": "MAT", "mt": "MAT",
    "mrk": "MRK", "marcos": "MRK", "mc": "MRK",
    "luk": "LUK", "lucas": "LUK", "lc": "LUK",
    "jhn": "JHN", "juan": "JHN", "jn": "JHN",
    "act": "ACT", "acts": "ACT", "hechos": "ACT", "hch": "ACT",
    "rom": "ROM", "romanos": "ROM", "ro": "ROM", "rm": "ROM",
    "gal": "GAL", "galatas": "GAL", "gl": "GAL",
    "eph": "EPH", "efesios": "EPH", "ef": "EPH",
    "php": "PHP", "filipenses": "PHP", "flp": "PHP", "fil": "PHP",
    "col": "COL", "colosenses": "COL",
    "tito": "TIT", "tit": "TIT",
    "heb": "HEB", "hebreos": "HEB", "hb": "HEB", "he": "HEB",
    "jas": "JAS", "santiago": "JAS", "stg": "JAS", "santg": "JAS", "st": "JAS",
    "judas": "JUD", "jud": "JUD", "jds": "JUD",
    "rev": "REV", "apocalipsis": "REV", "ap": "REV", "apoc": "REV",
}
# correcciones de edicion: las claves debieron ir plegadas (sin acentos)
PLAIN["zacarias"] = "ZEC"
PLAIN.pop("zaharanias", None)
PLAIN.pop("zacarías", None)
PLAIN["mic"] = "MIC"  # Miqueas (NAM era Nahum)

NUMBERED_GROUPS = {
    # (prefijo1, prefijo2[, prefijo3]) -> stems
    ("1SA", "2SA"): ["s", "sa", "sam", "sm", "samuel"],
    ("1KI", "2KI"): ["r", "ki", "re", "rey", "reyes"],
    ("1CH", "2CH"): ["cr", "ch", "chr", "cronicas"],
    ("1CO", "2CO"): ["co", "cor", "corintios"],
    ("1TH", "2TH"): ["ts", "te", "tes", "tesalonicenses"],
    ("1TI", "2TI"): ["ti", "tm", "tim", "timoteo"],
    ("1PE", "2PE"): ["p", "pe", "pd", "pedro"],
    ("1JN", "2JN"): ["j", "jn", "juan"],
}
for (c1, c2), stems in NUMBERED_GROUPS.items():
    for code, pref in ((c1, "1"), (c2, "2")):
        for stem in stems:
            PLAIN[f"{pref}{stem}"] = code
            PLAIN[f"{pref} {stem}"] = code
PLAIN["3jn"] = "3JN"; PLAIN["3 jn"] = "3JN"; PLAIN["3j"] = "3JN"; PLAIN["3 juan"] = "3JN"
PLAIN["3jn."] = "3JN"
PLAIN["filemon"] = "PHM"; PLAIN["flm"] = "PHM"; PLAIN["filem"] = "PHM"; PLAIN["phm"] = "PHM"
PLAIN["cntf"] = "SNG"  # Esquematizada: Cntf = Cantares (observado)

# Overrides por editorial: token -> USFM o None (saltar: deuterocanonicos / ambiguos)
VERSION_OVERRIDES = {
    "BEP": {"ecl": None, "eclo": None, "sap": None, "sir": None, "sab": None},
    "BEE": {"so": "SNG", "sof": "ZEP"},
    "NVI-EST": {"ecl": "ECC"},
}
PLAIN["so"] = "ZEP"  # default; BEE lo pisa a SNG


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def token_map(version_id=None):
    m = dict(PLAIN)
    for tok, code in (VERSION_OVERRIDES.get(version_id or "", {}) or {}).items():
        if code is None:
            m.pop(tok, None)
        else:
            m[tok] = code
    return m


def _base_regex(tmap):
    toks = sorted(tmap, key=len, reverse=True)
    alt = "|".join(re.escape(t) for t in toks)
    return re.compile(
        r"(?<![a-z0-9])(" + alt + r")\.?\s+(\d{1,3})"
        r"(?:\s*[:.]\s*(\d{1,3})[a-z]?)?"
        r"(?:\s*(?:-|--|\u2013|\u2014)\s*(?:(\d{1,3})\s*[:.]\s*)?(\d{1,3})[a-z]?)?"
    )


def parse_citations(text, version_id=None, host_book=None):
    """Devuelve lista de dicts {book, chapter, verse_start, chapter_end, verse_end}.

    chapter_end None = mismo capitulo. verse_* None = referencia a capitulo completo.
    """
    if not text:
        return []
    tmap = token_map(version_id)
    folded = fold(text)
    base_re = _base_regex(tmap)
    out = []
    seen_spans = []

    def emit(book, ch, v1, ch2, v2, start, end):
        out.append({"book": book, "chapter": ch, "verse_start": v1,
                    "chapter_end": ch2, "verse_end": v2, "_span": (start, end)})

    for m in base_re.finditer(folded):
        book = tmap[m.group(1)]
        ch = int(m.group(2))
        v1 = int(m.group(3)) if m.group(3) else None
        ch2 = int(m.group(4)) if m.group(4) else None
        v2 = int(m.group(5)) if m.group(5) else None
        if v1 is None and v2 is not None and ch2 is None:
            # "Gn 1-2" = capitulos 1..2 completos
            ch2, v2 = v2, None
        emit(book, ch, v1, ch2, v2, m.start(), m.end())
        # continuaciones , / ; que heredan libro (y capitulo si es verso suelto)
        pos = m.end()
        last_book, last_ch = book, (ch2 or ch)
        while True:
            tail = folded[pos:pos + 80]
            cm = re.match(r"\s*([,;])\s*(\d{1,3})(?:\s*[:.]\s*(\d{1,3})[a-z]?)?"
                          r"(?:\s*(?:-|--|\u2013|\u2014)\s*(?:(\d{1,3})\s*[:.]\s*)?(\d{1,3})[a-z]?)?(?![\d:.])", tail)
            if not cm:
                # continuacion con libro nuevo la captura el regex base en su iteracion
                break
            sep, a, b = cm.group(1), int(cm.group(2)), (int(cm.group(3)) if cm.group(3) else None)
            c2 = int(cm.group(4)) if cm.group(4) else None
            v2c = int(cm.group(5)) if cm.group(5) else None
            if b is not None:
                book_c, ch_c, v_c = last_book, a, b
            else:
                book_c, ch_c, v_c = last_book, last_ch, a
                if sep == ";":
                    # "; 45" suelto tras ; suele ser capitulo nuevo del mismo libro
                    ch_c, v_c = a, None
            if b is None and v2c is not None and c2 is None and sep == ",":
                pass  # verso suelto con rango de versos: ch2 None, v2c es fin de verso
            emit(book_c, ch_c, v_c, c2, v2c, pos, pos + cm.end())
            if v_c is not None:
                last_ch = ch_c
            elif c2 is not None:
                last_ch = c2
            elif sep == ";":
                last_ch = ch_c
            pos = pos + cm.end()
            if cm.end() == 0:
                break
    for d in out:
        d.pop("_span", None)
    return out


if __name__ == "__main__":
    samples = [
        ("Ro 5.12", None), ("(Gn 1:16)", None), ("1 S 6:12", None),
        ("[E01] Jn 1:1\u20132; Job 38:4; Sal 90:2; Is 42:5; 44:24; 45:12, 18;", "NVI-EST"),
        ("1 Cor 15:21 (St 3:18)", "BEP"), ("Gn 1:1\u20132:4a", None),
        ("Jer 31.31\u201334 ; Mt 26.28 ; Mc 14.24", "BEE"),
        ("[Neh 8, Ex 20:22\u201325:18, Rom 2, Mt 11:13, Lc 16:16]", "BEP"),
    ]
    for text, ver in samples:
        print(text, "->", parse_citations(text, ver))
