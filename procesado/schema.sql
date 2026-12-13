-- Schema canonico librero.db (consumido por el MCP server en Go, solo lectura)
-- Convenciones:
--  * Clave de cita canonica: (book_usfm, chapter, verse) con chapter/verse enteros.
--    verse_start/verse_end cubren versos fusionados (ej. TLA "1,2").
--  * version_id: identificador estable por edicion (RVR1960, NBLA, BEP, NVI-EST, ...).
--  * Todo texto derivado de fuentes con copyright vive SOLO en la DB local (gitignored).

PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS versions (
    version_id   TEXT PRIMARY KEY,          -- 'RVR1960', 'BEP', 'NVI-EST'
    abbr         TEXT NOT NULL,             -- abreviatura visible
    title        TEXT NOT NULL,
    lang         TEXT NOT NULL DEFAULT 'es',
    kind         TEXT NOT NULL,             -- 'general' | 'study' | 'lexicon' | 'original'
    testament    TEXT,                      -- 'AT' | 'NT' | 'both'
    source_desc  TEXT                       -- procedencia (archivo/dataset)
);

-- Canon protestante de 66 libros (tabla de referencia/validacion)
CREATE TABLE IF NOT EXISTS books (
    book_usfm TEXT PRIMARY KEY,             -- GEN, EXO, ..., REV
    num       INTEGER NOT NULL UNIQUE,      -- orden canonico 1..66
    name_es   TEXT NOT NULL,
    name_en   TEXT,
    testament TEXT NOT NULL,                -- 'AT' | 'NT'
    chapters  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS verses (
    version_id  TEXT NOT NULL REFERENCES versions(version_id),
    book_usfm   TEXT NOT NULL REFERENCES books(book_usfm),
    chapter     INTEGER NOT NULL,
    verse_start INTEGER NOT NULL,
    verse_end   INTEGER NOT NULL,           -- = verse_start salvo versos fusionados
    text        TEXT NOT NULL,
    red_words   TEXT,                       -- palabras de Jesús (solo JSON generales); NULL si no aplica
    PRIMARY KEY (version_id, book_usfm, chapter, verse_start)
);
CREATE INDEX IF NOT EXISTS idx_verses_ref ON verses(book_usfm, chapter, verse_start);

-- Subtitulos/intros estructurales dentro del flujo del texto
CREATE TABLE IF NOT EXISTS headings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id  TEXT NOT NULL REFERENCES versions(version_id),
    book_usfm   TEXT NOT NULL,
    chapter     INTEGER,                    -- NULL si no recuperable (se reporta, no se inventa)
    verse_after INTEGER,                    -- versiculo previo segun orden de origen
    level       INTEGER NOT NULL DEFAULT 1,
    kind        TEXT NOT NULL DEFAULT 'heading',  -- 'heading' | 'chapter_heading' | 'chapter_intro' | 'label'
    text        TEXT NOT NULL,
    seq         INTEGER NOT NULL DEFAULT 0
);

-- Notas de estudio separadas: una fila por nota (nunca concatenadas con ' | ')
CREATE TABLE IF NOT EXISTS notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id  TEXT NOT NULL REFERENCES versions(version_id),
    book_usfm   TEXT NOT NULL,
    chapter     INTEGER NOT NULL,
    verse_start INTEGER NOT NULL,
    verse_end   INTEGER,
    raw_code    TEXT,                       -- 'C01', 'C06', 'F01', 'T01'... tal cual viene de la fuente
    note_type   TEXT NOT NULL DEFAULT 'comment', -- taxonomia normalizada (ver taxonomias en pipeline)
    author      TEXT,                       -- p.ej. autores patrísticos si vienen en la nota
    body        TEXT NOT NULL,
    seq         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_notes_ref ON notes(version_id, book_usfm, chapter, verse_start);
CREATE INDEX IF NOT EXISTS idx_notes_type ON notes(note_type);

