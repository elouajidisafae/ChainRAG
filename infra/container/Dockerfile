FROM debian:bookworm-slim AS fabric-tools
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
RUN mkdir /fabric && curl -fsSL "https://github.com/hyperledger/fabric/releases/download/v2.5.15/hyperledger-fabric-linux-${TARGETARCH}-2.5.15.tar.gz" | tar -xz -C /fabric

FROM fabric-tools AS fabric-init
ENV PATH="/fabric/bin:$PATH" FABRIC_CFG_PATH=/fabric/config
COPY infra/container/fabric-init.sh infra/container/configtx.yaml infra/container/cryptogen.yaml /chainrag/infra/container/
ENTRYPOINT ["bash", "/chainrag/infra/container/fabric-init.sh"]

FROM golang:1.24-bookworm AS chaincode-build
WORKDIR /chainrag
COPY blockchain/chaincodes/ blockchain/chaincodes/
RUN --mount=type=cache,target=/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    mkdir -p /out && for name in document_registry workspace_governance audit_registry; do \
      (cd "blockchain/chaincodes/$name" && CGO_ENABLED=0 go build -o "/out/$name" .) || exit 1; \
    done

FROM debian:bookworm-slim AS chaincode
COPY --from=chaincode-build /out/ /usr/local/bin/
COPY infra/container/chaincode.sh /usr/local/bin/chaincode.sh
ENTRYPOINT ["bash", "/usr/local/bin/chaincode.sh"]

FROM python:3.11-slim-bookworm AS application
WORKDIR /chainrag
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    FABRIC_CFG_PATH=/etc/hyperledger/fabric CHAINRAG_FABRIC_STATE=/fabric-state
COPY --from=fabric-tools /fabric/bin/peer /usr/local/bin/peer
COPY --from=fabric-tools /fabric/config/core.yaml /etc/hyperledger/fabric/core.yaml
COPY rag/pyproject.toml /chainrag/rag/pyproject.toml
COPY rag/src /chainrag/rag/src
COPY backend/requirements-history.txt audit/requirements.txt /chainrag/requirements/
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install 'torch==2.6.0+cpu' --index-url https://download.pytorch.org/whl/cpu && \
    python -m pip install ./rag 'qdrant-client>=1.19,<1.21' -r requirements/requirements-history.txt -r requirements/requirements.txt
COPY backend /chainrag/backend
COPY audit /chainrag/audit
COPY blockchain/gateway /chainrag/blockchain/gateway
COPY infra/container/bootstrap.py infra/container/app.sh /chainrag/infra/container/
ENTRYPOINT ["bash", "/chainrag/infra/container/app.sh"]

FROM node:22-bookworm-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit
COPY frontend/ ./
RUN npm run build

FROM nginx:1.28-alpine AS frontend
COPY --from=frontend-build /frontend/dist/ /usr/share/nginx/html/
COPY infra/container/nginx.conf /etc/nginx/conf.d/default.conf

FROM ollama/ollama:0.11.10 AS ollama-source
FROM ubuntu:24.04 AS ollama
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libgomp1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ollama-source /bin/ollama /bin/ollama
COPY --from=ollama-source /usr/lib/ollama/libggml-cpu*.so /usr/lib/ollama/
COPY --from=ollama-source /usr/lib/ollama/libggml-base.so /usr/lib/ollama/
ENV OLLAMA_HOST=0.0.0.0:11434
ENTRYPOINT ["/bin/ollama"]
CMD ["serve"]
