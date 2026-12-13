package main

import (
	"context"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"unicode"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// ---------- store ----------

type Store struct {
	db         *sql.DB
	chapters   map[string]int
	verseMax   map[[2]any]int
	versions   []VersionInfo
	ImagesDir  string // directorio de imágenes (dirname(db)/images); para embed
	PublicBase string // base pública opcional (flag --public-base-url) para URLs absolutas
}

type VersionInfo struct {
	ID    string `json:"version_id"`
	Abbr  string `json:"abbr"`
	Title string `json:"title"`
	Kind  string `json:"kind"`
}

func loadStore(db *sql.DB) (*Store, error) {
	s := &Store{db: db, chapters: map[string]int{}, verseMax: map[[2]any]int{}}
	rows, err := db.Query("SELECT book_usfm, chapters FROM books")
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var b string
		var c int
		if err := rows.Scan(&b, &c); err == nil {
			s.chapters[b] = c
		}
	}
	rows.Close()
	rows, err = db.Query("SELECT book_usfm, chapter, MAX(verse_end) FROM verses GROUP BY book_usfm, chapter")
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var b string
		var ch, mx int
		if err := rows.Scan(&b, &ch, &mx); err == nil {
			s.verseMax[[2]any{b, ch}] = mx
		}
	}
	rows.Close()
	rows, err = db.Query("SELECT version_id, abbr, title, kind FROM versions ORDER BY version_id")
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var v VersionInfo
		if err := rows.Scan(&v.ID, &v.Abbr, &v.Title, &v.Kind); err == nil {
			s.versions = append(s.versions, v)
		}
	}
	rows.Close()
	if len(s.versions) == 0 {
		return nil, fmt.Errorf("la base no contiene versiones (procesado/librero.db?)")
	}
	return s, nil
}

func (s *Store) versionOK(v string) error {
	if v == "" {
		return nil
	}
	for _, vi := range s.versions {
		if vi.ID == v || vi.Abbr == v {
			return nil
		}
	}
	ids := make([]string, len(s.versions))
	for i, vi := range s.versions {
		ids[i] = vi.ID
	}
	return fmt.Errorf("versión %q no encontrada. Versiones disponibles: %s", v, strings.Join(ids, ", "))
}

func (s *Store) validateRef(r Ref) error {
	maxCh, ok := s.chapters[r.Book]
	if !ok {
		return fmt.Errorf("libro %q no reconocido: usa código USFM (Gn→GEN) o nombre en español (Juan, Salmo)", r.Book)
	}
	if r.Ch1 < 1 || r.Ch1 > maxCh {
		return fmt.Errorf("%s tiene %d capítulos: %s %d está fuera de rango", r.Book, maxCh, r.Book, r.Ch1)
	}
	if r.Ch2 > maxCh {
		return fmt.Errorf("%s tiene %d capítulos: el rango termina en el capítulo %d", r.Book, maxCh, r.Ch2)
	}
	if !r.ChapterOnly && r.V1 > 0 {
		if mx := s.verseMax[[2]any{r.Book, r.Ch1}]; mx > 0 && r.V1 > mx+2 {
			return fmt.Errorf("%s %d tiene %d versículos: el verso %d no existe", r.Book, r.Ch1, mx, r.V1)
		}
	}
	if r.V1 > 0 && r.Ch2 == r.Ch1 && r.V2 < r.V1 {
		return fmt.Errorf("rango inválido %s: el verso final es menor que el inicial", r.String())
	}
	return nil
}

// rangeClause builds SQL conditions for tables aliased v (verses/notes).
func rangeClause(r Ref) (string, []any) {
	v1, v2 := r.V1, r.V2
	if r.ChapterOnly {
		v1, v2 = 1, 1<<30
	}
	return `(v.chapter > ? OR (v.chapter = ? AND v.verse_end >= ?)) AND (v.chapter < ? OR (v.chapter = ? AND v.verse_start <= ?))`,
		[]any{r.Ch1, r.Ch1, v1, r.Ch2, r.Ch2, v2}
}

func clampLimit(n, def int) int {
	if n <= 0 {
		return def
	}
	if n > 50 {
		return 50
	}
	return n
}

var stopwords = map[string]bool{
	"de": true, "la": true, "el": true, "en": true, "y": true, "a": true, "los": true,
	"del": true, "un": true, "una": true, "que": true, "para": true, "con": true,
	"sobre": true, "por": true, "se": true, "su": true, "al": true, "lo": true, "las": true,
}

