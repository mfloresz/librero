#!/usr/bin/env python3
"""Valida procesado/librero.db y genera procesado/REPORTE.md."""
import json
import os
import re
import sqlite3
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from citations import fold  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "procesado", "librero.db")
CANON = json.load(open(os.path.join(ROOT, "procesado", "canon_books.json"), encoding="utf-8"))
PARTIAL = {"GRCMT", "GRCTCG"}  # solo Mateo


def norm_text(t):
    t = fold(t or "")
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    t = t.replace("«", '"').replace("»", '"').replace("“", '"').replace("”", '"')
    return t.strip()


def main():
    conn = sqlite3.connect(DB)
    L = []
    L.append("# librero.db — Reporte de validación\n")
    L.append(f"Versiones: 19 (12 generales + 2 griegos Mateo + 5 de estudio). "
             f"Versículos: {conn.execute('SELECT COUNT(*) FROM verses').fetchone()[0]:,} · "
             f"Notas: {conn.execute('SELECT COUNT(*) FROM notes').fetchone()[0]:,} · "
             f"Artículos: {conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0]:,} · "
             f"Cross-refs: {conn.execute('SELECT COUNT(*) FROM cross_refs').fetchone()[0]:,} · "
             f"Imágenes: {conn.execute('SELECT COUNT(*) FROM images').fetchone()[0]:,} assets / "
             f"{conn.execute('SELECT COUNT(*) FROM image_occurrences').fetchone()[0]:,} occurrences\n")

    L.append("## 1. Cobertura por versión\n")
    L.append("| Versión | Versículos | Capítulos | Libros | Cap. faltantes | Texto vacío |\n|---|---|---|---|---|---|")
    per_version_keys = {}
    for vid, in conn.execute("SELECT version_id FROM versions ORDER BY version_id"):
        n, chaps, books, empty = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT book_usfm||'.'||chapter), COUNT(DISTINCT book_usfm), SUM(CASE WHEN TRIM(text)='' THEN 1 ELSE 0 END) FROM verses WHERE version_id=?",
            (vid,)).fetchone()
        have = {(b, c) for b, c in conn.execute("SELECT DISTINCT book_usfm, chapter FROM verses WHERE version_id=?", (vid,))}
        per_version_keys[vid] = have
        if vid in PARTIAL:
            missing = "- (parcial Mateo)"
        else:
            miss = [f"{b}.{c}" for b, v in CANON.items() for c in range(1, v["chapters"] + 1) if (b, c) not in have]
            missing = ", ".join(miss[:6]) + (f" (+{len(miss)-6})" if len(miss) > 6 else "") if miss else "0"
        L.append(f"| {vid} | {n:,} | {chaps:,} | {books} | {missing} | {empty} |")
    L.append("")

    L.append("## 2. Oráculo de texto (estudio vs su traducción base)\n")
    L.append("| Par | Claves comunes | Coincidencia exacta normalizada | Diferencias |\n|---|---|---|---|")
    pairs = [("NBLA-CRONO", "NBLA"), ("NVI-EST", "NVI"), ("NTV-EST", "NTV"), ("BEP", "RVR1960")]
    for a, bver in pairs:
        ta = {(bk, c, v): t for bk, c, v, t in conn.execute(
            "SELECT book_usfm, chapter, verse_start, text FROM verses WHERE version_id=?", (a,))}
        tb = {(bk, c, v): t for bk, c, v, t in conn.execute(
            "SELECT book_usfm, chapter, verse_start, text FROM verses WHERE version_id=?", (bver,))}
        common = set(ta) & set(tb)
        same = sum(1 for k in common if norm_text(ta[k]) == norm_text(tb[k]))
        pct = 100 * same / max(1, len(common))
        L.append(f"| {a} vs {bver} | {len(common):,} | {same:,} ({pct:.1f}%) | {len(common)-same:,} |")
    L.append("\nNotas de muestreo sobre estas cifras:\n"
             "- NBLA-CRONO: ~88% de las diferencias son solo puntuación/espaciado (comillas-guión entre ediciones); "
             "las restantes son menores (p.ej. el JSON general trae erratas como «espara»). Las claves son exactas (31,103/31,103).\n"
             "- NTV-EST: muchas diferencias son espaciado tras puntuación («Noé.Los» vs «Noé. Los») y revisión de traducción.\n"
             "- BEP: su base es una revisión RVR distinta de RVR1960 (ortografía de nombres: Mahalaliel/Mahalaleel, Maday/Madai): divergencia editorial, no de extracción (claves 31,096, 0 duplicadas).\n")

    L.append("## 3. Notas y artículos por versión de estudio\n")
    L.append("| Versión | Notas | Verses con nota | Tipos | Artículos (con cuerpo) |\n|---|---|---|---|---|")
    for vid in ("NVI-EST", "NTV-EST", "BEE", "BEP", "NBLA-CRONO"):
        nn, types = conn.execute("SELECT COUNT(*), GROUP_CONCAT(DISTINCT note_type) FROM notes WHERE version_id=?", (vid,)).fetchone()
        with_notes = conn.execute(
            "SELECT COUNT(DISTINCT book_usfm||'.'||chapter||'.'||verse_start) FROM notes WHERE version_id=?", (vid,)).fetchone()[0]
        arts = conn.execute("SELECT COUNT(*), SUM(body IS NOT NULL) FROM articles WHERE version_id=?", (vid,)).fetchone()
        L.append(f"| {vid} | {nn:,} | {with_notes:,} | {types} | {arts[0]} ({arts[1] or 0} con cuerpo) |")
    L.append("")

    bee_titles = [r[0] for r in conn.execute("SELECT title FROM articles WHERE version_id='BEE' AND kind='article'")]
    polluted = 0
    for (t,) in conn.execute("SELECT text FROM verses WHERE version_id='BEE'"):
        if any(title in t for title in bee_titles):
            polluted += 1
    L.append(f"Control BEE: versículos que aún contienen un título de sidebar en el texto: **{polluted}** de {len(bee_titles)} sidebars.\n")

    L.append("## 4. Cross-references\n")
    by_origin = conn.execute("SELECT origin, COUNT(*) FROM cross_refs GROUP BY origin ORDER BY 2 DESC").fetchall()
    L.append("Por origen (extracto):")
    for origin, n in by_origin[:14]:
        L.append(f"- `{origin}`: {n:,}")
    L.append("")
    L.append("Ejemplo de grafo — salientes desde Juan 3:16 (origen interno NVI):")
    for row in conn.execute(
            "SELECT to_book, to_chapter, to_verse_start, to_verse_end, origin FROM cross_refs WHERE from_book='JHN' AND from_chapter=3 AND from_verse=16 LIMIT 12"):
        L.append(f"- Jn 3:16 → {row[0]} {row[1]}:{row[2]}-{row[3]} ({row[4]})")
    L.append("")

    L.append("## 5. Búsqueda no-vectorial (smoke tests)\n")
    def fts_count(table, q):
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {table} MATCH ?", (q,)).fetchone()[0]

    amor_terms = [r[0] for r in conn.execute("SELECT term FROM topic_terms WHERE topic='amor'")]
    amor_q = " OR ".join(f'"{fold(t)}"' for t in amor_terms)
    L.append(f"- FTS versículos `amor`: {fts_count('verses_fts', 'amor'):,}")
    L.append(f"- FTS versículos consulta expandida tema amor ({len(amor_terms)} términos): {fts_count('verses_fts', amor_q):,}")
    L.append(f"- FTS notas `agustin` (sin acento): {fts_count('notes_fts', 'agustin'):,}")
    L.append(f"- FTS artículos `\"en el principio\"`: {fts_count('articles_fts', chr(34)+'en el principio'+chr(34)):,}")
    sample = conn.execute(
        "SELECT book_usfm, chapter, verse_start, version_id FROM verses_fts WHERE verses_fts MATCH ? LIMIT 5", (amor_q,)).fetchall()
    L.append("- Muestra consulta amor: " + ", ".join(f"{v} {b} {c}:{vs}" for b, c, vs, v in sample))
    L.append(f"- word_forms: {conn.execute('SELECT COUNT(*) FROM word_forms').fetchone()[0]:,} pares. "
             f"Stem de 'amando'/'amar'/'amor': {[conn.execute('SELECT form FROM word_forms WHERE stem=? LIMIT 3', (s,)).fetchall() for s in ('am',)]}")
    L.append("")

    L.append("## 6. Imágenes (catálogo v2)\n")
    L.append("| Versión | Assets | Occurrences | BCV | BC | B | Sin ancla |\n|---|---|---|---|---|---|---|")
    for vid, n in conn.execute("SELECT version_id, COUNT(*) FROM images GROUP BY version_id ORDER BY version_id"):
        occ, bcv, bc, b = conn.execute(
            "SELECT COUNT(*), "
            "SUM(anchor_book IS NOT NULL AND anchor_chapter IS NOT NULL AND anchor_verse IS NOT NULL), "
            "SUM(anchor_book IS NOT NULL AND anchor_chapter IS NOT NULL AND anchor_verse IS NULL), "
            "SUM(anchor_book IS NOT NULL AND anchor_chapter IS NULL) FROM image_occurrences WHERE version_id=?",
            (vid,)).fetchone()
        L.append(f"| {vid} | {n} | {occ} | {bcv or 0} | {bc or 0} | {b or 0} | {occ - (bcv or 0) - (bc or 0) - (b or 0)} |")
    L.append("")
    L.append("Anclas por fuente: " + str(conn.execute(
        "SELECT anchor_source, COUNT(*) FROM image_occurrences GROUP BY anchor_source ORDER BY 2 DESC").fetchall()))
    L.append("")
    L.append(f"- Roles: {conn.execute('SELECT role, COUNT(*) FROM images GROUP BY role').fetchall()}")
    L.append(f"- Iconos semánticos: {conn.execute('SELECT icon_kind, symbol_meaning, COUNT(*) FROM images WHERE icon_kind IS NOT NULL GROUP BY 1,2 ORDER BY 3 DESC').fetchall()}")
    L.append(f"- search_policy: {conn.execute('SELECT search_policy, COUNT(*) FROM images GROUP BY search_policy').fetchall()}")
    L.append(f"- images_fts docs: {conn.execute('SELECT COUNT(*) FROM images_fts').fetchone()[0]} (chrome excluido; bm25 pesos 10/8/6/2/1)")
    for q in ("mapa viajes Abraham", "viajes Abraham", "torre de Babel", "viaje misionero Pablo", "templo Jerusalén"):
        try:
            hits = conn.execute(
                "SELECT i.version_id, f.title_text FROM images_fts f JOIN images i ON i.id=f.image_id "
                "WHERE images_fts MATCH ? ORDER BY bm25(images_fts, 10.0, 8.0, 6.0, 2.0, 1.0) LIMIT 3", (q,)).fetchall()
            L.append(f"- FTS imágenes `{q}`: {[(h[0], (h[1] or '')[:44]) for h in hits]}")
        except Exception as e:
            L.append(f"- FTS imágenes `{q}`: FAIL {e}")
    L.append(f"- Anclas inválidas (capítulo/verso 0): {conn.execute('SELECT COUNT(*) FROM image_occurrences WHERE anchor_chapter=0 OR anchor_verse=0').fetchone()[0]}")
    L.append(f"- OCR LiteParse/OCRia-nano: {conn.execute('SELECT COUNT(*) FROM images WHERE ocr_text IS NOT NULL').fetchone()[0]} assets map/chart con ocr_text (procesado/ocr_images.py; re-ejecutar tras cada rebuild de catalog_images)")
    L.append("")

    conflicts_path = os.path.join(ROOT, "procesado", "fixed", "conflicts.json")
    if os.path.exists(conflicts_path):
        conf = json.load(open(conflicts_path, encoding="utf-8"))
        by_reason = Counter(c["reason"] for c in conf)
        by_version = Counter(c["version"] for c in conf)
        L.append(f"## 7. Conflictos de ingesta registrados ({len(conf)})\n")
        L.append(f"- Por motivo: {dict(by_reason)}")
        L.append(f"- Por versión (top): {by_version.most_common(8)}")
        L.append("- Detalle fila a fila: `procesado/fixed/conflicts.json` (gitignored).\n")

    L.append("## 8. Alcance y diferidos honestos\n")
    L.append("- Canon: 66 libros protestantes. Deuterocanónicos de DHH94I/DHHS94/TLAI excluidos (contados en conflicts/stats del build).")
    L.append("- Versiones solo-imagen (EPUB sin procesar como texto): REESE (KJV, Calibre splits sin marcadores de libro), RVR-EST (factible: familia hcp-####; diferido a fase 2), LEX-GRK diccionario (44 archivos por letra griega; tabla lexicon_entries reservada).")
    L.append("- `red_words` (palabras de Jesús) solo en versiones generales JSON; en estudio no se preservó el marcaje.")
    L.append("- Autor de nota: no parseado (queda en el cuerpo); `notes.author` reservado.")
    L.append("- Imágenes (v2): BCV recuperado en NVI 4,807 / NTV 643 / Cronológica 1,407 / RVR 87 / BEE 25; sin ancla quedan sobre todo ornamentos excluidos (reglas) y materiales de apéndice sin código. En BEP las 12,872 anclas son de libro-contenedor sobre iconos de nota (faceta, no sujeto). OCR con LiteParse/OCRia-nano aplicado a 77 assets map/chart (incl. mapas BEE con título impreso); el resto de imágenes no lleva OCR por diseño (peso 2 en FTS).")
    L.append("- BEE: intros de capítulo/perícope reclasificadas desde `article_ref` a `headings.kind=chapter_intro`; sidebars extraídos aparte y truncados del texto del versículo (ver §3).")
    report = "\n".join(L) + "\n"
    open(os.path.join(ROOT, "procesado", "REPORTE.md"), "w", encoding="utf-8").write(report)
    print(report)


if __name__ == "__main__":
    main()
