# syntax=docker/dockerfile:1
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Africa/Lagos

WORKDIR /app

RUN groupadd --gid 10001 netwatch \
    && useradd --uid 10001 --gid netwatch --create-home --shell /usr/sbin/nologin netwatch

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY scripts ./scripts

RUN mkdir -p /data && chown -R netwatch:netwatch /app /data

USER netwatch

ENV DATABASE_URL=sqlite+aiosqlite:////data/netwatch.db \
    PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=6s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

# One worker: the scheduler and SQLite expect a single application process.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
