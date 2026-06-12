# Stage 1: build frontend assets.
FROM node:22-alpine AS frontend-builder

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# Stage 2: build Python dependencies.
FROM python:3.11-slim AS python-builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libffi-dev \
    libssl-dev \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

# Stage 3: final runtime image.
FROM python:3.11-slim AS final

WORKDIR /app

ENV PATH=/root/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=python-builder /root/.local /root/.local
COPY . .
RUN rm -rf \
    frontend/src \
    frontend/public \
    frontend/node_modules \
    frontend/package.json \
    frontend/package-lock.json \
    frontend/vite.config.js \
    frontend/eslint.config.js \
    frontend/README.md \
    frontend/index.html
COPY --from=frontend-builder /frontend/dist ./frontend/dist

EXPOSE 8000

CMD ["python", "main.py"]

# Stage 4: frontend nginx image.
FROM nginx:alpine AS web

COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=frontend-builder /frontend/dist /usr/share/nginx/html
