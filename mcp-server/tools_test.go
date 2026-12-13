package main

import "testing"

func TestImageURLs(t *testing.T) {
	s := &Store{}
	p, abs := s.imageURLs("NVI-EST/x.jpeg")
	if p != "/images/NVI-EST/x.jpeg" || abs != "" {
		t.Fatalf("sin base: path=%q abs=%q", p, abs)
	}
	s.PublicBase = "http://127.0.0.1:8080/"
	_, abs = s.imageURLs("NVI-EST/x.jpeg")
	if abs != "http://127.0.0.1:8080/images/NVI-EST/x.jpeg" {
		t.Fatalf("con base: abs=%q", abs)
	}
	if mimeByExt("a.PNG") != "image/png" || mimeByExt("a.jpg") != "image/jpeg" {
		t.Fatal("mimeByExt mal")
	}
}
