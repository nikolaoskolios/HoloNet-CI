FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, so code changes don't invalidate this layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini ./
COPY alembic ./alembic
COPY HoloNetCiApp ./HoloNetCiApp

# Never run as root. All configuration arrives as environment variables;
# no .env file is baked into the image.
RUN useradd --system --uid 10001 --no-create-home app
USER app

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthy', timeout=3)"]

# One worker on purpose: the rate limiter keeps its counters in memory
# (a multi-process deployment needs a shared store such as Redis first).
CMD ["uvicorn", "HoloNetCiApp.main:app", "--host", "0.0.0.0", "--port", "8000"]