// expandTerms folds the query and expands via topic_terms + word_forms stems.
func (s *Store) expandTerms(query string) []string {
	var toks []string
	seen := map[string]bool{}
	for _, w := range strings.FieldsFunc(fold(query), func(r rune) bool { return !unicode.IsLetter(r) }) {
		if len(w) < 2 || stopwords[w] || seen[w] {
			continue
		}
		seen[w] = true
		toks = append(toks, w)
	}
	terms := append([]string{}, toks...)
	add := func(t string) {
		if t != "" && !seen[t] && len(terms) < 48 {
			seen[t] = true
			terms = append(terms, t)
		}
	}
	if len(toks) > 0 {
		ph := make([]string, len(toks))
		args := make([]any, 2*len(toks))
		for i, t := range toks {
			ph[i] = "?"
			args[i], args[len(toks)+i] = t, t
		}
		q := fmt.Sprintf("SELECT DISTINCT term FROM topic_terms WHERE term IN (%s) OR topic IN (%s)",
			strings.Join(ph, ","), strings.Join(ph, ","))
		rows, err := s.db.Query(q, args...)
		if err == nil {
			for rows.Next() {
				var t string
				if rows.Scan(&t) == nil {
					add(t)
				}
			}
			rows.Close()
		}
		for _, t := range toks {
			rows, err := s.db.Query("SELECT form FROM word_forms WHERE stem=? LIMIT 24", stemES(t))
			if err != nil {
				continue
			}
			for rows.Next() {
				var f string
				if rows.Scan(&f) == nil {
					add(f)
				}
			}
			rows.Close()
		}
	}
	return terms
}

func matchExpr(terms []string, and bool) string {
	parts := make([]string, len(terms))
	joiner := " OR "
	if and {
		joiner = " AND "
	}
	for i, t := range terms {
		parts[i] = `"` + strings.ReplaceAll(t, `"`, "") + `"`
	}
	return strings.Join(parts, joiner)
}

// snippetAround returns a window of text around the first folded term match.
func snippetAround(text string, terms []string, width int) string {
	flat := strings.Join(strings.Fields(text), " ")
	if len(flat) <= width {
		return flat
	}
	lf := fold(flat)
	best := -1
	for _, t := range terms {
		if i := strings.Index(lf, t); i >= 0 && (best < 0 || i < best) {
			best = i
		}
	}
	if best < 0 {
		return flat[:width] + "…"
	}
	start := best - width/3
	if start < 0 {
		start = 0
	}
	end := start + width
	if end > len(flat) {
		end = len(flat)
		start = end - width
		if start < 0 {
			start = 0
		}
	}
	pre, post := "", ""
	if start > 0 {
		pre = "…"
	}
	if end < len(flat) {
		post = "…"
	}
	return pre + flat[start:end] + post
}

func boolPtr(b bool) *bool { return &b }

func readOnlyTool(name, desc string) *mcp.Tool {
	return &mcp.Tool{Name: name, Description: desc, Annotations: &mcp.ToolAnnotations{
		ReadOnlyHint: true, IdempotentHint: true, DestructiveHint: boolPtr(false), OpenWorldHint: boolPtr(false),
	}}
}

func bookNameES(code string) string {
	for i, c := range bookOrder {
		if c == code {
			return bookNamesES[i]
		}
	}
	return code
}

// ---------- librero_search ----------

type SearchInput struct {
	Query   string   `json:"query" jsonschema:"Consulta en lenguaje natural o por palabras clave, p. ej. versículos sobre el amor o consuelo en el sufrimiento"`
	Corpora []string `json:"corpora,omitempty" jsonschema:"Corpus a buscar: verses, notes, articles, images. Por defecto verses+notes+articles"`
	Version string   `json:"version,omitempty" jsonschema:"Filtrar por version_id, p. ej. RVR1960, NVI-EST, BEP. Vacío = todas"`
	Limit   int      `json:"limit,omitempty" jsonschema:"Máximo de hits por corpus (default 10, máx 50)"`
}

type SearchHit struct {
	Corpus  string  `json:"corpus"`
	Version string  `json:"version_id"`
	Book    string  `json:"book_usfm,omitempty"`
	Chapter int     `json:"chapter,omitempty"`
	Verse   int     `json:"verse,omitempty"`
	Title   string  `json:"title,omitempty"`
	Snippet string  `json:"snippet"`
	Score   float64 `json:"score"`
}

type SearchOutput struct {
	Query         string      `json:"query"`
	ExpandedTerms []string    `json:"expanded_terms"`
	Hits          []SearchHit `json:"hits"`
}

