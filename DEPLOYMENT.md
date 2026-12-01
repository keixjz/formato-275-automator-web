# Despliegue en Render (accesible desde cualquier dispositivo)

El proyecto es una app FastAPI que sirve el frontend estático, expone la API y genera los `.docx`.
GitHub guarda el código; Render ejecuta la app y entrega una URL pública HTTPS.

## Aplicación en vivo

- **URL pública:** https://formato-275-automator.onrender.com
- **Health check:** https://formato-275-automator.onrender.com/api/health
- **Dashboard:** https://dashboard.render.com/web/srv-dc7cou3m8hqs73fqomh0
- **ID del servicio:** `srv-dc7cou3m8hqs73fqomh0`
- **Estado verificado:** HTTP 200, `"status": "ok"`, `database_connected: true`, `template_exists: true` y `unmapped_template_variables: []`.

## Repositorios

- **Canónico (privado):** https://github.com/keixjz/formato-275-automator
- **Espejo usado por Render (público):** https://github.com/keixjz/formato-275-automator-web

El repo privado conserva la base de datos y es la fuente canónica. Render construye desde el espejo
público porque la app de Render aún no pudo instalarse en el repo privado (GitHub pidió verificación
de identidad por correo). El espejo contiene el mismo código y una base de datos de demostración.

## Configuración del servicio

- **Runtime:** Python `3.12.10` (definido en `.python-version` y `PYTHON_VERSION`).
- **Build:** `pip install -r requirements.txt`.
- **Start:** `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT`.
- **Plan:** `free`.
- **Región:** `oregon`.
- **Health check:** `/api/health`.
- **Auto-deploy:** cada `push` a `main` del espejo público vuelve a desplegar.

Para volver a desplegar manualmente:

```powershell
render deploys create srv-dc7cou3m8hqs73fqomh0
```

Si más adelante se instala la app de Render en el repo privado, cambia el repo del servicio a
`https://github.com/keixjz/formato-275-automator` desde el Dashboard y elimina el espejo público.

## Cambiar los datos o la plantilla

- La base de datos incluida es `data/demo_alumnos.db`.
- La plantilla oficial es `templates/formato_275.docx`.
- Las reglas y opciones están en `config/field_mapping.json`.

Edita cualquiera de esos archivos, haz `commit` y `push`; Render despliega automáticamente.

> **Importante:** el plan gratuito de Render duerme el servicio tras un tiempo de inactividad.
> La primera visita después de dormir puede tardar ~30–60 segundos en responder. Si necesitas
> disponibilidad continua, cambia `plan: free` por un plan pago en `render.yaml`.

## Dominio propio (opcional)

En el Dashboard de Render abre el servicio → *Settings* → *Custom Domains* y agrega tu dominio.
Render configura el certificado TLS automáticamente.

## Desarrollo local

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Pruebas:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
