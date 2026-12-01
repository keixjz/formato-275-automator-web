# Automatización Documental — Formato 275 (.docx)

Aplicación web full-stack para buscar alumnos en una base de datos, validar/corregir sus datos operativos (manejo de homónimos, coincidencias parciales y campos faltantes o ambiguos) y generar automáticamente el documento Word (`.docx`) del **Formato 275** conservando el diseño original de la plantilla.

## Uso en cualquier dispositivo

**Aplicación en vivo:** https://formato-275-automator.onrender.com

El código canónico está en https://github.com/keixjz/formato-275-automator (repo privado) y viene listo para desplegar en Render con `render.yaml`. Render construye desde el espejo público https://github.com/keixjz/formato-275-automator-web para no exponer la base de datos del repo privado. Consulta [DEPLOYMENT.md](DEPLOYMENT.md) para el despliegue, el dominio público y las variables de entorno. La interfaz es adaptable a celulares, tablets y escritorio.

## Estructura del proyecto

```text
formato-275-automator/
├── backend/
│   └── app/
│       ├── __init__.py
│       ├── config.py                # Carga de .env y config/field_mapping.json
│       ├── database.py              # Motor SQLAlchemy agnóstico al motor SQL
│       ├── main.py                  # Endpoints FastAPI y servidor de archivos estáticos
│       ├── schemas.py               # Contratos Pydantic de búsqueda, validación y generación
│       ├── repositories/
│       │   ├── __init__.py
│       │   └── student_repository.py # Consultas seguras + detección de faltantes/ambiguos
│       └── services/
│           ├── __init__.py
│           └── docx_service.py      # Renderizado Jinja2 sobre plantilla .docx (docxtpl)
├── config/
│   └── field_mapping.json           # Mapeo centralizado: columnas DB <-> variables Word 275
├── frontend/
│   ├── index.html                   # Interfaz operativa de búsqueda, revisión y descarga
│   ├── styles.css                   # Estilos limpios orientados a flujo operativo
│   └── app.js                       # Lógica cliente, desambiguación y descarga binaria
├── data/
│   └── demo_alumnos.db              # Base SQLite de demostración incluida en el deploy
├── scripts/
│   ├── init_demo_db.py              # Crea base SQLite de ejemplo con casos borde
│   └── create_sample_template.py    # Crea plantilla .docx de ejemplo con etiquetas 275
├── templates/
│   └── formato_275.docx             # Plantilla oficial 275.0-R3 (logo/diseño intactos)
├── tests/
│   └── test_app.py                  # Pruebas automatizadas con pytest
├── .env.example
├── .gitignore
├── .python-version                  # Python 3.12.10 en Render
├── DEPLOYMENT.md                    # Pasos de publicación y dominio público
├── render.yaml                      # Blueprint de Render (web service gratuito)
└── requirements.txt
```

## Puesta en marcha rápida (modo demo)

1. Crear y activar entorno virtual de Python (3.11+ recomendado):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Configurar variables de entorno:
   ```powershell
   Copy-Item .env.example .env
   ```

3. Generar la base de datos SQLite de prueba y la plantilla `.docx` de ejemplo:
   ```powershell
   python scripts/init_demo_db.py
   python scripts/create_sample_template.py
   ```

4. Iniciar el servidor web:
   ```powershell
   uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
   ```
   Luego abre `http://127.0.0.1:8000` en tu navegador.

## Conectar tu base de datos real y tu plantilla 275

