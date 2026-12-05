# Backend — Trading Inteligente

API inicial basada en FastAPI. En esta fase solo expone salud y estado del sistema.

## Requisitos

- Python 3.11 o superior.

## Instalación y ejecución

Desde esta carpeta:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

Endpoints:
- `GET /health`
- `GET /api/v1/system/status`

Documentación interactiva: `/docs`.

## Pruebas

```bash
pytest
```

## Seguridad y alcance

- El estado inicial es `STOPPED`.
- El único modo expuesto es `PAPER`.
- El trading real está deshabilitado.
- Todavía no hay conexión al proveedor de mercado, motor de trading ni base de datos.
- No introducir claves API ni secretos en el repositorio.
