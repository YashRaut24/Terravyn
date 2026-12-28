FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY server/requirements.lock /app/server/requirements.lock
RUN pip install --no-cache-dir -r /app/server/requirements.lock

# Copy only runtime backend code and seed data (exclude server/tests/).
COPY server/*.py /app/server/
COPY server/config /app/server/config
COPY server/controllers /app/server/controllers
COPY server/middleware /app/server/middleware
COPY server/models /app/server/models
COPY server/routes /app/server/routes
COPY server/services /app/server/services
COPY server/data /app/server/data

RUN useradd --create-home --shell /bin/sh terravyn \
    && chown -R terravyn:terravyn /app

USER terravyn

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]
