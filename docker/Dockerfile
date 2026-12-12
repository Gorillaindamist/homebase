FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first so this layer is cached across code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home appuser \
    && mkdir -p /app/data /app/checks /app/checks-keys \
    && chown -R appuser:appuser /app

USER appuser

# HTTP, and the usual HTTPS_PORT. Only one of them is in use.
EXPOSE 8080 9443

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-m", "homebase.system.serve", "--check"]

CMD ["python", "-m", "homebase.system.serve"]
