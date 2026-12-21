FROM node:24-bookworm-slim AS frontend
WORKDIR /app
COPY package.json package-lock.json .npmrc ./
RUN npm ci --no-audit --no-fund --ignore-scripts
COPY . .
RUN CI=true npm run build

FROM postgrest/postgrest:v14.1 AS postgrest
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libpq5 && rm -rf /var/lib/apt/lists/*
COPY --from=postgrest /bin/postgrest /usr/local/bin/postgrest
COPY astrict_backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY astrict_backend ./astrict_backend
COPY supabase/schemas ./supabase/schemas
COPY --from=frontend /app/dist ./dist
USER 1000:1000
EXPOSE 8000
CMD ["python", "-m", "astrict_backend.web"]
