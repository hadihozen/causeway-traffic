# backend/Dockerfile - the API image (uvicorn app.main:app).
#
# Written, not built (Phase 12 preparation, 26 November 2026 local). The base
# image was not downloaded. No "docker build" and no "docker pull" was run.
# The owner builds it later from the PROJECT ROOT (runbook R-5):
#     docker build -f backend/Dockerfile -t causeway-api:local .
#
# - Build context: the project root. In the image the code sits at
#   /app/backend/app, so PROJECT_ROOT (config.py) is /app. The backend is not
#   pip-installed: that would move config.py and break PROJECT_ROOT.
# - Only backend/requirements.txt is installed: the API set, free of PyTorch
#   and Ultralytics. Nothing from ml/ is copied. The API writes no file.
# - One process, no "--workers" (see the docstring of app/main.py).
# - The start command forces APP_ENV=production. DEMO_MODE=true is then
#   refused by the settings. Never set a start-command override on the host:
#   it would skip this command.
# - No secret is written here. DATABASE_URL, JWT_SECRET_KEY and the other
#   values come from the host's environment at run time.
# - Base image tag: "3.13-slim" is listed in the docker-library file
#   library/python (read 26 November 2026 local, 25 November UTC).
#   "useradd" in the slim image is UNVERIFIED until the first build.
# - No HEALTHCHECK: whether the host uses it is UNVERIFIED. The health path
#   is /api/v1/health.

ARG PYTHON_IMAGE=python:3.13-slim
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production

# A system user without a login shell and without a home folder.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin causeway

WORKDIR /app/backend

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -r requirements.txt

COPY backend/app /app/backend/app
COPY backend/alembic /app/backend/alembic
COPY backend/alembic.ini /app/backend/alembic.ini

USER 10001

# Render sets PORT; its documented default is 10000
# (render.com/docs/environment-variables, read 26 November 2026 local).
EXPOSE 10000

CMD ["sh", "-c", "export APP_ENV=production; exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-10000}\""]
