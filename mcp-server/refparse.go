package main

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
)

// Ref is a parsed scripture reference. Verse fields are 1-based; zero means
// "whole chapter" on that side. ChapterOnly marks "Book ch" or "Book ch-ch".
type Ref struct {
	Book        string
	Ch1         int
	V1          int
	Ch2         int
	V2          int
	ChapterOnly bool
}

func (r Ref) String() string {
	if r.ChapterOnly {
		if r.Ch2 > 0 && r.Ch2 != r.Ch1 {
			return fmt.Sprintf("%s %d-%d", r.Book, r.Ch1, r.Ch2)
		}
		return fmt.Sprintf("%s %d", r.Book, r.Ch1)
	}
	if r.Ch2 > 0 && r.Ch2 != r.Ch1 {
		return fmt.Sprintf("%s %d:%d-%d:%d", r.Book, r.Ch1, r.V1, r.Ch2, r.V2)
	}
	if r.V2 > r.V1 {
		return fmt.Sprintf("%s %d:%d-%d", r.Book, r.Ch1, r.V1, r.V2)
	}
	return fmt.Sprintf("%s %d:%d", r.Book, r.Ch1, r.V1)
}

var bookOrder = []string{
	"GEN", "EXO", "LEV", "NUM", "DEU", "JOS", "JDG", "RUT", "1SA", "2SA", "1KI", "2KI", "1CH", "2CH", "EZR", "NEH", "EST", "JOB", "PSA", "PRO", "ECC", "SNG", "ISA", "JER", "LAM", "EZK", "DAN", "HOS", "JOL", "AMO", "OBA", "JON", "MIC", "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL", "MAT", "MRK", "LUK", "JHN", "ACT", "ROM", "1CO", "2CO", "GAL", "EPH", "PHP", "COL", "1TH", "2TH", "1TI", "2TI", "TIT", "PHM", "HEB", "JAS", "1PE", "2PE", "1JN", "2JN", "3JN", "JUD", "REV",
}

var bookNamesES = []string{
	"Génesis", "Éxodo", "Levítico", "Números", "Deuteronomio", "Josué", "Jueces", "Rut",
	"1 Samuel", "2 Samuel", "1 Reyes", "2 Reyes", "1 Crónicas", "2 Crónicas", "Esdras", "Nehemías",
	"Ester", "Job", "Salmos", "Proverbios", "Eclesiastés", "Cantares", "Isaías", "Jeremías",
	"Lamentaciones", "Ezequiel", "Daniel", "Oseas", "Joel", "Amós", "Abdías", "Jonás",
	"Miqueas", "Nahúm", "Habacuc", "Sofonías", "Hageo", "Zacarías", "Malaquías", "Mateo",
	"Marcos", "Lucas", "Juan", "Hechos", "Romanos", "1 Corintios", "2 Corintios", "Gálatas",
	"Efesios", "Filipenses", "Colosenses", "1 Tesalonicenses", "2 Tesalonicenses", "1 Timoteo",
	"2 Timoteo", "Tito", "Filemón", "Hebreos", "Santiago", "1 Pedro", "2 Pedro", "1 Juan",
	"2 Juan", "3 Juan", "Judas", "Apocalipsis",
}

var accentMap = map[rune]rune{
	'á': 'a', 'é': 'e', 'í': 'i', 'ó': 'o', 'ú': 'u', 'ü': 'u', 'ñ': 'n',
	'Á': 'a', 'É': 'e', 'Í': 'i', 'Ó': 'o', 'Ú': 'u', 'Ü': 'u', 'Ñ': 'n',
}

// fold lowercases and strips Spanish diacritics (matches procesado/citations.py).
func fold(s string) string {
	s = strings.ToLower(s)
	return strings.Map(func(r rune) rune {
		if v, ok := accentMap[r]; ok {
			return v
		}
		return r
	}, s)
}

var bookTokens = buildBookTokens()