func (s *Store) SearchText(ctx context.Context, req *mcp.CallToolRequest, in SearchInput) (*mcp.CallToolResult, SearchOutput, error) {
	if strings.TrimSpace(in.Query) == "" {
		return nil, SearchOutput{}, fmt.Errorf("query vacía: escribe qué quieres buscar, p. ej. \"amor\", \"versículos sobre la fe\" o \"templo de Jerusalén\"")
	}
	if err := s.versionOK(in.Version); err != nil {
		return nil, SearchOutput{}, err
	}
	limit := clampLimit(in.Limit, 10)
	corpora := in.Corpora
	if len(corpora) == 0 {
		corpora = []string{"verses", "notes", "articles"}
	}
	terms := s.expandTerms(in.Query)
	if len(terms) == 0 {
		return nil, SearchOutput{}, fmt.Errorf("la consulta %q no contiene términos buscables tras normalizar", in.Query)
	}
	match := matchExpr(terms, false)
	out := SearchOutput{Query: in.Query, ExpandedTerms: terms, Hits: []SearchHit{}}
	verClause := ""
	var verArgs []any
	if in.Version != "" {
		verClause = " AND f.version_id = ?"
		verArgs = []any{in.Version}
	}
	for _, c := range corpora {
		switch c {
		case "verses":
			q := "SELECT f.version_id, f.book_usfm, f.chapter, f.verse_start, f.text, bm25(verses_fts) FROM verses_fts f WHERE verses_fts MATCH ?" + verClause + " ORDER BY bm25(verses_fts) LIMIT ?"
			s.runCorpus(ctx, "verses", q, append([]any{match}, append(verArgs, limit)...), terms, &out)
		case "notes":
			q := "SELECT f.version_id, f.book_usfm, f.chapter, f.verse_start, f.note_type, f.body, bm25(notes_fts) FROM notes_fts f WHERE notes_fts MATCH ?" + verClause + " ORDER BY bm25(notes_fts) LIMIT ?"
			s.runCorpus(ctx, "notes", q, append([]any{match}, append(verArgs, limit)...), terms, &out)
		case "articles":
			q := "SELECT f.version_id, f.title, f.body, bm25(articles_fts, 3.0, 1.0) FROM articles_fts f WHERE articles_fts MATCH ?" + verClause + " ORDER BY bm25(articles_fts, 3.0, 1.0) LIMIT ?"
			s.runCorpus(ctx, "articles", q, append([]any{match}, append(verArgs, limit)...), terms, &out)
		case "images":
			q := "SELECT f.version_id, f.title_text, f.context_text, f.rel_path, bm25(images_fts, 10.0, 8.0, 6.0, 2.0, 1.0) FROM images_fts f WHERE images_fts MATCH ?" + verClause + " ORDER BY bm25(images_fts, 10.0, 8.0, 6.0, 2.0, 1.0) LIMIT ?"
			s.runCorpus(ctx, "images", q, append([]any{match}, append(verArgs, limit)...), terms, &out)
		default:
			return nil, SearchOutput{}, fmt.Errorf("corpus %q desconocido: usa verses, notes, articles, images", c)
		}
	}
	sort.SliceStable(out.Hits, func(i, j int) bool { return out.Hits[i].Score < out.Hits[j].Score })
	return nil, out, nil
}

func (s *Store) runCorpus(ctx context.Context, kind, q string, args []any, terms []string, out *SearchOutput) {
	rows, err := s.db.QueryContext(ctx, q, args...)
	if err != nil {
		return
	}
	defer rows.Close()
	for rows.Next() {
		h := SearchHit{Corpus: kind}
		switch kind {
		case "verses":
			var text string
			if err := rows.Scan(&h.Version, &h.Book, &h.Chapter, &h.Verse, &text, &h.Score); err == nil {
				h.Snippet = snippetAround(text, terms, 260)
				out.Hits = append(out.Hits, h)
			}
		case "notes":
			var nt, text string
			if err := rows.Scan(&h.Version, &h.Book, &h.Chapter, &h.Verse, &nt, &text, &h.Score); err == nil {
				h.Title = nt
				h.Snippet = snippetAround(text, terms, 260)
				out.Hits = append(out.Hits, h)
			}
		case "articles":
			var body string
			if err := rows.Scan(&h.Version, &h.Title, &body, &h.Score); err == nil {
				h.Snippet = snippetAround(body, terms, 260)
				out.Hits = append(out.Hits, h)
			}
		case "images":
			var ctxText, rel string
			if err := rows.Scan(&h.Version, &h.Title, &ctxText, &rel, &h.Score); err == nil {
				h.Snippet = snippetAround(ctxText+" "+rel, terms, 200)
				out.Hits = append(out.Hits, h)
			}
		}
	}
}

// ---------- librero_get_passage ----------

type GetPassageInput struct {
	Ref      string   `json:"ref" jsonschema:"Referencia bíblica: Gn 12:1-5, Juan 3:16, Salmo 51, 1 Corintios 15:21, GEN.12.1"`
	Versions []string `json:"versions,omitempty" jsonschema:"version_ids a devolver en paralelo, p. ej. RVR1960, NVI, NBLA. Por defecto [RVR1960]"`
}

type VerseOut struct {
	Chapter    int    `json:"chapter"`
	VerseStart int    `json:"verse_start"`
	VerseEnd   int    `json:"verse_end"`
	Text       string `json:"text"`
	RedWords   string `json:"red_words,omitempty"`
}

