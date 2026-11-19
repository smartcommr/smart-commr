FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# libpango/libcairo/gdk-pixbuf + fonts are WeasyPrint runtime deps (PDF exports, W-SYS-030)
RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libcairo2 \
    libgdk-pixbuf-2.0-0 \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-ai.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Optional AI-tier extras (OpenCV deskew for Tier B's sheet preprocessing). Off by
# default so an instance without the tier does not carry them: `AI_EXTRAS=1 make
# docker-ai`. The pipeline works without them — preprocessing falls back to Pillow.
ARG AI_EXTRAS=0
RUN if [ "$AI_EXTRAS" = "1" ]; then pip install --no-cache-dir -r requirements-ai.txt; fi

COPY . .

EXPOSE 8000
