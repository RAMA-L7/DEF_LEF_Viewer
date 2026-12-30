FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8765

WORKDIR /app

COPY . .

RUN pip install --no-cache-dir .

EXPOSE 8765

CMD ["sh", "-c", "python -m def_lef_viewer.cli --web --host 0.0.0.0 --port ${PORT:-8765}"]
