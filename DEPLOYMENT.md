# Despliegue en Render (accesible desde cualquier dispositivo)

El proyecto es una app FastAPI que sirve el frontend estático, expone la API y genera los `.docx`.
GitHub guarda el código; Render ejecuta la app y entrega una URL pública `https://...onrender.com`.

## Repositorio

- URL: https://github.com/keixjz/formato-275-automator
- Visibilidad: **privado**

> Como el repo es privado, primero instala la app de Render en él:
> https://github.com/apps/render → *Install* → selecciona `keixjz/formato-275-automator`.

## Despliegue en 1 clic

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/keixjz/formato-275-automator)

O abre directamente:

https://render.com/deploy?repo=https://github.com/keixjz/formato-275-automator

Render detecta `render.yaml` en la raíz y crea el servicio con:

- **Runtime:** Python `3.12.10` (definido en `.python-version` y `PYTHON_VERSION`).
- **Build:** `pip install -r requirements.txt`.
- **Start:** `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT`.
- **Plan:** `free`.
- **Health check:** `/api/health`.
- **Auto-deploy:** cada `push` a `main` vuelve a desplegar.

Cuando termine, Render muestra la URL pública. Verifica:

```
https://TU-SERVICIO.onrender.com/api/health
```

Debe devolver `"status": "ok"`, `"template_exists": true` y `unmapped_template_variables: []`.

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
