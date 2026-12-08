# ==============================================================================
# ATC Vision — Backend Dockerfile
# Ubuntu / Debian Slim with Python 3.12 + Tesseract OCR + PyMuPDF + OCRmyPDF
# ==============================================================================

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive \
    TZ=America/Sao_Paulo

WORKDIR /app

# Install system dependencies including Tesseract Portuguese/English, OCRmyPDF and gosu
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    gosu \
    libpq-dev \
    libpq5 \
    poppler-utils \
    qpdf \
    tesseract-ocr \
    tesseract-ocr-por \
    tesseract-ocr-eng \
    ocrmypdf \
    && rm -rf /var/lib/apt/lists/*

# Install Python requirements
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy application source code and migrations
COPY . .

ARG BUILD_COMMIT=local
ARG BUILD_DATE=
ENV BUILD_COMMIT=$BUILD_COMMIT \
    BUILD_DATE=$BUILD_DATE

# Setup entrypoint script for safe non-root volume permissions
COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# Create local storage directories and system user
RUN mkdir -p /app/storage/pdfs /app/storage/watch /app/storage/reports /app/storage/uploads && \
    groupadd -g 10001 atc && \
    useradd -u 10001 -g atc -s /bin/bash -m atc && \
    chown -R atc:atc /app

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD curl -f http://127.0.0.1:8000/api/v1/health || exit 1

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
