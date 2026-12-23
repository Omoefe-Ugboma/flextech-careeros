# CareerOS production image: the API and the built frontend, one origin.
# Build context: the repository root (see .dockerignore; no .env file,
# database or virtual environment is ever copied in).

# ---- 1. Frontend build -------------------------------------------------
FROM node:22-alpine AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# VITE_API_BASE_URL is left unset: the app calls the API on its own origin.
# Demo build: every page says the data is synthetic (P-0 not signed off).
ARG VITE_DEMO_MODE=true
ENV VITE_DEMO_MODE=${VITE_DEMO_MODE}
RUN npm run build

# ---- 2. Runtime ---------------------------------------------------------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production \
    FRONTEND_DIST_DIR=/app/frontend/dist

WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY backend/ ./
COPY --from=frontend /src/frontend/dist /app/frontend/dist
COPY deploy/entrypoint.sh /usr/local/bin/entrypoint.sh
# Read by scripts/database_role.py.
COPY deploy/neon-app-role.sql /app/deploy/neon-app-role.sql

# The app runs as this unprivileged user; the entrypoint only uses root
# to give it the mounted CV volume, then drops privileges.
RUN useradd --create-home --uid 10001 careeros \
    && chmod 0755 /usr/local/bin/entrypoint.sh \
    && mkdir -p storage/cvs && chown -R careeros:careeros storage

EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
# --no-access-log: Uvicorn's access log writes full URLs, query strings
# included, and reset and verification links carry their token there.
# The app's own request log (app.request) records method, path and
# status without the query string.
CMD ["uvicorn", "app.serve:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-access-log"]
