# Aapke Liye - one container that serves the website AND the API from the same address.
# Same address = no extra CORS checks in the browser = faster requests.

# 1) Build the website (React/Vite)
FROM node:22-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Empty API address = "use the same address the page came from"
ENV VITE_API_URL="" VITE_MESH_URL="" VITE_DEMO_MODE=false
RUN npm run build

# 2) Run the backend (FastAPI), which also serves the built website
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=web /app/frontend/dist frontend/dist
WORKDIR /app/backend
# Render gives the port in $PORT
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