type VersionPassage struct {
	Version string     `json:"version_id"`
	Verses  []VerseOut `json:"verses"`
}

type HeadingOut struct {
	Version string `json:"version_id"`
	Kind    string `json:"kind"`
	Chapter int    `json:"chapter,omitempty"`
	Text    string `json:"text"`
}

type GetPassageOutput struct {
	Ref      string           `json:"ref"`
	Book     string           `json:"book_usfm"`
	BookName string           `json:"book_name"`
	Passages []VersionPassage `json:"passages"`
	Headings []HeadingOut     `json:"headings"`
}

func (s *Store) GetPassage(ctx context.Context, req *mcp.CallToolRequest, in GetPassageInput) (*mcp.CallToolResult, GetPassageOutput, error) {
	r, err := ParseRef(in.Ref)
	if err != nil {
		return nil, GetPassageOutput{}, err
	}
	if err := s.validateRef(r); err != nil {
		return nil, GetPassageOutput{}, err
	}
	versions := in.Versions
	if len(versions) == 0 {
		versions = []string{"RVR1960"}
	}
	for _, v := range versions {
		if err := s.versionOK(v); err != nil {
			return nil, GetPassageOutput{}, err
		}
	}
	out := GetPassageOutput{Ref: r.String(), Book: r.Book, BookName: bookNameES(r.Book), Passages: []VersionPassage{}, Headings: []HeadingOut{}}
	clause, cargs := rangeClause(r)
	for _, vid := range versions {
		vp := VersionPassage{Version: vid, Verses: []VerseOut{}}
		q := "SELECT v.chapter, v.verse_start, v.verse_end, v.text, COALESCE(v.red_words,'') FROM verses v WHERE v.version_id=? AND v.book_usfm=? AND " + clause + " ORDER BY v.chapter, v.verse_start"
		rows, err := s.db.QueryContext(ctx, q, append([]any{vid, r.Book}, cargs...)...)
		if err != nil {
			return nil, GetPassageOutput{}, err
		}
		for rows.Next() {
			var vo VerseOut
			if err := rows.Scan(&vo.Chapter, &vo.VerseStart, &vo.VerseEnd, &vo.Text, &vo.RedWords); err == nil {
				vp.Verses = append(vp.Verses, vo)
			}
		}
		rows.Close()
		if len(vp.Verses) == 0 {
			return nil, GetPassageOutput{}, fmt.Errorf("sin texto para %s en %s (¿versión parcial, p. ej. GRCMT solo Mateo?): prueba otra versión de %v", r.String(), vid, versions)
		}
		out.Passages = append(out.Passages, vp)
	}
	hrows, err := s.db.QueryContext(ctx,
		"SELECT version_id, kind, COALESCE(chapter,0), text FROM headings WHERE book_usfm=? AND chapter BETWEEN ? AND ? ORDER BY version_id, chapter, seq, id LIMIT 200",
		r.Book, r.Ch1, r.Ch2)
	if err == nil {
		for hrows.Next() {
			var h HeadingOut
			if err := hrows.Scan(&h.Version, &h.Kind, &h.Chapter, &h.Text); err == nil {
				out.Headings = append(out.Headings, h)
			}
		}
		hrows.Close()
	}
	return nil, out, nil
}

// ---------- librero_get_notes ----------

type GetNotesInput struct {
	Ref      string `json:"ref" jsonschema:"Referencia bíblica: Gn 12:1-5, Juan 3:16"`
	Version  string `json:"version,omitempty" jsonschema:"version_id de estudio: NVI-EST, NTV-EST, BEE, BEP, NBLA-CRONO. Vacío = todas"`
	NoteType string `json:"note_type,omitempty" jsonschema:"Filtrar por tipo normalizado: comment, footnote, endnote, text_note, textual_variant, filologica, contextual, doctrinal, devocional, profetica, exegetica, teologica"`
	Limit    int    `json:"limit,omitempty" jsonschema:"Máximo de notas (default 50)"`
}

type NoteOut struct {
	Version    string `json:"version_id"`
	Book       string `json:"book_usfm"`
	Chapter    int    `json:"chapter"`
	VerseStart int    `json:"verse_start"`
	VerseEnd   int    `json:"verse_end,omitempty"`
	RawCode    string `json:"raw_code,omitempty"`
	Type       string `json:"note_type"`
	Author     string `json:"author,omitempty"`
	Body       string `json:"body"`
}

type GetNotesOutput struct {
	Ref   string    `json:"ref"`
	Notes []NoteOut `json:"notes"`
	Count int       `json:"count"`
}

