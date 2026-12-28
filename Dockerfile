FROM node:24-slim AS web
WORKDIR /web
COPY frontend/regulaflow-ui/package.json frontend/regulaflow-ui/package-lock.json ./
RUN npm ci
COPY frontend/regulaflow-ui/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY --from=web /web/dist frontend/regulaflow-ui/dist/
CMD ["sh", "-c", "cd backend && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
