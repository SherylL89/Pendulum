FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
# Alembic owns the schema; if a migration fails the API must not start on a stale one.
# Seeding is best-effort: a seed failure must never stop the API from starting.
CMD ["sh", "-c", "alembic upgrade head || exit 1; if [ \"$SEED_ON_START\" = \"1\" ]; then python seed.py || echo 'WARNING: seed failed, continuing'; fi; exec uvicorn main:app --host 0.0.0.0 --port 8000"]