func (s *Store) GetNotes(ctx context.Context, req *mcp.CallToolRequest, in GetNotesInput) (*mcp.CallToolResult, GetNotesOutput, error) {
	r, err := ParseRef(in.Ref)
	if err != nil {
		return nil, GetNotesOutput{}, err
	}
	if err := s.validateRef(r); err != nil {
		return nil, GetNotesOutput{}, err
	}
	if err := s.versionOK(in.Version); err != nil {
		return nil, GetNotesOutput{}, err
	}
	limit := clampLimit(in.Limit, 50)
	clause, cargs := rangeClause(r)
	q := "SELECT v.version_id, v.book_usfm, v.chapter, v.verse_start, COALESCE(v.verse_end, v.verse_start), COALESCE(v.raw_code,''), v.note_type, COALESCE(v.author,''), v.body FROM notes v WHERE v.book_usfm=? AND " + clause
	args := append([]any{r.Book}, cargs...)
	if in.Version != "" {
		q += " AND v.version_id=?"
		args = append(args, in.Version)
	}
	if in.NoteType != "" {
		q += " AND v.note_type=?"
		args = append(args, fold(in.NoteType))
	}
	q += " ORDER BY v.version_id, v.chapter, v.verse_start, v.seq LIMIT ?"
	args = append(args, limit)
	out := GetNotesOutput{Ref: r.String(), Notes: []NoteOut{}}
	rows, err := s.db.QueryContext(ctx, q, args...)
	if err != nil {
		return nil, GetNotesOutput{}, err
	}
	defer rows.Close()
	for rows.Next() {
		var n NoteOut
		if err := rows.Scan(&n.Version, &n.Book, &n.Chapter, &n.VerseStart, &n.VerseEnd, &n.RawCode, &n.Type, &n.Author, &n.Body); err == nil {
			out.Notes = append(out.Notes, n)
		}
	}
	out.Count = len(out.Notes)
	return nil, out, nil
}

// ---------- images compartido ----------

// imageURLs deriva la ruta HTTP y, si hay base pública configurada, la URL absoluta.
func (s *Store) imageURLs(rel string) (urlPath, abs string) {
	urlPath = "/images/" + rel
	if s.PublicBase != "" {
		abs = strings.TrimSuffix(s.PublicBase, "/") + urlPath
	}
	return urlPath, abs
}

func mimeByExt(rel string) string {
	switch strings.ToLower(filepath.Ext(rel)) {
	case ".png":
		return "image/png"
	case ".gif":
		return "image/gif"
	default:
		return "image/jpeg"
	}
}

// embedImages adjunta hasta max imágenes como bloques ImageContent (binario),
// cada una precedida de un TextContent con su título/caption/alt, para que el
// cliente no dependa de correlacionar por índice con la salida estructurada.
func (s *Store) embedImages(imgs []ImageOut, max int) *mcp.CallToolResult {
	res := &mcp.CallToolResult{}
	n := 0
	for _, im := range imgs {
		if n >= max {
			break
		}
		full := filepath.Join(s.ImagesDir, filepath.Clean("/" + im.RelPath)[1:])
		if !strings.HasPrefix(full, filepath.Clean(s.ImagesDir)+string(filepath.Separator)) {
			continue
		}
		data, err := os.ReadFile(full)
		if err != nil || len(data) == 0 || len(data) > 2_000_000 {
			continue
		}
		desc := im.Title
		if desc == "" {
			desc = im.Caption
		}
		if desc == "" {
			desc = im.Alt
		}
		var sb strings.Builder
		if desc != "" {
			fmt.Fprintf(&sb, "%s\n", desc)
		}
		if im.Caption != "" && im.Caption != desc {
			fmt.Fprintf(&sb, "%s\n", im.Caption)
		}
		fmt.Fprintf(&sb, "Archivo: %s", im.RelPath)
		res.Content = append(res.Content, &mcp.TextContent{Text: sb.String()})
		res.Content = append(res.Content, &mcp.ImageContent{Data: data, MIMEType: mimeByExt(im.RelPath)})
		n++
	}
	if n == 0 {
		return nil
	}
	return res
}

type ImageOut struct {
	ImageID       int64    `json:"image_id"`
	VersionID     string   `json:"version_id"`
	RelPath       string   `json:"rel_path"`
	URLPath       string   `json:"url_path"`
	URL           string   `json:"url,omitempty"`
	Role          string   `json:"role"`
	Title         string   `json:"title,omitempty"`
	Credit        string   `json:"credit,omitempty"`
	Caption       string   `json:"caption,omitempty"`
	Alt           string   `json:"alt,omitempty"`
	Width         int      `json:"width,omitempty"`
	Height        int      `json:"height,omitempty"`
	SymbolMeaning string   `json:"symbol_meaning,omitempty"`
	Anchors       []string `json:"anchors,omitempty"`
	MatchLevel    string   `json:"match_level"`
}

