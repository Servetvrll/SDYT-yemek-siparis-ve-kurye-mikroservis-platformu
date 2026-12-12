FROM python:3.12-slim

ARG SERVICE_DIR

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY services/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY common /app/common
RUN pip install --no-cache-dir /app/common

COPY ${SERVICE_DIR} /app/service
WORKDIR /app/service