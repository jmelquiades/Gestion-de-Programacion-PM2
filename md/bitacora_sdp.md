# Bitácora SDP · Integración SSGG (portalId=301)
**Fecha:** 2025-08-19 22:46:57 -05

## 1) Estructura
- **Objetivo**: Integrar y automatizar operaciones con **ServiceDesk Plus On‑Prem (API v3)** para el portal **SSGG (PORTALID=301)**.
- **Entregables clave**:
  - `test_connection.py` (script CLI para listar/crear/leer/agregar nota/actualizar asunto/estado de tickets).
  - **API FastAPI** (`main.py`) con endpoints para **Tickets**, **Assets** y **CI (CMDB)**.
  - **Models**: `SDP_Assets.py` con CRUD + **lookup** (`/assets/lookup`) y **update** (`/assets/{id}` y `/assets/update`).
  - **Utilidad de importación masiva**: `utils/import_from_excel.py` + plantilla `utils/data.xlsx`.
- **Autenticación/Headers** (válido para el build de SDP On‑Prem de SSGG):
  - `TECHNICIAN_KEY: <API_KEY>`
  - `portalId: 301` (en **headers**, no como query param)
  - `Accept: application/json`
  - `User-Agent: curl/7.68.0` (evita respuestas distintas por agente)

---

## 2) Tickets (API v3)
### 2.1 `test_connection.py` (resumen funcional)
- **Lista** tickets: `GET /api/v3/requests` (usa headers con `portalId`).
- **Crea** ticket mínimo: `POST /api/v3/requests` con **form-data** `input_data={...}`.
- **Lee** ticket por ID: `GET /api/v3/requests/{id}`.
- **Agrega nota**: `POST /api/v3/requests/{id}/notes` con `note.show_to_requester` (mapeo de `is_private`).
- **Actualiza asunto**: `PUT /api/v3/requests/{id}` (`request.subject`).
- **Actualiza estado**: `PUT /api/v3/requests/{id}` (`request.status={name|id}`).

> **Nota de ciclo de vida**: si hay reglas (p.ej. *“Debe cambiar al Solicitante por el Supervisor del Contratista”*), el portal rechaza el cambio; el script muestra el mensaje devuelto por SDP.

**Comandos ejemplo**:
```bash
# Listar
python3 test_connection.py

# Crear
python3 test_connection.py create

# Leer
python3 test_connection.py read 100005271

# Agregar nota (visible al solicitante)
python3 test_connection.py note 100005271 "Nota de prueba vía API"

# Cambiar asunto
python3 test_connection.py update_subject 100005271 "[API] Nuevo asunto"

# Cambiar estado por nombre
python3 test_connection.py update_status 100005271 "Asignado"

# Cambiar estado por ID
python3 test_connection.py update_status 100005271 100000002 id
```

---

## 3) API FastAPI (CRUD de Tickets, Assets, CI)
### 3.1 Endpoints relevantes
- **Tickets**
  - `GET  /tickets` (paginación + filtro por requester)
  - `GET  /tickets/{ticket_id}`
  - `POST /tickets`
  - `PUT  /tickets/{ticket_id}`
- **Assets**
  - `GET  /assets` (filtros: `name_contains`, `type_name`, `site_name`)
  - `GET  /assets/lookup?name=...&exact=true&limit=50` → Devuelve coincidencias y `first` (id+name).
  - `GET  /assets/{asset_id}`
  - `PUT  /assets/{asset_id}` → `{"updates": { ... } }`
  - `POST /assets/update`    → `{"id": 123, "updates": { ... } }`
- **CI (CMDB)**
  - `GET  /cis` | `GET /cis/{ci_id}` | `POST /cis` | `PUT /cis/{ci_id}`
- **Conectividad**
  - `GET  /ping` → prueba simple contra SDP.

**Ejemplos cURL**:
```bash
# Lookup de Asset por nombre exacto
curl -sG "http://127.0.0.1:8000/assets/lookup" --data-urlencode "name=AACA-CA-1" --data-urlencode "exact=true"

# Update por path param
curl -X PUT "http://127.0.0.1:8000/assets/100004004"   -H "Content-Type: application/json"   -d '{"updates":{"location":"Nueva ubicación vía API"}}'

# Update comodín (sin path param)
curl -X POST "http://127.0.0.1:8000/assets/update"   -H "Content-Type: application/json"   -d '{"id":100004004,"updates":{"description":"Texto desde payload"}}'
```

