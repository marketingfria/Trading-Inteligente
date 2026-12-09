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

Las validaciones se contrastan con los esquemas Pydantic actuales mediante pruebas de compatibilidad. Los contratos reciben valores ya tipados (por ejemplo, Decimal). Ya existen adaptadores de entrada en `backend/app/adapters/domain_contracts.py` y pruebas de equivalencia; estos adaptadores todavía no sustituyen los DTO Pydantic ni están conectados a los servicios transaccionales.

## Próximas etapas, sujetas a pruebas

1. Migrar un servicio cada vez a contratos portables, sin eliminar Pydantic del adaptador HTTP antes de completar las pruebas de equivalencia.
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

Los contratos y adaptadores tienen pruebas de compatibilidad en Python 3.11; el módulo de dominio importa sin Pydantic. La migración de servicios sigue pendiente. La prueba Android actual valida contratos portables y SQLAlchemy/SQLite por separado, no el runtime de aplicación compartido.
