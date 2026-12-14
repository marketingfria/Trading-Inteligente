FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/trading-inteligente

RUN groupadd --system app \
    && useradd --system --gid app --create-home --home-dir /home/app app \
    && mkdir -p /var/lib/trading \
    && chown -R app:app /var/lib/trading

COPY engine/pyproject.toml engine/pyproject.toml
COPY engine/trading_engine engine/trading_engine
COPY backend/pyproject.toml backend/pyproject.toml
COPY backend/app backend/app
COPY backend/alembic backend/alembic
COPY backend/alembic.ini backend/alembic.ini

RUN pip install --no-cache-dir ./engine ./backend

USER app
WORKDIR /opt/trading-inteligente/backend

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