-- Articulos/sidebars con cuerpo (BEP, Cronologica, NVI/NTV si el cuerpo existe en el EPUB)
CREATE TABLE IF NOT EXISTS articles (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id     TEXT NOT NULL REFERENCES versions(version_id),
    title          TEXT NOT NULL,
    author         TEXT,                    -- autor de la fuente si viene atribuido (BEP: EP-AUTOR)
    body           TEXT,                    -- NULL = solo se capturo el titulo (se marca, no se inventa)
    kind           TEXT NOT NULL DEFAULT 'article', -- 'article'|'sidebar'|'timeline'|'chapter_intro'
    anchor_book    TEXT,
    anchor_chapter INTEGER,
    anchor_verse   INTEGER,                 -- versiculo ancla si la fuente lo da (ej. "(Gn 1:16)")
    source_desc    TEXT
);

-- Anclas articulo -> pasaje (muchos a muchos)
CREATE TABLE IF NOT EXISTS article_refs (
    article_id INTEGER NOT NULL REFERENCES articles(id),
    version_id TEXT NOT NULL,
    book_usfm  TEXT NOT NULL,
    chapter    INTEGER NOT NULL,
    verse_start INTEGER,
    verse_end   INTEGER,
    PRIMARY KEY (article_id, book_usfm, chapter, verse_start)
);

-- Grafo de referencias cruzadas (coincidencias entre pasajes)
CREATE TABLE IF NOT EXISTS cross_refs (
    from_book    TEXT NOT NULL,
    from_chapter INTEGER NOT NULL,
    from_verse   INTEGER NOT NULL,
    to_book      TEXT NOT NULL,
    to_chapter   INTEGER NOT NULL,
    to_chapter_end INTEGER,            -- NULL = mismo capitulo (rangos entre capitulos)
    to_verse_start INTEGER NOT NULL,
    to_verse_end   INTEGER NOT NULL,
    origin       TEXT NOT NULL,        -- 'parsed:NVI-EST:note' | 'parsed:BEP:intro' | 'OpenBible-CCBY' | ...
    from_version TEXT,                 -- NULL = grafo generico (dataset externo)
    PRIMARY KEY (from_book, from_chapter, from_verse, to_book, to_chapter, to_chapter_end, to_verse_start, to_verse_end, origin)
);
CREATE INDEX IF NOT EXISTS idx_xref_from ON cross_refs(from_book, from_chapter, from_verse);

-- Imagenes: ASSETS (1 fila por contenido unico, copia en procesado/images/<version>/)
-- y OCCURRENCES (cada uso en un XHTML: alt/caption/heading cercano = ancla a pasaje/articulo).
-- Ingesta desde los EPUB raiz via zip (sin copiar arboles extraidos duplicados).
CREATE TABLE IF NOT EXISTS images (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id       TEXT NOT NULL,
    sha256           TEXT NOT NULL,
    rel_path         TEXT,              -- bajo procesado/images/; _iconos/ para reglas/iconos compartidos
    fmt              TEXT,              -- jpeg/png/gif/svg...
    width            INTEGER,
    height           INTEGER,
    bytes            INTEGER,
    role             TEXT NOT NULL DEFAULT 'unknown', -- map|chart|photo|icon|ornament|cover|unknown
    role_source      TEXT,              -- filename|alt|figcaption|heuristic
    title            TEXT,              -- titulo representativo (backfill v2: heading Mapa > alt > figcaption)
    credit           TEXT,              -- credito fotografico si la caption lo trae
    occurrence_count INTEGER NOT NULL DEFAULT 0,
    source_path      TEXT,              -- ruta dentro del EPUB/fuente
    icon_kind        TEXT,              -- note_type_marker|xref_type_marker|sidebar_category_header|profile_header|section_banner|ornament_rule|logo|series_watermark|none
    symbol_meaning   TEXT,              -- significado normalizado (filologica, arqueologia, transicion...) si aplica
    meaning_source   TEXT,              -- epub_legend|epub_alt|epub_following_label|readme_csv|converter_code|visual_glyph|undetermined
    search_policy    TEXT NOT NULL DEFAULT 'index', -- index|index_symbolic|index_occurrence|exclude
    ocr_text         TEXT,              -- OCR fase 2 (tesseract no instalado aun); NULL = no procesado
    UNIQUE (version_id, sha256)
);
CREATE INDEX IF NOT EXISTS idx_images_version ON images(version_id, role);