func (s *Store) imagesForRef(ctx context.Context, r Ref, version string, limit int) []ImageOut {
	seen := map[int64]bool{}
	out := []ImageOut{}
	v1, v2 := r.V1, r.V2
	if r.ChapterOnly {
		v1, v2 = 1, 1<<30
	}
	query := func(exact bool) {
		cond := "o.anchor_verse IS NULL"
		if exact {
			cond = "o.anchor_verse BETWEEN ? AND ?"
		}
		q := `SELECT i.id, i.version_id, i.rel_path, i.role, COALESCE(i.title,''), COALESCE(i.credit,''),
			COALESCE(o.figcaption_text,''), COALESCE(o.alt_text,''), COALESCE(i.width,0), COALESCE(i.height,0),
			COALESCE(i.symbol_meaning,''), o.anchor_book, o.anchor_chapter, o.anchor_verse
			FROM image_occurrences o JOIN images i ON i.id=o.image_id
			WHERE o.anchor_book=? AND o.anchor_chapter BETWEEN ? AND ? AND ` + cond + `
			AND i.role NOT IN ('icon','ornament')`
		args := []any{r.Book, r.Ch1, r.Ch2}
		if exact {
			args = append(args, v1, v2)
		}
		if version != "" {
			q += " AND i.version_id=?"
			args = append(args, version)
		}
		q += " ORDER BY o.anchor_chapter, o.anchor_verse LIMIT ?"
		args = append(args, limit*3)
		rows, err := s.db.QueryContext(ctx, q, args...)
		if err != nil {
			return
		}
		defer rows.Close()
		for rows.Next() {
			var im ImageOut
			var ab sql.NullString
			var ac, av sql.NullInt64
			if err := rows.Scan(&im.ImageID, &im.VersionID, &im.RelPath, &im.Role, &im.Title, &im.Credit,
				&im.Caption, &im.Alt, &im.Width, &im.Height, &im.SymbolMeaning, &ab, &ac, &av); err != nil {
				continue
			}
			if seen[im.ImageID] {
				continue
			}
			seen[im.ImageID] = true
			if exact {
				im.MatchLevel = "exact"
			} else {
				im.MatchLevel = "chapter"
			}
			if im.Caption == "" {
				im.Caption = im.Alt
			}
			if ab.Valid && ac.Valid {
				s2 := fmt.Sprintf("%s %d", ab.String, ac.Int64)
				if av.Valid {
					s2 += fmt.Sprintf(":%d", av.Int64)
				}
				im.Anchors = []string{s2}
			}
			im.URLPath, im.URL = s.imageURLs(im.RelPath)
			out = append(out, im)
			if len(out) >= limit {
				return
			}
		}
	}
	query(true)
	if len(out) < limit {
		query(false)
	}
	return out
}

// ---------- librero_get_related ----------

type GetRelatedInput struct {
	Ref         string `json:"ref" jsonschema:"Referencia bíblica ancla: Gn 12:1-3, Juan 3:16"`
	Limit       int    `json:"limit,omitempty" jsonschema:"Máximo por sección (default 20, máx 50)"`
	EmbedImages bool   `json:"embed_images,omitempty" jsonschema:"Si es true, adjunta las imágenes como bloques ImageContent MCP además de la salida estructurada (máx 3, 2MB c/u)"`
}

type CrossOut struct {
	ToBook       string `json:"to_book"`
	ToChapter    int    `json:"to_chapter"`
	ToVerseStart int    `json:"to_verse_start"`
	ToVerseEnd   int    `json:"to_verse_end"`
	Origin       string `json:"origin"`
	FromVersion  string `json:"from_version,omitempty"`
}

type RelatedArticle struct {
	Version string `json:"version_id"`
	Title   string `json:"title"`
	Kind    string `json:"kind"`
	Anchor  string `json:"anchor,omitempty"`
	Snippet string `json:"snippet,omitempty"`
	HasBody bool   `json:"has_body"`
}

type GetRelatedOutput struct {
	Ref            string           `json:"ref"`
	CrossRefs      []CrossOut       `json:"cross_refs"`
	Articles       []RelatedArticle `json:"articles"`
	Images         []ImageOut       `json:"images"`
	HasMoreCrosses bool             `json:"has_more_cross_refs"`
}

