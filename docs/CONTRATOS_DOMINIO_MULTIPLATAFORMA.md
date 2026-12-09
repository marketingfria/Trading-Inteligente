# Extracción de contratos de dominio independientes de plataforma

## Estado

Primera etapa de desacoplamiento. Este cambio **no integra todavía** el runtime de backend en Android y no debe presentarse como una app PAPER operativa.

## Objetivo

Evitar que los contratos del dominio dependan de Pydantic v2, cuya dependencia compilada `pydantic-core` no pudo instalarse en Chaquopy/Android. Los contratos nuevos usan exclusivamente la biblioteca estándar de Python.

## Alcance de esta etapa

Se incorpora `engine/trading_engine/domain_contracts.py` con contratos inmutables para:

- Intención de orden PAPER (LONG/SHORT y MARKET/LIMIT, con validación de precios e idempotencia).
- Solicitud de cálculo informativo de riesgo (dirección del stop y costes en puntos básicos).
- Creación de cartera virtual USDT.

Las validaciones se están contrastando con los esquemas Pydantic actuales mediante pruebas de compatibilidad. Los contratos reciben valores ya tipados (por ejemplo, Decimal); el adaptador de entrada será responsable de convertir y validar datos externos. El backend existente no se modifica para consumir estos contratos en esta etapa: primero se verifica la equivalencia y se evita alterar servicios transaccionales que ya están probados.

## Próximas etapas, sujetas a pruebas

1. Añadir adaptadores explícitos Pydantic ↔ contratos de dominio y pruebas de equivalencia de validación.
2. Migrar un servicio cada vez, conservando sus transacciones, idempotencia, invariantes y auditoría.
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

Los contratos deben pasar sus pruebas en Python 3.11, importar sin Pydantic y rechazar datos inválidos. La integración con los servicios existentes seguirá bloqueada hasta demostrar equivalencia con los esquemas actuales y mantener todas las pruebas de backend.
