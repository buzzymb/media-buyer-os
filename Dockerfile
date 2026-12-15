FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
# при первом запуске создаются таблицы и демо-примеры с пометкой «ТЕСТ»
CMD ["sh", "-c", "python scripts/local_setup.py && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
