# librero-mcp — servidor MCP de Biblias (Go, puro)

Servidor MCP en Go **sin cgo** (`CGO_ENABLED=0`) sobre la DB canónica
`procesado/librero.db` (SQLite, apertura read-only). SDK oficial
`github.com/modelcontextprotocol/go-sdk` + `modernc.org/sqlite`.

## Compilar

```bash
cd mcp-server
make build                 # bin/librero-mcp-linux-amd64-dev
make linux-armv7           # bin/librero-mcp-linux-armv7-dev (GOARCH=arm GOARM=7)
make linux-arm64           # bin/librero-mcp-linux-arm64-dev
make all && make compress  # + UPX --best --lzma, patrón de Keryx/app-manager
go test ./...
```

Releases: tag `v*` → `.github/workflows/build.yml` compila las 3
arquitecturas, comprime con UPX y publica los assets. Ver
[GUIA-APP-MANAGER.md](GUIA-APP-MANAGER.md) para levantar el HTTP con
AP Manager en un dispositivo (armv7 incluido).

## Ejecutar

```bash
# stdio (default, para clientes locales)
./librero-mcp
./librero-mcp --db ../procesado/librero.db

# HTTP streamable (stateless, JSON) en loopback
./librero-mcp --transport http --addr 127.0.0.1:8080
#   POST /mcp        herramientas MCP
#   GET  /images/    archivos de imagen (rel_path de las tools), anti-traversal
#   GET  /healthz    "ok"
```

Flags/env: `--db` (`$LIBRERO_DB`), `--transport` (`$LIBRERO_TRANSPORT`:
`stdio|http`), `--addr`/`--port` (precedencia `--port` > `--addr` >
`$LIBRERO_ADDR` > `$PORT`, default `127.0.0.1:8080`), `--public-base-url`
(`$LIBRERO_PUBLIC_BASE_URL`, p. ej. `http://127.0.0.1:8080`) para emitir
URLs absolutas de imágenes en modo HTTP.
La DB se busca en `procesado/librero.db` o `../procesado/librero.db`.
Logs solo a stderr (stdio-safe).

## Configuración en clientes

```json
{ "mcpServers": { "librero": { "command": "/ruta/mcp-server/librero-mcp",
  "args": ["--db", "/ruta/procesado/librero.db"] } } }
```

OpenCode (opencode.json): servir con el mismo binario como
`type: "local"`, `command: ["./mcp-server/librero-mcp"]`, o por HTTP
levantando antes `--transport http` y apuntando la URL a `http://127.0.0.1:8080/mcp`.

## Tools (todas read-only, idempotentes)

| Tool | Uso |
|---|---|
| `librero_search` | Búsqueda vaga/temática en versículos, notas, artículos e imágenes (expansión por `topic_terms` + `word_forms`, ranking BM25 sobre FTS5). |
| `librero_get_passage` | Texto exacto de una cita (`"Gn 12:1-5"`, `"Juan 3:16"`, `"Salmo 51"`) en 1+ versiones, con headings. |
| `librero_get_notes` | Notas de estudio de un pasaje separadas por fila, filtrables por versión y por `note_type` (patrísticas: filologica…teologica). |
| `librero_get_related` | Referencias cruzadas salientes (con origen), artículos anclados e imágenes ancladas exactas/de capítulo. |
| `librero_search_images` | Mapas/imágenes por texto (título/caption/alt/OCR, p. ej. `"viajes Abraham"`) o por cita anclada. Devuelve `rel_path`, `url_path` (`/images/<rel>`) y `url` absoluta si hay `--public-base-url`. Con `embed_images=true` adjunta el binario como bloques `ImageContent` (máx 3, 2MB c/u). |

Citas: el servidor devuelve siempre `version_id + book_usfm + chapter + verse`;
el cliente debe citar así (p. ej. Gn 12:3 RVR1960) y nunca parafrasear como cita textual.
