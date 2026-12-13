package main

import "testing"

func TestParseRef(t *testing.T) {
	cases := []struct {
		in   string
		want Ref
	}{
		{"Gn 12:1-5", Ref{Book: "GEN", Ch1: 12, V1: 1, Ch2: 12, V2: 5}},
		{"Juan 3:16", Ref{Book: "JHN", Ch1: 3, V1: 16, Ch2: 3, V2: 16}},
		{"Salmo 51", Ref{Book: "PSA", Ch1: 51, Ch2: 51, ChapterOnly: true}},
		{"1 Corintios 15:21", Ref{Book: "1CO", Ch1: 15, V1: 21, Ch2: 15, V2: 21}},
		{"GEN.12.1", Ref{Book: "GEN", Ch1: 12, V1: 1, Ch2: 12, V2: 1}},
		{"Gn 12:1-13:8", Ref{Book: "GEN", Ch1: 12, V1: 1, Ch2: 13, V2: 8}},
		{"Gn 12-13", Ref{Book: "GEN", Ch1: 12, Ch2: 13, ChapterOnly: true}},
		{"génesis 1:1", Ref{Book: "GEN", Ch1: 1, V1: 1, Ch2: 1, V2: 1}},
		{"1 S 6:12", Ref{Book: "1SA", Ch1: 6, V1: 12, Ch2: 6, V2: 12}},
		{"Ro 5.12", Ref{Book: "ROM", Ch1: 5, V1: 12, Ch2: 5, V2: 12}},
	}
	for _, c := range cases {
		got, err := ParseRef(c.in)
		if err != nil {
			t.Errorf("%q: error inesperado %v", c.in, err)
			continue
		}
		if got != c.want {
			t.Errorf("%q: got %+v want %+v", c.in, got, c.want)
		}
	}
	for _, bad := range []string{"", "Gn", "12:1", "Foo 1:1", "Juan"} {
		if _, err := ParseRef(bad); err == nil {
			t.Errorf("%q: se esperaba error", bad)
		}
	}
}

func TestStemES(t *testing.T) {
	for _, c := range [][2]string{
		{"amando", "am"}, {"amar", "am"}, {"amor", "am"}, {"amó", "amo"}, // len<=3: igual que stem_es en build_db.py
		{"viajes", "viaj"}, {"viaje", "viaj"},
	} {
		if got := stemES(c[0]); got != c[1] {
			t.Errorf("stemES(%q)=%q want %q", c[0], got, c[1])
		}
	}
}