func buildBookTokens() map[string]string {
	m := map[string]string{}
	for i, code := range bookOrder {
		m[strings.ToLower(code)] = code
		m[fold(bookNamesES[i])] = code
	}
	plain := map[string]string{
		"gn": "GEN", "gen": "GEN", "ge": "GEN",
		"ex": "EXO", "exo": "EXO",
		"lv": "LEV", "lev": "LEV",
		"nm": "NUM", "num": "NUM", "nu": "NUM",
		"dt": "DEU", "deu": "DEU",
		"jos": "JOS",
		"jue": "JDG", "jdg": "JDG",
		"rut": "RUT",
		"ezr": "EZR", "esd": "EZR",
		"neh": "NEH",
		"est": "EST",
		"job": "JOB",
		"ps":  "PSA", "sal": "PSA", "salmo": "PSA",
		"pro": "PRO", "prov": "PRO",
		"ecc": "ECC", "ecl": "ECC",
		"sng": "SNG", "cnt": "SNG", "cant": "SNG", "so": "SNG",
		"isa": "ISA", "is": "ISA",
		"jer": "JER", "jr": "JER",
		"lam": "LAM", "lm": "LAM",
		"ezk": "EZK", "ezq": "EZK", "ez": "EZK",
		"dan": "DAN", "dn": "DAN",
		"hos": "HOS", "ose": "HOS", "os": "HOS",
		"jol": "JOL", "jl": "JOL",
		"amo": "AMO", "am": "AMO",
		"oba": "OBA", "obad": "OBA", "abd": "OBA",
		"jon": "JON",
		"mic": "MIC", "miq": "MIC",
		"nah": "NAM", "nahum": "NAM",
		"hab": "HAB",
		"zep": "ZEP", "sof": "ZEP",
		"hag": "HAG",
		"zac": "ZEC",
		"mal": "MAL",
		"mat": "MAT", "mt": "MAT",
		"mrk": "MRK", "mc": "MRK",
		"luk": "LUK", "lc": "LUK",
		"jhn": "JHN", "jn": "JHN",
		"act": "ACT", "hch": "ACT",
		"rom": "ROM", "ro": "ROM", "rm": "ROM",
		"gal": "GAL", "gl": "GAL",
		"eph": "EPH", "ef": "EPH",
		"php": "PHP", "flp": "PHP", "fil": "PHP",
		"col": "COL",
		"tit": "TIT",
		"heb": "HEB", "he": "HEB", "hb": "HEB",
		"jas": "JAS", "stg": "JAS", "sant": "JAS",
		"jud": "JUD", "jds": "JUD",
		"rev": "REV", "ap": "REV", "apoc": "REV",
		"phm": "PHM", "flm": "PHM",
	}
	for k, v := range plain {
		m[k] = v
	}
	groups := []struct {
		codes [2]string
		stems []string
	}{
		{[2]string{"1SA", "2SA"}, []string{"s", "sa", "sam", "sm", "samuel"}},
		{[2]string{"1KI", "2KI"}, []string{"r", "ki", "re", "rey", "reyes"}},
		{[2]string{"1CH", "2CH"}, []string{"cr", "ch", "chr", "cronicas"}},
		{[2]string{"1CO", "2CO"}, []string{"co", "cor", "corintios"}},
		{[2]string{"1TH", "2TH"}, []string{"ts", "te", "tes", "tesalonicenses"}},
		{[2]string{"1TI", "2TI"}, []string{"ti", "tm", "tim", "timoteo"}},
		{[2]string{"1PE", "2PE"}, []string{"p", "pe", "pd", "pedro"}},
		{[2]string{"1JN", "2JN"}, []string{"j", "jn", "juan"}},
	}
	for _, g := range groups {
		for i, pref := range []string{"1", "2"} {
			for _, stem := range g.stems {
				m[pref+stem] = g.codes[i]
				m[pref+" "+stem] = g.codes[i]
			}
		}
	}
	m["3jn"] = "3JN"
	m["3 jn"] = "3JN"
	m["3j"] = "3JN"
	m["3 juan"] = "3JN"
	return m
}

