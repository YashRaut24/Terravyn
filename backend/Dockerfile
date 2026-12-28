FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.lock /app/backend/requirements.lock
RUN pip install --no-cache-dir -r /app/backend/requirements.lock

# Copy only runtime backend code and seed data (exclude backend/tests/).
COPY backend/*.py /app/backend/
COPY backend/config /app/backend/config
COPY backend/controllers /app/backend/controllers
COPY backend/middleware /app/backend/middleware
COPY backend/models /app/backend/models
COPY backend/routes /app/backend/routes
COPY backend/services /app/backend/services
COPY backend/data /app/backend/data

RUN useradd --create-home --shell /bin/sh terravyn \
    && chown -R terravyn:terravyn /app

USER terravyn

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
