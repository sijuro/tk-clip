# Worker de Prefect para tk-clip.
# La imagen base ya trae Prefect 3 (server + client) y httpx/pydantic.
FROM prefecthq/prefect:3-latest

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY prefect.yaml /app/prefect.yaml
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

COPY flows /app/flows
COPY queue /app/queue

# Permite importar el paquete `flows` desde cualquier punto de entrada.
ENV PYTHONPATH=/app

ENTRYPOINT ["/app/entrypoint.sh"]
