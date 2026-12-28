FROM node:24.24.0-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS browser
WORKDIR /work
COPY package.json package-lock.json tsconfig.json ./
RUN npm ci --no-fund --no-audit
COPY web ./web
RUN npm run build

FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /opt/netdoctor
COPY control/requirements.txt ./control/
RUN python -m pip install --no-cache-dir --no-deps --only-binary=:all: -r control/requirements.txt && python -m pip check
COPY common/__init__.py common/files.py common/metrics.py common/environment.py ./common/

FROM runtime AS point
COPY control/__init__.py control/point.py control/status.py control/watch.py ./control/
USER 10001:10001
CMD ["python","-m","uvicorn","control.point:create_app","--factory","--host","0.0.0.0","--port","8711","--no-proxy-headers","--no-access-log","--limit-concurrency","128"]

FROM point AS lab-observer
COPY deploy/__init__.py deploy/observer.py ./deploy/
CMD ["python","-m","deploy.observer"]

FROM runtime AS application
COPY server/requirements.txt ./server/
RUN python -m pip install --no-cache-dir --no-deps --only-binary=:all: -r server/requirements.txt && python -m pip check
COPY common/publication.py common/signals.py common/site.py ./common/
COPY server/ ./server/
COPY --from=browser /work/dist/portal ./dist/portal
COPY --from=browser /work/dist/studio ./dist/studio
COPY --from=browser /work/dist/pilot ./dist/pilot
COPY --from=browser /work/dist/install ./dist/install
USER 10001:10001
CMD ["python","-m","uvicorn","server.app:factory","--factory","--host","0.0.0.0","--port","8710","--no-proxy-headers","--no-access-log","--limit-concurrency","128"]

FROM application AS operator
COPY deploy/__init__.py deploy/roles.sql deploy/compose.*.yaml deploy/*.Caddyfile ./deploy/
COPY deploy/company/*.py ./deploy/company/
COPY deploy/offline.py ./deploy/
ENTRYPOINT ["python","-m","deploy.company"]
CMD ["--help"]

FROM application AS provision
COPY deploy/__init__.py deploy/provision.py deploy/roles.sql ./deploy/
CMD ["python","-m","deploy.provision"]

FROM provision AS preview
COPY deploy/prepare.py ./deploy/
COPY deploy/preview/__init__.py deploy/preview/seed.py deploy/preview/episode.json ./deploy/preview/
CMD ["python","-m","deploy.preview.seed"]
