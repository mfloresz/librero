BIN     := librero-mcp
VERSION ?= dev
LDFLAGS := -s -w -X main.Version=$(VERSION)

.PHONY: build linux-arm64 linux-armv7 all compress test vet run clean

build:
	CGO_ENABLED=0 go build -trimpath -ldflags="$(LDFLAGS)" -o bin/$(BIN)-linux-amd64-$(VERSION) .

linux-arm64:
	CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -ldflags="$(LDFLAGS)" -o bin/$(BIN)-linux-arm64-$(VERSION) .

linux-armv7:
	CGO_ENABLED=0 GOOS=linux GOARCH=arm GOARM=7 go build -trimpath -ldflags="$(LDFLAGS)" -o bin/$(BIN)-linux-armv7-$(VERSION) .

## all: Compila para todas las plataformas linux
all: build linux-arm64 linux-armv7

## compress: Comprime los binarios con UPX (máxima compresión)
compress:
	@echo "Comprimiendo binarios con UPX..."
	@if command -v upx >/dev/null 2>&1; then \
		upx --best --lzma bin/$(BIN)-*; \
		echo "Compresión completada"; \
		ls -lh bin/; \
	else \
		echo "Error: UPX no está instalado. Instálalo con: apt install upx-ucl o brew install upx"; \
		exit 1; \
	fi

test:
	go test ./...

vet:
	go vet ./...

## run: Levanta el MCP por HTTP en ADDR (default 127.0.0.1:8080) contra ../procesado/librero.db
run:
	./bin/$(BIN)-linux-amd64-$(VERSION) --transport http --addr $(or $(ADDR),127.0.0.1:8080) --db ../procesado/librero.db

clean:
	rm -f bin/$(BIN)-*
