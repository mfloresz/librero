package main

import (
	"context"
	"database/sql"
	"flag"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	_ "modernc.org/sqlite"
)

// Version se inyecta en release con -ldflags "-X main.Version=..." (Makefile/CI).
var Version = "0.1.0"

func findDB(flagDB string) string {
	if flagDB != "" {
		return flagDB
	}
	if env := os.Getenv("LIBRERO_DB"); env != "" {
		return env
	}
	for _, c := range []string{"procesado/librero.db", "../procesado/librero.db", "librero.db"} {
		if _, err := os.Stat(c); err == nil {
			return c
		}
	}
	return "procesado/librero.db"
}

func buildServer(st *Store) *mcp.Server {
	srv := mcp.NewServer(&mcp.Implementation{Name: "librero", Version: Version}, &mcp.ServerOptions{
		Instructions: "Servidor MCP de Biblias en español (19 versiones: texto, Biblias de estudio, " +
			"notas patrísticas, artículos, referencias cruzadas e imágenes/mapas). " +
			"Cita siempre libro+capítulo+verso y versión (p. ej. «en ti serán benditas todas las familias» — Gn 12:3 RVR1960). " +
			"Usa librero_search para consultas vagas o temáticas, librero_get_passage para texto exacto, " +
			"librero_get_notes para comentarios de estudio, librero_get_related para referencias cruzadas y artículos, " +
			"y librero_search_images para mapas e imágenes. Las referencias se escriben como \"Gn 12:1-5\", \"Juan 3:16\" o \"GEN.12.1\". " +
			"Para mostrar una imagen en markdown usa el campo url si viene; si no, resuelve url_path contra el origen del servidor MCP (nunca inventes rutas relativas). " +
			"Si el cliente renderiza bloques ImageContent, pide embed_images=true en lugar de referenciar rutas.",
	})
	registerTools(srv, st)
	return srv
}

func imagesHandler(dir string) http.Handler {
	root, _ := filepath.Abs(dir)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rel := strings.TrimPrefix(r.URL.Path, "/images/")
		clean := filepath.Clean(string(filepath.Separator) + rel)
		full := filepath.Join(root, clean)
		if full != root && !strings.HasPrefix(full, root+string(filepath.Separator)) {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		http.ServeFile(w, r, full)
	})
}

func main() {
	log.SetOutput(os.Stderr)
	dbFlag := flag.String("db", "", "ruta a librero.db (default: $LIBRERO_DB o procesado/librero.db)")
	transport := flag.String("transport", envOr("LIBRERO_TRANSPORT", "stdio"), "stdio | http")
	addr := flag.String("addr", "127.0.0.1:8080", "dirección HTTP host:puerto (loopback por defecto)")
	portFlag := flag.String("port", "", "puerto HTTP (atajo; conserva el host de --addr)")
	publicBase := flag.String("public-base-url", envOr("LIBRERO_PUBLIC_BASE_URL", ""), "base pública del servidor HTTP, p. ej. http://127.0.0.1:8080 (para URLs absolutas de imágenes)")
	flag.Parse()

	// Precedencia de puerto: --port > --addr > $LIBRERO_ADDR > $PORT > default.
	addrVal := *addr
	visited := map[string]bool{}
	flag.Visit(func(f *flag.Flag) { visited[f.Name] = true })
	if *portFlag != "" {
		host := addrVal
		if i := strings.LastIndex(addrVal, ":"); i > 0 {
			host = addrVal[:i]
		}
		addrVal = host + ":" + *portFlag
	} else if !visited["addr"] {
		if v := os.Getenv("LIBRERO_ADDR"); v != "" {
			addrVal = v
		} else if p := os.Getenv("PORT"); p != "" {
			addrVal = "127.0.0.1:" + p
		}
	}
	_ = visited

	dbPath := findDB(*dbFlag)
	absDB, err := filepath.Abs(dbPath)
	if err != nil {
		log.Fatalf("ruta db: %v", err)
	}
	if _, err := os.Stat(absDB); err != nil {
		log.Fatalf("no se encuentra la base %s: compílala con procesado/build_db.py o usa --db / LIBRERO_DB", absDB)
	}
	dsn := (&url.URL{Scheme: "file", Path: absDB, RawQuery: "mode=ro"}).String()
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		log.Fatalf("abrir sqlite: %v", err)
	}
	defer db.Close()
	db.SetMaxOpenConns(4)
	if err := db.Ping(); err != nil {
		log.Fatalf("ping db: %v", err)
	}
	st, err := loadStore(db)
	if err != nil {
		log.Fatalf("cargar metadatos: %v", err)
	}
	st.ImagesDir = filepath.Join(filepath.Dir(absDB), "images")
	st.PublicBase = strings.TrimSuffix(*publicBase, "/")
	log.Printf("librero: db=%s versiones=%d", absDB, len(st.versions))

	srv := buildServer(st)
	switch *transport {
	case "stdio":
		if err := srv.Run(context.Background(), &mcp.StdioTransport{}); err != nil {
			log.Fatalf("stdio: %v", err)
		}
	case "http":
		imagesDir := filepath.Join(filepath.Dir(absDB), "images")
		handler := mcp.NewStreamableHTTPHandler(func(r *http.Request) *mcp.Server { return srv },
			&mcp.StreamableHTTPOptions{Stateless: true, JSONResponse: true})
		mux := http.NewServeMux()
		mux.Handle("/mcp", handler)
		mux.Handle("/images/", imagesHandler(imagesDir))
		mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Type", "text/plain")
			fmt.Fprintln(w, "ok")
		})
		log.Printf("librero http en %s (mcp=/mcp images=%s)", addrVal, imagesDir)
		if err := http.ListenAndServe(addrVal, mux); err != nil {
			log.Fatalf("http: %v", err)
		}
	default:
		log.Fatalf("transport %q inválido: usa stdio o http", *transport)
	}
}

func envOr(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}
