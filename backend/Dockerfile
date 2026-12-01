FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# tzdata so TZ=Asia/Kolkata (etc.) works for the daily e-mail digest hour
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN adduser --disabled-password --gecos "" app && mkdir -p /data/uploads && chown -R app:app /app /data
USER app
EXPOSE 8000
# Single worker on purpose: rate-limit / lockout counters are in-process (see app/core/guard.py).
CMD ["sh", "-c", "alembic upgrade head && python seed.py && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
