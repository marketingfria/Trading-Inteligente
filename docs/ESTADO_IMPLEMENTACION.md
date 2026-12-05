# Estado de implementación — Trading Inteligente

**Actualizado:** 4 de diciembre de 2026  
**Rama:** main  
**Alcance de esta entrega:** fundamentos iniciales del backend y del motor Python.

## Resumen

El repositorio ha pasado de ser exclusivamente documental a contener una primera base de código Python. Esta entrega no constituye todavía un bot de trading operativo ni una aplicación Android.

## Componentes creados

| Componente | Estado | Alcance real |
|---|---|---|
| Backend FastAPI | Inicial | API de salud y consulta del estado del sistema. |
| Contrato de estado | Inicial | Estados tipados; modo PAPER y trading real deshabilitado. |
| Motor Python | Esqueleto | Snapshot inicial detenido; todavía no procesa mercado ni órdenes. |
| Pruebas backend | Creadas | Verifican salud y estado seguro inicial. |
| Pruebas motor | Creadas | Verifican modo PAPER y estado STOPPED. |
| GitHub Actions | Configurado | Ejecuta pruebas Python en push y pull request. |
| Android | Pendiente | No se ha creado todavía el proyecto móvil. |
| Datos de mercado | Pendiente | No hay conexión a Binance ni a otro proveedor. |
| Persistencia | Pendiente | PostgreSQL todavía no está conectado. |

## Endpoints disponibles

- GET /health: comprueba que la API responde.
- GET /api/v1/system/status: devuelve el estado inicial del sistema.

El estado inicial es deliberadamente conservador:

- status = STOPPED
- mode = PAPER
- live_trading_enabled = false
- engine_connected = false

Estos valores no representan una sesión de simulación activa. Indican que el servicio está levantado, pero el motor aún no está conectado.

## Ejecutar el backend localmente

Requiere Python 3.11 o superior.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

En Windows, activar el entorno con:

```powershell
.venv\\Scripts\\activate
```

Abrir http://127.0.0.1:8000/docs para consultar la documentación interactiva.

## Ejecutar pruebas

Desde la raíz del repositorio:

```bash
pip install -e "backend[dev]" -e engine
pytest backend/tests engine/tests
```

## Siguiente etapa

1. Definir contratos de API versionados para cuenta virtual, mercado y controles.
2. Crear el libro contable de saldo virtual con movimientos idempotentes.
3. Implementar gestor de riesgo independiente y probado antes de permitir cualquier orden simulada.
4. Conectar datos públicos de mercado en solo lectura.
5. Crear la aplicación Android y conectarla a la API.

## Restricciones de seguridad

- No se envían órdenes a exchanges.
- No se requieren claves API.
- No se gestiona dinero real.
- No se declara funcional ningún módulo que solo tenga estructura o documentación.


## Verificación de integración continua

La primera ejecución de GitHub Actions detectó un error de sintaxis en el modelo Pydantic del contrato de estado. Se corrigió el archivo backend/app/schemas/system.py en el commit abd699c2ce3f0e3f11f7084e2930ea496cf519a9. La nueva ejecución automática debe confirmarse antes de considerar cerrada esta verificación.
