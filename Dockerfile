FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libxml2 libxslt1.1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements_render.txt /app/requirements_render.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r /app/requirements_render.txt

COPY backend /app/backend
COPY frontend /app/frontend
COPY config.json /app/config.json
COPY render_server.py /app/render_server.py

RUN mkdir -p /app/data/vectors /app/data/pdf_cache /app/data/causas_docs /app/data/chat_uploads

ENV LEX_LOW_RAM=1
ENV LEX_HOST=0.0.0.0
ENV PYTHONUNBUFFERED=1

EXPOSE 10000
CMD ["python", "render_server.py"]
