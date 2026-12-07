FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    CONTROL_PLANE_HOST=0.0.0.0 \
    CONTROL_PLANE_PORT=8000

WORKDIR /app

# Install runtime dependencies needed by Control Plane + shared schemas
RUN pip install --no-cache-dir \
    paho-mqtt==2.1.0 \
    pydantic==2.9.2 \
    pydantic-settings==2.6.1 \
    fastapi==0.115.5 \
    "uvicorn[standard]==0.32.1" \
    websockets==14.1 \
    httpx==0.28.0 \
    botocore==1.35.74 \
    python-dotenv==1.0.1

COPY shared/ /app/shared/
COPY control-plane/ /app/control-plane/

RUN useradd --create-home --uid 10001 cpuser \
    && chown -R cpuser:cpuser /app

USER cpuser

EXPOSE 8000

CMD ["python", "/app/control-plane/main.py"]