func (s *Store) GetRelated(ctx context.Context, req *mcp.CallToolRequest, in GetRelatedInput) (*mcp.CallToolResult, GetRelatedOutput, error) {
	r, err := ParseRef(in.Ref)
	if err != nil {
		return nil, GetRelatedOutput{}, err
	}
	if err := s.validateRef(r); err != nil {
		return nil, GetRelatedOutput{}, err
	}
	limit := clampLimit(in.Limit, 20)
	out := GetRelatedOutput{Ref: r.String(), CrossRefs: []CrossOut{}, Articles: []RelatedArticle{}, Images: []ImageOut{}}
	// cross refs desde el verso (o capitulo si ref es de capitulo)
	var rows *sql.Rows
	if r.ChapterOnly {
		rows, err = s.db.QueryContext(ctx,
			"SELECT to_book,to_chapter,to_verse_start,to_verse_end,origin,COALESCE(from_version,'') FROM cross_refs WHERE from_book=? AND from_chapter=? ORDER BY origin, to_book, to_chapter LIMIT ?",
			r.Book, r.Ch1, limit+1)
	} else {
		rows, err = s.db.QueryContext(ctx,
			"SELECT to_book,to_chapter,to_verse_start,to_verse_end,origin,COALESCE(from_version,'') FROM cross_refs WHERE from_book=? AND from_chapter=? AND from_verse BETWEEN ? AND ? ORDER BY origin, to_book, to_chapter LIMIT ?",
			r.Book, r.Ch1, r.V1, r.V2, limit+1)
	}
	if err != nil {
		return nil, GetRelatedOutput{}, err
	}
	for rows.Next() && len(out.CrossRefs) <= limit {
		var co CrossOut
		if err := rows.Scan(&co.ToBook, &co.ToChapter, &co.ToVerseStart, &co.ToVerseEnd, &co.Origin, &co.FromVersion); err == nil {
			out.CrossRefs = append(out.CrossRefs, co)
		}
	}
	rows.Close()
	if len(out.CrossRefs) > limit {
		out.CrossRefs = out.CrossRefs[:limit]
		out.HasMoreCrosses = true
	}
	// articulos anclados
	v1, v2 := r.V1, r.V2
	if r.ChapterOnly {
		v1, v2 = 1, 1<<30
	}
	arows, err := s.db.QueryContext(ctx,
		`SELECT a.version_id, a.title, a.kind, ar.book_usfm, ar.chapter, ar.verse_start,
		        substr(COALESCE(a.body,''),1,320), a.body IS NOT NULL
		 FROM article_refs ar JOIN articles a ON a.id=ar.article_id
		 WHERE ar.book_usfm=? AND ar.chapter BETWEEN ? AND ?
		   AND (ar.verse_start IS NULL OR ar.verse_start BETWEEN ? AND ?)
		 ORDER BY ar.verse_start IS NULL, ar.chapter, ar.verse_start LIMIT ?`,
		r.Book, r.Ch1, r.Ch2, v1, v2, limit)
	if err == nil {
		for arows.Next() {
			var ra RelatedArticle
			var bk string
			var ch, vs sql.NullInt64
			var snip string
			if err := arows.Scan(&ra.Version, &ra.Title, &ra.Kind, &bk, &ch, &vs, &snip, &ra.HasBody); err == nil {
				anchor := fmt.Sprintf("%s %d", bk, ch.Int64)
				if vs.Valid {
					anchor += fmt.Sprintf(":%d", vs.Int64)
				}
				ra.Anchor = anchor
				ra.Snippet = snip
				out.Articles = append(out.Articles, ra)
			}
		}
		arows.Close()
	}
	out.Images = s.imagesForRef(ctx, r, "", limit)
	if in.EmbedImages {
		return s.embedImages(out.Images, 3), out, nil
	}
	return nil, out, nil
}

// ---------- librero_search_images ----------

type SearchImagesInput struct {
	Query       string `json:"query,omitempty" jsonschema:"Texto a buscar en títulos/captions/OCR de imágenes, p. ej. \"mapa viajes Abraham\", \"torre de Babel\""`
	Ref         string `json:"ref,omitempty" jsonschema:"Referencia para imágenes ancladas exactas/de capítulo, p. ej. Gn 12:9. Alternativa a query"`
	Version     string `json:"version,omitempty" jsonschema:"Filtrar por version_id (BEE, NVI-EST...). Vacío = todas"`
	Limit       int    `json:"limit,omitempty" jsonschema:"Máximo de imágenes (default 10, máx 50)"`
	EmbedImages bool   `json:"embed_images,omitempty" jsonschema:"Si es true, adjunta las imágenes como bloques ImageContent MCP además de la salida estructurada (máx 3, 2MB c/u)"`
}

type SearchImagesOutput struct {
	Images []ImageOut `json:"images"`
	Count  int        `json:"count"`
}

