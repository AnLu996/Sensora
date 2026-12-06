FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    FOG_OUTBOX_PATH=/data/fog_outbox.db

WORKDIR /app

# Install runtime dependencies needed by Fog + shared schemas
RUN pip install --no-cache-dir \
    paho-mqtt==2.1.0 \
    pydantic==2.9.2 \
    pydantic-settings==2.6.1 \
    fastapi==0.115.5 \
    "uvicorn[standard]==0.32.1" \
    httpx==0.28.0 \
    botocore==1.35.74 \
    aiosqlite==0.20.0 \
    python-dotenv==1.0.1

COPY shared/ /app/shared/
COPY fog/ /app/fog/

RUN useradd --create-home --uid 10001 foguser \
    && mkdir -p /data \
    && chown -R foguser:foguser /app /data

USER foguser

EXPOSE 8000

CMD ["python", "-m", "fog.main"]