1. Edita `.env` con la cadena `DATABASE_URL` de tu motor (PostgreSQL, MySQL, SQL Server o SQLite) y la ruta `TEMPLATE_PATH` hacia tu archivo oficial `.docx`.
2. Instala el driver SQL correspondiente si usas un motor distinto a SQLite (`psycopg[binary]`, `pymysql`, `pyodbc`, etc.).
3. La plantilla canónica es `templates/formato_275.docx` (el `275.0-R3` oficial enviado para este proyecto). La plantilla anterior quedó como `templates/formato_275.backup_before_official.docx` por si necesitas compararla. **No edites la plantilla oficial**: el generador solo rellena los datos, conservando logo, encabezado, pie, estilos y cuadros de texto.
4. `config/field_mapping.json` enlaza las columnas de la base con los marcadores reales del documento oficial. El servicio soporta tanto `MERGEFIELD` como marcadores visibles `«Nombre_Campo»`; `aliases` permite que un mismo marcadorWord se mapee a una variable interna (por ejemplo `Sede_Cuidad` → `sede_ciudad`).
   > **Nota:** La plantilla oficial trae dos cuadros de texto repetidos con `Materia / Instructor / Fecha Tentativa / Grupo / Sede`. El generador escribe los mismos valores en ambos bloques, tal como aparece en el documento llenado de referencia.
5. Verifica la integración consultando `http://127.0.0.1:8000/api/health` (comprueba conexión a DB, presencia de plantilla y que no queden variables de plantilla sin mapear).

## Reglas de validación (campos ambiguos vs. "no aplica")

En `config/field_mapping.json`, dentro de `validation`:

- `ambiguous_values`: valores que **bloquean** la generación porque hay que verificarlos
  (por defecto `PENDIENTE`, `POR DEFINIR`, `SIN DATO`, `DESCONOCIDO`, `-`, `--`, `?`).
- `not_applicable_values`: valores que significan **"no aplica"** y son válidos
  (`N/A`, `N.A.`, `NA`, `NO APLICA`, ...). Cuentan como respuesta: no se marcan como
  faltantes aunque el campo sea obligatorio, no se marcan como ambiguos y el documento
  se genera escribiendo ese texto tal cual.

Las mismas reglas se aplican en el backend (búsqueda, validación de payload y renderizado)
y en el frontend (la nota "No aplica" sustituye a la alerta de valor ambiguo).

### Perfiles por trámite

`tramite_profiles` define, para cada `nombre_tramite`, qué campos se marcan automáticamente
como `N/A` y qué valores se copian de otros campos. Las reglas se sirven en
`/api/config/validation` y el frontend las aplica al elegir **Nombre de Tramite** o **Caso**:

- **Retiro Temporal / Retiro Definitivo:** `materia`, `instructor`, `fecha_tentativa` y
  `grupo_destino` → `N/A`; `sede_cambio` se copia de `sede_ciudad`.
- **Cambio de grupo:** `materia`, `instructor`, `fecha_tentativa` y `sede_cambio` → `N/A`;
  se usa `grupo_destino`.
- **Cambio de Sede:** `materia`, `instructor`, `fecha_tentativa` y `grupo_destino` → `N/A`;
  se llena `sede_cambio` con la sede destino.
- **Recuperativo / Reparacion / Repitencia / Practica / Reingreso / Actividad Practica:**
  solo `sede_cambio` → `N/A`; los campos académicos se dejan para revisión.
- **Cambio de Turno / Transferencia de Pedido / Reconversion de Pedido / Constancia /
  Cambio de inicio / Carta de Pasantias:** los cinco campos del recuadro → `N/A`.

Puedes ajustar estos perfiles en `config/field_mapping.json` sin tocar el código ni la
plantilla. Los campos `estatus` y `notificacion_observaciones` siguen disponibles en el
formulario, pero no aparecen en la plantilla oficial ( `/api/health` los reporta como
`unused_mapping_variables`).

## Desplegables y sugerencias

- Los campos con `"type": "select"` y `"options": [...]` se muestran como `<select>` con
  la opción **"Otro (escribir manualmente)..."**, que revela un campo de texto libre.
- Los campos de texto con `"options"` (p. ej. `materia`, `planificador_responsable`,
  `responsable`, `instructor`) se muestran como `<input>` con `datalist`: permiten
  elegir una sugerencia histórica o escribir un valor nuevo.
- Los valores de `options` se extrajeron y normalizaron a partir del Excel histórico
  `275.1-R2` (se corrigieron tildes, mayúsculas y variantes duplicadas de un mismo nombre).