CREATE TABLE IF NOT EXISTS image_occurrences (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    image_id         INTEGER NOT NULL REFERENCES images(id),
    version_id       TEXT NOT NULL,
    xhtml_path       TEXT,              -- archivo XHTML dentro del EPUB
    occ_index_in_file INTEGER,          -- ordinal del <img> dentro del archivo (identidad estable)
    alt_text         TEXT,
    figcaption_text  TEXT,              -- SOLO del <figure> dueño (v2: sin herencia entre imgs vecinos)
    heading_before   TEXT,              -- heading REAL parseado mas cercano; NULL si no hay
    context_before   TEXT,              -- cola de prosa previa (~160c, contexto; antes mal llamada heading_before)
    snippet_after    TEXT,              -- siguiente bloque de texto (~200c)
    anchor_book      TEXT,
    anchor_chapter   INTEGER,
    anchor_verse     INTEGER,
    anchor_source    TEXT,              -- filename_code|sidebar_id|aside_id|note_paragraph_id|article_ref|thumbnail_link|section_book|filename_book_container|preceding_state|forward_fill|preceding_ref_id|caption_citation|appendix_title|alt_book_name|none
    anchor_kind      TEXT,              -- subject|insertion_position|container_book
    anchor_confidence TEXT,             -- high|medium|low
    occurrence_meaning TEXT,            -- significado por ocurrencia (NTV alt=persona, BEP icono= tipo nota, NBLA label siguiente)
    article_link     TEXT               -- fragmento href/id de articulo enlazado si la occurrence apunta a uno
);
CREATE INDEX IF NOT EXISTS idx_img_occ_anchor ON image_occurrences(anchor_book, anchor_chapter, anchor_verse);
CREATE INDEX IF NOT EXISTS idx_img_occ_image ON image_occurrences(image_id);

-- FTS por ASSET (v2): 1 doc por imagen con contenido, chrome excluido por search_policy.
-- Pesos sugeridos al consultar: bm25(images_fts, 10, 8, 6, 2, 1)
CREATE VIRTUAL TABLE IF NOT EXISTS images_fts USING fts5(
    title_text, alt_text, figcaption_text, ocr_text, context_text,
    image_id UNINDEXED, version_id UNINDEXED, role UNINDEXED, rel_path UNINDEXED,
    anchor_refs UNINDEXED,
    tokenize='porter unicode61 remove_diacritics 2'
);

-- Busqueda no-vectorial: expansion lexical determinista (sin embeddings)
CREATE TABLE IF NOT EXISTS topic_terms (
    topic  TEXT NOT NULL,               -- 'amor', 'consuelo', ...
    term   TEXT NOT NULL,               -- forma/especifico ES: 'ama', 'amó', 'ágape'...
    weight REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (topic, term)
);

-- Formas lexicas por raiz (stemming ligero ES generado en ingesta, sin dependencias)
CREATE TABLE IF NOT EXISTS word_forms (
    stem TEXT NOT NULL,
    form TEXT NOT NULL,
    PRIMARY KEY (stem, form)
);
CREATE INDEX IF NOT EXISTS idx_word_forms_stem ON word_forms(stem);

-- FTS5 (BM25, sin diacriticos) — tres corpus separados: verso, nota, articulo
CREATE VIRTUAL TABLE IF NOT EXISTS verses_fts USING fts5(
    text,
    version_id UNINDEXED, book_usfm UNINDEXED, chapter UNINDEXED, verse_start UNINDEXED,
    tokenize='unicode61 remove_diacritics 2'
);
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    body,
    version_id UNINDEXED, book_usfm UNINDEXED, chapter UNINDEXED, verse_start UNINDEXED, note_type UNINDEXED,
    tokenize='unicode61 remove_diacritics 2'
);
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    title, body,
    version_id UNINDEXED, anchor_book UNINDEXED, anchor_chapter UNINDEXED,
    tokenize='unicode61 remove_diacritics 2'
);

-- Lexicon (diccionario griego) — reservado, se llena en fase propia si la estructura lo permite
CREATE TABLE IF NOT EXISTS lexicon_entries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    source     TEXT NOT NULL,           -- 'grk-es-delgado'
    headword   TEXT NOT NULL,           -- forma griega transliterada/original
    translit   TEXT,
    gloss_es   TEXT NOT NULL,
    ref_book   TEXT,
    ref_chapter INTEGER,
    ref_verse  INTEGER
);
