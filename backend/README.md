# Backend — Trading Inteligente

API inicial basada en FastAPI. Expone salud, estado, cartera virtual de demostración y cálculo informativo de tamaño de posición.

## Requisitos

- Python 3.11 o superior.

## Instalación y ejecución

Desde esta carpeta:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

En Windows, activar el entorno con `.venv\\Scripts\\activate`.

Documentación interactiva: `/docs`.

## Endpoints

- `GET /health`
- `GET /api/v1/system/status`
- `POST /api/v1/portfolio`: crea una cartera virtual; saldo inicial por defecto 1000 USDT, configurable.
- `GET /api/v1/portfolio`: consulta la cartera y su libro de movimientos.
- `POST /api/v1/risk/position-size`: calcula límites de tamaño de posición; no crea órdenes.

## Pruebas

```bash
pytest
```

## Limitaciones y seguridad

- La cartera es temporal y vive en memoria; reiniciar el proceso borra sus datos. No usar como almacenamiento real.
- El libro solo registra el depósito inicial en esta etapa; no existen todavía operaciones simuladas.
- El cálculo de riesgo aplica un máximo orientativo del 1% del equity por riesgo al stop y un máximo del 10% de exposición nocional por posición.
- No se permite apalancamiento en el cálculo.
- El resultado de riesgo es informativo y siempre devuelve `approved_for_simulation=false`.
- El sistema no envía órdenes a exchanges, no requiere claves API y no gestiona dinero real.
- No introducir claves API ni secretos en el repositorio.