---

## 4) Models/SDP_Assets.py (puntos clave)
- **get_assets / get_asset / create_asset / update_asset** con envío `form-data input_data`.
- **Mapeos** en `update_asset` (nombre → objetos anidados):
  - `type_name` → `asset.product_type.name`
  - `type_id`   → `asset.product_type.id`
  - `site_name` → `asset.site.name`
  - `site_id`   → `asset.site.id`
  - Resto de claves van directas: `name`, `description`, `asset_tag`, `org_serial_number`, `location`, etc.
- **Lookup**: `find_assets_by_name()` (exact/contiene) y helper `find_asset_id_by_name()`.
- **Endpoints FastAPI** conectados:
  - `GET /assets/lookup` usa el lookup del modelo.
  - `PUT /assets/{id}` y `POST /assets/update` llaman `update_asset(...)`.

---

## 5) Utilidad masiva: utils/import_from_excel.py
- **Ubicación**: `utils/import_from_excel.py`  
  Descargar: [utils/import_from_excel.py](./utils/import_from_excel.py)
- **Plantilla de prueba** (`utils/data.xlsx`):
  - Descargar: [utils/data.xlsx](./utils/data.xlsx)
  - Hojas:
    - **AssetsWide** (una fila = un activo): columnas de ejemplo
      `AssetID`, `Activo(ResourceName)`, `Description`, `Contratista`, `Location`, `Asset Tag`, `Org Serial Number`.
    - **Tickets**: `Subject`, `Description`, `Requester`.
    - **Assets** (largo): `AssetID | Name`, `Field`, `Value`.
- **Flags importantes**:
  - `--build-cache` → construye `asset_cache.json` (name/tag/serial → id) para acelerar 10k+ filas.
  - `--dry-run` / `--limit-rows` → ensayos seguros.
  - `--batch-size` / `--rps` / `--retries` → control de carga y reintentos.
  - `--backup-before` → CSV snapshot antes de aplicar cambios.
  - `--progress` / `--resume-from` → registrar/continuar progreso.

**Comandos recomendados**:
```bash
# 1) Construir cache (una vez o cuando se actualicen muchos activos)
python3 utils/import_from_excel.py --build-cache

# 2) Ensayo sin escribir (20 filas)
python3 utils/import_from_excel.py --file utils/data.xlsx   --sheet-wide AssetsWide --dry-run --limit-rows 20

# 3) Ejecución real con backup y progreso
python3 utils/import_from_excel.py --file utils/data.xlsx   --sheet-wide AssetsWide   --batch-size 500 --rps 6 --retries 3   --backup-before utils/backup_before.csv   --progress utils/progress_assets.csv

# 4) Reanudar (si se interrumpe)
python3 utils/import_from_excel.py --file utils/data.xlsx   --sheet-wide AssetsWide   --batch-size 500 --rps 6 --retries 3   --resume-from utils/progress_assets.csv   --backup-before utils/backup_before.csv   --progress utils/progress_assets.csv
```

---

## 6) Notas operativas
- **Portal**: el valor `portalId=301` funciona al ponerlo en **headers** (no como query param).
- **Formato de envío**: en **POST/PUT** usar `form-data` con **clave** `input_data` conteniendo JSON.
- **Notas**: en este build, usa `show_to_requester` en lugar de `is_private`.
- **Ciclo de vida**: si alguna transición está restringida por reglas del portal, la API devuelve el motivo en `response_status.messages` (el script imprime el mensaje).

---

## 7) Próximos pasos
1. Ajustar `COLUMN_MAP` en `utils/import_from_excel.py` para reflejar todas tus columnas reales.
2. Añadir más campos de respaldo en `BACKUP_FIELDS` si quieres snapshot de nuevos atributos antes de escribir.
3. Pruebas controladas con `--dry-run` y luego ejecución completa con cache + backup + progreso.
4. (Opcional) Añadir endpoints para **bulk preview** y **bulk apply** en FastAPI.

---

### Archivos listos
- Script utilitario (utils): [utils/import_from_excel.py](sandbox:/mnt/data/utils/import_from_excel.py)
- Plantilla Excel (utils): [utils/data.xlsx](sandbox:/mnt/data/utils/data.xlsx)