func (s *Store) SearchImages(ctx context.Context, req *mcp.CallToolRequest, in SearchImagesInput) (*mcp.CallToolResult, SearchImagesOutput, error) {
	if err := s.versionOK(in.Version); err != nil {
		return nil, SearchImagesOutput{}, err
	}
	limit := clampLimit(in.Limit, 10)
	out := SearchImagesOutput{Images: []ImageOut{}}
	if in.Ref != "" {
		r, err := ParseRef(in.Ref)
		if err != nil {
			return nil, SearchImagesOutput{}, err
		}
		if err := s.validateRef(r); err != nil {
			return nil, SearchImagesOutput{}, err
		}
		out.Images = s.imagesForRef(ctx, r, in.Version, limit)
		out.Count = len(out.Images)
		if in.EmbedImages {
			return s.embedImages(out.Images, 3), out, nil
		}
		return nil, out, nil
	}
	if strings.TrimSpace(in.Query) == "" {
		return nil, SearchImagesOutput{}, fmt.Errorf("indica query (texto) o ref (referencia bíblica): p. ej. query=\"mapa del éxodo\" o ref=\"Gn 12:9\"")
	}
	toks := []string{}
	seen := map[string]bool{}
	for _, w := range strings.FieldsFunc(fold(in.Query), func(r rune) bool { return !unicode.IsLetter(r) }) {
		if len(w) >= 2 && !stopwords[w] && !seen[w] {
			seen[w] = true
			toks = append(toks, w)
		}
	}
	if len(toks) == 0 {
		return nil, SearchImagesOutput{}, fmt.Errorf("la consulta %q no contiene términos buscables", in.Query)
	}
	verClause := ""
	var verArgs []any
	if in.Version != "" {
		verClause = " AND f.version_id = ?"
		verArgs = []any{in.Version}
	}
	for _, mode := range []bool{true, false} { // AND primero, OR expandido si vacio
		match := matchExpr(toks, mode)
		if !mode {
			match = matchExpr(s.expandTerms(in.Query), false)
		}
		q := `SELECT i.id, i.version_id, i.rel_path, i.role, COALESCE(i.title,''), COALESCE(i.credit,''),
			COALESCE(f.figcaption_text,''), COALESCE(f.alt_text,''), COALESCE(i.width,0), COALESCE(i.height,0),
			COALESCE(i.symbol_meaning,''), f.anchor_refs, bm25(images_fts, 10.0, 8.0, 6.0, 2.0, 1.0)
			FROM images_fts f JOIN images i ON i.id=f.image_id
			WHERE images_fts MATCH ?` + verClause + ` ORDER BY bm25(images_fts, 10.0, 8.0, 6.0, 2.0, 1.0) LIMIT ?`
		args := append([]any{match}, append(verArgs, limit)...)
		rows, err := s.db.QueryContext(ctx, q, args...)
		if err != nil {
			continue
		}
		for rows.Next() {
			var im ImageOut
			var anchors string
			var score float64
			if err := rows.Scan(&im.ImageID, &im.VersionID, &im.RelPath, &im.Role, &im.Title, &im.Credit,
				&im.Caption, &im.Alt, &im.Width, &im.Height, &im.SymbolMeaning, &anchors, &score); err != nil {
				continue
			}
			im.MatchLevel = "fts"
			im.URLPath, im.URL = s.imageURLs(im.RelPath)
			if anchors != "" {
				im.Anchors = strings.Split(anchors, "; ")
			}
			if im.Caption == "" {
				im.Caption = im.Alt
			}
			out.Images = append(out.Images, im)
		}
		rows.Close()
		if len(out.Images) > 0 {
			break
		}
	}
	out.Count = len(out.Images)
	if in.EmbedImages {
		return s.embedImages(out.Images, 3), out, nil
	}
	return nil, out, nil
}

func registerTools(srv *mcp.Server, st *Store) {
	mcp.AddTool(srv, readOnlyTool("librero_search", "Busca en versículos, notas de estudio, artículos e imágenes por texto o tema vago (p. ej. \"versículos sobre el amor\"). Expande el término con léxico temático y formas léxicas del corpus. Devuelve hits con versión, referencia y snippet; cita siempre libro+capítulo+verso y versión."), st.SearchText)
	mcp.AddTool(srv, readOnlyTool("librero_get_passage", "Devuelve el texto exacto de una referencia (\"Gn 12:1-5\", \"Juan 3:16\", \"Salmo 51\") en una o varias versiones, con headings del capítulo. Úsalo para citar palabra por palabra."), st.GetPassage)
	mcp.AddTool(srv, readOnlyTool("librero_get_notes", "Devuelve las notas de estudio (comentario, pie, endnote, tipos patrísticos...) de una referencia, separadas por nota y atribuidas a su versión. Filtra por version o note_type."), st.GetNotes)
	mcp.AddTool(srv, readOnlyTool("librero_get_related", "Para una referencia: referencias cruzadas salientes (con origen: parseo de la edición u OpenBible), artículos anclados al pasaje e imágenes ancladas exactas o de capítulo (con url_path y url si el servidor HTTP tiene base pública; embed_images=true adjunta el binario como ImageContent)."), st.GetRelated)
	mcp.AddTool(srv, readOnlyTool("librero_search_images", "Busca imágenes/mapas por texto (título, caption, alt, OCR) o por referencia anclada. Devuelve rel_path, url_path y url absoluta si está configurada, título, caption, rol y anclas. Para mostrar la imagen en markdown usa url si existe; si no, url_path resuelta contra el origen del servidor MCP. embed_images=true adjunta el binario como ImageContent. Excluye iconos/reglas decorativos."), st.SearchImages)
}
