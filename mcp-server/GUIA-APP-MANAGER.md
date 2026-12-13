# Guía: levantar librero-mcp por HTTP con AP Manager

AP Manager descarga, instala y arranca binarios desde las **releases** de
GitHub. El workflow de este repo (`.github/workflows/build.yml`, al crear un
tag `v*`) publica assets ejecutables crudos (comprimidos con UPX) con el
patrón que AP Manager espera:

```
librero-mcp-linux-amd64-v0.1.0
librero-mcp-linux-arm64-v0.1.0
librero-mcp-linux-armv7-v0.1.0
```

AP Manager los encuentra por prefijo (`librero-mcp-linux-armv7…`) e instala
el ejecutable tal cual (no usa `.tar.gz`). **Los datos no van en la release**:
`librero.db` e `images/` se copian a mano al dispositivo (paso 2).

## 1. Publicar una release

```bash
git tag -a v0.1.0 -m "Release v0.1.0"
git push origin v0.1.0   # dispara el workflow: build multi-arch + UPX + release
```

## 2. Copiar los datos al dispositivo (una vez)

```bash
mkdir -p ~/librero-data
cp procesado/librero.db ~/librero-data/librero.db      # desde la máquina de build
cp -r procesado/images ~/librero-data/images           # rutas rel_path del catálogo
```

El servidor deriva el directorio de imágenes como `dirname(--db)/images`,
así que DB e `images/` deben quedar hermanos en el dispositivo.

## 3. Registrar el repo en AP Manager

Edita `repos.yaml` (o usa `ap-manager add` y luego ajusta los campos):

```yaml
repos:
  - owner: mfloresz
    name: librero                 # repo GitHub que contiene mcp-server/
    app_name: librero-mcp         # nombre del binario (asset: librero-mcp-linux-<arch>-<versión>)
    custom_command: "--transport http --addr 127.0.0.1:8080 --db /home/usuario/librero-data/librero.db"
    install_path: /home/usuario/bin
    platform_os: linux
    platform_arch: armv7          # amd64 | arm64 | armv7 según el dispositivo
```

Notas de campos (verificados contra AP Manager):

- `app_name` + plataforma → asset esperado `librero-mcp-linux-armv7`
  (matchea por prefijo, el sufijo `-vX.Y.Z` de la release sobra).
  `asset_name` es opcional; déjalo vacío para usar el patrón por defecto.
- `custom_command` son los **args** con los que AP Manager arranca el
  binario (los parte con su propio splitter; rutas absolutas recomendadas).
- `install_path` se respeta estricto: el binario debe quedar en
  `<install_path>/librero-mcp`.

## 4. Instalar, arrancar y verificar

```bash
ap-manager install mfloresz/librero
ap-manager start mfloresz/librero
ap-manager status mfloresz/librero
curl -s http://127.0.0.1:8080/healthz        # → ok
ap-manager log mfloresz/librero --lines 20   # salida capturada del proceso
```

`file ~/bin/librero-mcp` debe decir `ELF … ARM` en el dispositivo armv7
(el binario va comprimido con UPX, pero sigue siendo ELF ejecutable).

## 5. Ajustar el puerto

AP Manager **no inyecta** env vars de puerto: la vía es `custom_command`:

```yaml
custom_command: "--transport http --addr 127.0.0.1:18080 --db /home/usuario/librero-data/librero.db"
```

…y luego `ap-manager restart mfloresz/librero`. Precedencia completa en el
binario (para otros lanzadores/systemd): `--port` > `--addr` >
`$LIBRERO_ADDR` > `$PORT` (→ `127.0.0.1:$PORT`) > `127.0.0.1:8080`.

## 6. Actualizar

```bash
ap-manager check mfloresz/librero    # ¿hay release nueva?
ap-manager update mfloresz/librero   # descarga, reemplaza el binario y reinicia si estaba en marcha
```

La DB no se actualiza sola: si cambia el schema (migraciones en
`procesado/schema.sql`), vuelve a copiar `librero.db` + `images/` (paso 2) y
reinicia. Recuerda re-ejecutar `procesado/build_db.py`,
`procesado/catalog_images.py` y `procesado/ocr_images.py` tras reconstruir
desde cero.

## 7. Conectar clientes/agentes

- **Keryx** (mismo dispositivo): registra el servidor MCP apuntando a
  `http://127.0.0.1:8080/mcp` (transporte http), o por stdio al binario
  instalado con `--db` absoluto (stdio requiere admin en Keryx).
- **OpenCode/agentes locales**: `type: local` con el binario instalado y
  `--db` absoluto (ver `opencode.json` de la raíz de este repo como ejemplo).
- **Remoto**: expón el puerto con `--addr 0.0.0.0:8080` **solo** en red de
  confianza — el servidor no trae autenticación; mejor déjalo en loopback y
  usa túnel/VPN si el cliente está en otra máquina.

## Troubleshooting

| Síntoma | Revisa |
|---|---|
| `no se encuentra la base …` en el log | `--db` en `custom_command` apunta a un `librero.db` inexistente en el dispositivo (paso 2). |
| `address already in use` | Puerto ocupado: cambia `--addr` (paso 5) o para el proceso previo (`ap-manager stop`). |
| `Asset no encontrado` al instalar | La release no tiene `librero-mcp-linux-<arch>-…`; revisa que `platform_arch` coincida y que el tag `v*` haya publicado los 3 assets. |
| `file` dice otra arquitectura | `platform_arch` distinto al dispositivo; reinstala con el correcto. |
| Imágenes no se sirven en `/images/` | `images/` debe estar junto a la DB (`dirname(--db)/images`), no junto al binario. |
