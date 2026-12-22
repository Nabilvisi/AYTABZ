FROM python:3.12-slim

WORKDIR /app

COPY shared/python ./shared/python
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/app ./backend/app

RUN pip install --upgrade pip --no-cache-dir \
    && pip install --no-cache-dir -e ./backend

WORKDIR /app/backend
ENV PYTHONPATH=/app/backend:/app/shared/python
ENV PORT=8000

EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
