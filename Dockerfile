# Agentic desk in one container: backend/server.py (standard-library HTTP server + SQLite) serving frontend/.
# Built and smoke-tested on every push by .github/workflows/docker.yml (GitHub Actions).
#
#   docker build -t agentic-desk .
#   docker run -e APP_PASSWORD=demo -e PORT=8001 -p 127.0.0.1:8001:8001 agentic-desk python demo_server.py   # demo
# For the real desk use docker-compose.yml (docker compose up -d desk), not `docker run --env-file backend/.env`:
# docker run keeps the quotes around the Commerce secret as part of the value, and HOST=127.0.0.1 and DESK_DB=
# from the file override the values below (the server would listen only inside the container, database off the volume).
FROM python:3.13-slim

# HOST 0.0.0.0 makes the server refuse to start without APP_PASSWORD (see server.py).
# AUTO_PUBLISH_MINUTES=0: the container has no git or push rights; publish snapshot.js from the team machine.
# TZ: the desk's timestamps and the Monday token-week are in Korean time (POSIX form, no tzdata needed).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    DESK_DB=/data/agent.db \
    AUTO_PUBLISH_MINUTES=0 \
    TZ=KST-9

# ffmpeg is only needed to render YouTube Shorts (social.py): docker build --build-arg WITH_FFMPEG=1 .
ARG WITH_FFMPEG=0
RUN if [ "$WITH_FFMPEG" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /app
COPY backend/requirements.lock backend/requirements.lock
RUN pip install --no-cache-dir -r backend/requirements.lock

COPY backend/ backend/
COPY frontend/ frontend/

# Run as a normal user. backend/ stays writable: the Naver token cache (.token.json) and exports/ live there.
RUN useradd --create-home desk && mkdir -p /data && chown -R desk /data /app/backend
USER desk
WORKDIR /app/backend
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=4)" || exit 1

CMD ["python", "server.py"]
