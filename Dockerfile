FROM python:3.12-slim
ARG HELM_VERSION=v3.16.2
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates \
 && ARCH="$(dpkg --print-architecture)" \
 && curl -fsSL "https://get.helm.sh/helm-${HELM_VERSION}-linux-${ARCH}.tar.gz" \
    | tar -xz --strip-components=1 -C /usr/local/bin "linux-${ARCH}/helm" \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY controller.py .
COPY charts/demo-app charts/demo-app
COPY charts/edge-proxy charts/edge-proxy
ENV CHARTS=/app/charts LOCK_FILE=/data/last_failover.lock
CMD ["python3", "-u", "/app/controller.py"]
