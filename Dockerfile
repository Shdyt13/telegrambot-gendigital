FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Create non-root user for production security
RUN adduser --disabled-password --gecos "" botuser

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app/ ./app/

RUN mkdir -p /app/data /app/logs && chown -R botuser:botuser /app
USER botuser

CMD ["python", "-m", "app.main"]
