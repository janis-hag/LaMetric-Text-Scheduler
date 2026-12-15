FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Zurich

WORKDIR /app
COPY app/ /app/app/
RUN mkdir -p /app/data /app/sounds

EXPOSE 8000
CMD ["python", "-u", "/app/app/main.py"]
