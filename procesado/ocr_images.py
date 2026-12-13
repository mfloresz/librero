#!/usr/bin/env python3
"""OCR (LiteParse + OCRia-nano) para assets tipo mapa/chart -> images.ocr_text + images_fts.

Seleccion quirurgica: role IN (map, chart) o source_path LIKE '%map%',
excluidos _iconos/ y search_policy='exclude'. Rationale: los titulos de muchos
mapas existen SOLO dentro de la imagen (BEE) y no en alt/caption/heading.
Sale de `lit parse --format json --extract-text-metadata`; el titulo se
deriva de los items con mayor font_size cuando images.title esta vacio.
Idempotente: salta assets con ocr_text ya poblado (salvo --force).
Uso: python3 procesado/ocr_images.py [--force] [--limit N]
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "procesado", "librero.db")
IMG_ROOT = os.path.join(ROOT, "procesado", "images")
TMP_JSON = "/tmp/opencode/ocr_tmp.json"

SELECT_SQL = """
SELECT id, version_id, rel_path, role, title FROM images
WHERE search_policy != 'exclude' AND rel_path NOT LIKE '_iconos/%'
  AND (role IN ('map','chart') OR source_path LIKE '%map%')
ORDER BY version_id, id
"""


def clean(t):
    return re.sub(r"\s+", " ", t or "").strip()


def ocr_one(path):
    subprocess.run(["lit", "parse", path, "--format", "json", "--extract-text-metadata",
                    "-q", "-o", TMP_JSON], check=True, timeout=180,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    d = json.load(open(TMP_JSON, encoding="utf-8"))
    items = []
    for page in d.get("pages", []):
        items.extend(page.get("text_items", []))
    if not items:
        return "", None
    ordered = sorted(items, key=lambda it: (round(float(it.get("y", 0)) / 12), float(it.get("x", 0))))
    text = clean(" ".join(it.get("text", "") for it in ordered))[:4000]
    max_font = max(float(it.get("font_size") or it.get("height") or 0) for it in items)
    title = None
    if max_font > 0:
        big = sorted((it for it in items if float(it.get("font_size") or it.get("height") or 0) >= 0.8 * max_font),
                     key=lambda it: float(it.get("x", 0)))
        cand = clean(" ".join(it.get("text", "") for it in big))
        if 6 <= len(cand) <= 90 and sum(c.isalpha() for c in cand) >= 4:
            title = cand
    return text, title


def main():
    force = "--force" in sys.argv
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(SELECT_SQL).fetchall()
    todo = []
    for r in rows:
        done = conn.execute("SELECT ocr_text FROM images WHERE id=?", (r[0],)).fetchone()[0]
        if done and not force:
            continue
        todo.append(r)
    if limit:
        todo = todo[:limit]
    print(f"seleccionados={len(rows)} por_ocr={len(todo)}")
    ok = fail = chars = 0
    t0 = time.time()
    for iid, vid, rel, role, title in todo:
        path = os.path.join(IMG_ROOT, rel)
        if not os.path.exists(path):
            print(f"  MISSING {rel}")
            fail += 1
            continue
        try:
            text, cand_title = ocr_one(path)
        except Exception as e:
            print(f"  FAIL {vid} {rel}: {e}")
            fail += 1
            continue
        conn.execute("UPDATE images SET ocr_text=? WHERE id=?", (text or None, iid))
        conn.execute("UPDATE images_fts SET ocr_text=? WHERE image_id=?", (text, iid))
        # NOTA: no se deriva title del OCR: los items de mayor fuente suelen ser
        # etiquetas regionales del mapa, no el titulo (verificado en prueba).
        conn.commit()
        ok += 1
        chars += len(text)
        print(f"  OK {vid} {os.path.basename(rel)[:44]} chars={len(text)}")
    print(f"ok={ok} fail={fail} chars={chars} tiempo={time.time()-t0:.0f}s")
    # verificacion rapida del caso insignia
    hits = conn.execute(
        "SELECT i.version_id, i.rel_path, f.title_text FROM images_fts f JOIN images i ON i.id=f.image_id "
        "WHERE images_fts MATCH 'viajes Abraham' ORDER BY bm25(images_fts, 10.0, 8.0, 6.0, 2.0, 1.0) LIMIT 5").fetchall()
    print("FTS 'viajes Abraham':", hits)
    conn.close()


if __name__ == "__main__":
    main()
