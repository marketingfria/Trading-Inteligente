# Extracción de contratos de dominio independientes de plataforma

## Estado

Desacoplamiento de contratos y migración parcial de servicios transaccionales completados en PR #3. El cambio **no integra todavía** el runtime de backend en Android y no debe presentarse como una app PAPER operativa.

## Objetivo

Evitar que los contratos del dominio dependan de Pydantic v2, cuya dependencia compilada `pydantic-core` no pudo instalarse en Chaquopy/Android. Los contratos nuevos usan exclusivamente la biblioteca estándar de Python.

## Alcance de esta etapa

Se incorpora `engine/trading_engine/domain_contracts.py` con contratos inmutables para:

- Intención de orden PAPER (LONG/SHORT y MARKET/LIMIT, con validación de precios e idempotencia).
- Solicitud de cálculo informativo de riesgo (dirección del stop y costes en puntos básicos).
- Creación de cartera virtual USDT.
- Movimiento de libro mayor (depósito/retiro), cancelación de orden PAPER y apertura/cierre de posición PAPER.

Las validaciones se contrastan con los esquemas Pydantic actuales mediante pruebas de compatibilidad. Los contratos reciben valores ya tipados (por ejemplo, Decimal). Los adaptadores de `backend/app/adapters/domain_contracts.py` convierten DTO HTTP validados. Los servicios `PortfolioService.create/deposit/withdraw`, `RiskAssessmentService.assess`, `calculate_position_size`, `PaperOrderService.create/cancel` y `PaperPositionService.open_position/close_position` ya reciben contratos portables. Los DTO Pydantic se mantienen en la frontera HTTP.

## Próximas etapas, sujetas a pruebas

1. Auditar el siguiente servicio/flujo de ejecución y fills antes de tocarlo, identificando sus invariantes transaccionales y cobertura de pruebas.
2. Migrar solo si se pueden conservar y verificar transacciones, idempotencia, invariantes contables y auditoría.
3. Separar modelos SQLAlchemy del paquete backend para que el runtime móvil pueda importar únicamente el modelo compartido necesario.
4. Incorporar el runtime Android solo cuando sus dependencias estén libres de FastAPI, Pydantic y controladores exclusivos del servidor.
5. Ejecutar CI completo y pruebas en dispositivo Android antes de considerar la integración aceptada.

## Límites de seguridad

- No conecta con Binance.
- No utiliza claves privadas.
- No crea reservas ni fills.
- No autoriza órdenes ni cambia el estado de ejecución.
- No inicia un ciclo automático.
- PAPER continúa detenido por defecto.

## Criterio de aceptación

Los contratos y adaptadores tienen pruebas de compatibilidad en Python 3.11; el módulo de dominio importa sin Pydantic. La migración de servicios sigue pendiente. La prueba Android actual valida contratos portables y SQLAlchemy/SQLite por separado, no el runtime de aplicación compartido.


## Validación de migración de posiciones PAPER — 2026-12-09

Se añadieron los contratos `OpenPaperPosition` y `ClosePaperPosition`. `PaperPositionService.open_position()` y `close_position()` reciben ahora estos contratos, manteniendo Pydantic en los adaptadores HTTP. Se preservaron el bloqueo de SHORT, el cálculo de riesgo sobre cartera/exposición persistidas, la idempotencia y el snapshot de auditoría con decimales como texto.

La suite existente de `backend/tests/test_risk_api.py` cubre apertura LONG, rechazo SHORT, rechazo por riesgo, idempotencia, cierre, concurrencia y auditoría. CI Python del commit final `b3b2cc649d84e9934052dfd39f2b5809674c5d69` pasó: [run 48228250355](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48228250355). Esto no significa que Android tenga un ciclo PAPER integrado; no se ha conectado Binance ni se han habilitado órdenes reales.
