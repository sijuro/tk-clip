# Bot de Telegram para tk-clip.
# Mismo patrón que el resto de servicios: código montado desde ./bot y app:app.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

RUN mkdir -p /data/videos /app/state

EXPOSE 8004

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8004"]
