# API image. Runs behind the frontend's nginx (docker-compose.yml); never publish its port directly.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY seed.py ./
COPY scripts ./scripts
RUN useradd --system --uid 10001 api && chown -R api /app
USER api
EXPOSE 8000
# --proxy-headers: take the client IP/scheme from X-Forwarded-* (login throttle, logs), but only from the proxies
# listed in FORWARDED_ALLOW_IPS (default: none trusted). WEB_CONCURRENCY = worker count (needs Postgres + Redis
# above 1: see README "Multiple workers").
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2} --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