var (
	refReGeneral = regexp.MustCompile(`^(.+?)\s+(\d{1,3})(?:\s*[:.]\s*(\d{1,3}))?(?:\s*-\s*(?:(\d{1,3})\s*[:.]\s*)?(\d{1,3}))?$`)
	refReUSFM    = regexp.MustCompile(`^([123]?[a-z]{3})\.(\d{1,3})\.(\d{1,3})(?:-([123]?[a-z]{3})\.(\d{1,3})\.(\d{1,3}))?$`)
)

func atoi(s string) int {
	n, _ := strconv.Atoi(s)
	return n
}

// ParseRef parses "Gn 12:1-5", "Juan 3:16", "Salmo 51", "1 Corintios 15:21",
// "Gn 12:1-13:8", "GEN.12.1" (folded, case/diacritic-insensitive).
func ParseRef(input string) (Ref, error) {
	s := fold(strings.TrimSpace(input))
	s = strings.NewReplacer("–", "-", "—", "-", "  ", " ").Replace(s)
	s = strings.TrimSpace(s)

	if m := refReUSFM.FindStringSubmatch(s); m != nil {
		code, ok := bookTokens[m[1]]
		if !ok {
			return Ref{}, refErr(input)
		}
		r := Ref{Book: code, Ch1: atoi(m[2]), V1: atoi(m[3]), Ch2: atoi(m[2]), V2: atoi(m[3])}
		if m[4] != "" {
			code2, ok2 := bookTokens[m[4]]
			if !ok2 || code2 != code {
				return Ref{}, refErr(input)
			}
			r.Ch2, r.V2 = atoi(m[5]), atoi(m[6])
		}
		return r, nil
	}

	m := refReGeneral.FindStringSubmatch(s)
	if m == nil {
		return Ref{}, refErr(input)
	}
	bookTok := strings.TrimSpace(strings.TrimSuffix(m[1], "."))
	code, ok := bookTokens[bookTok]
	if !ok {
		return Ref{}, refErr(input)
	}
	r := Ref{Book: code, Ch1: atoi(m[2]), Ch2: atoi(m[2])}
	v1, v2, ch2 := atoi(m[3]), atoi(m[5]), atoi(m[4])
	switch {
	case m[3] == "" && m[5] == "":
		r.ChapterOnly = true
	case m[3] == "" && ch2 == 0:
		r.ChapterOnly = true
		r.Ch2 = v2
	case ch2 > 0:
		r.V1, r.Ch2, r.V2 = v1, ch2, v2
	default:
		r.V1 = v1
		if v2 > 0 {
			r.V2 = v2
		} else {
			r.V2 = v1
		}
	}
	return r, nil
}

func refErr(input string) error {
	return fmt.Errorf("referencia no reconocida %q: usa formatos como \"Gn 12:1-5\", \"Juan 3:16\", \"Salmo 51\", \"1 Corintios 15:21\" o \"GEN.12.1\"", input)
}

// --- Spanish light stemming (port of procesado/build_db.py stem_es) ---

var stemSuffixes = []string{
	"amientos", "amiento", "aciones", "acion", "adores", "adoras", "adora", "ador",
	"idades", "idad", "ancia", "encias", "encia", "imiento", "miento", "able", "ible",
	"antes", "ando", "iendo", "aron", "aban", "ados", "adas", "ado", "ada", "idos", "idas",
	"ido", "ida", "aba", "ais", "eis", "or", "ora", "ores", "ar", "er", "ir",
	"as", "os", "es", "a", "o", "e", "s",
}

func stemES(w string) string {
	w = fold(w)
	if len(w) <= 3 {
		return w
	}
	for _, suf := range stemSuffixes {
		if strings.HasSuffix(w, suf) && len(w)-len(suf) >= 2 {
			w = w[:len(w)-len(suf)]
			break
		}
	}
	if len(w) > 3 {
		last := w[len(w)-1]
		if last == 'a' || last == 'e' || last == 'o' {
			w = w[:len(w)-1]
		}
	}
	return w
}
