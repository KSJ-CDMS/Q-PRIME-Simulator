FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py devices.py ./
COPY static ./static

EXPOSE 8090

ENV PYTHONUNBUFFERED=1

CMD ["gunicorn", "--bind", "0.0.0.0:8090", "--workers", "1", "--threads", "16", "--timeout", "120", "app:app"]
