# 异或馈线立方体工作台镜像
# coqc 由 Debian 官方包提供（bookworm: coq 8.16），Python 仅用标准库。
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    XF_DATA_DIR=/data \
    XF_PROOF_DIR=/proofs \
    XF_COQ_WORK=/opt/coq-work \
    XF_HOST=0.0.0.0 \
    XF_PORT=8080

RUN apt-get update \
    && apt-get install -y --no-install-recommends coq ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && coqc --version

WORKDIR /app
COPY app /app/app
COPY run_server.py /app/run_server.py

# 预编译共享证明库到镜像内目录（不在挂载卷上，不会被覆盖），
# 使首次立方体核验即走热路径；coqrunner 在 .vo 缺失时也会自动重建。
RUN mkdir -p /opt/coq-work/XorFeeder \
    && cp /app/app/coq/ProofLib.v /opt/coq-work/XorFeeder/ProofLib.v \
    && coqc -q -R /opt/coq-work XorFeeder XorFeeder/ProofLib.v \
    && mkdir -p /data /proofs

EXPOSE 8080
# 内存上限在 compose 层强制为 384MiB
CMD ["python3", "-I", "/app/run_server.py"]
