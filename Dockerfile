# Planning Alpha API + web app, for Render, Cloud Run or any container host.
# Build:  docker build -t planning-alpha .
# Run:    docker run -p 8080:8080 planning-alpha
# With real models: put the "artifacts" branch contents in deploy/artifacts before building
# (the deploy workflow does this).

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=8080
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY config ./config
COPY excel ./excel
RUN pip install --upgrade pip && pip install .

# Real artifacts if present; otherwise a synthetic demo build is made at image build time,
# so the container always starts with something to serve.
COPY deploy/artifacts ./artifacts
RUN if [ ! -f artifacts/manifest.json ]; then pa build --synthetic --out artifacts; fi

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app
# PA_ROOT: the installed package lives in site-packages, so point it at config/ and excel/ here.
ENV PA_ARTIFACTS=/app/artifacts PA_DEMO_IF_EMPTY=0 PA_ROOT=/app
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/v1/health')"
# WEB_CONCURRENCY sets the number of workers (each holds the models: about 435 MB). Render's
# 512 MB plans need 1; the default of 2 suits hosts with 1 GB or more.
CMD ["sh", "-c", "uvicorn planning_alpha.api.app:app --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY:-2} --proxy-headers --forwarded-allow-ips '*'"]
