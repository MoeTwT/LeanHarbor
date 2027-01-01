FROM docker.io/library/python:3.15-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git curl build-essential zstd libgmp-dev libuv1-dev pkg-config && \
    rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 10001 checker && install -d -o checker -g checker /mirror /data
ENV PATH="/opt/elan/bin:${PATH}" ELAN_HOME=/data/elan HOME=/home/checker PYTHONUNBUFFERED=1 GIT_TERMINAL_PROMPT=0
RUN curl -fsSL --retry 3 https://github.com/leanprover/elan/releases/download/v4.5.0/elan-x86_64-unknown-linux-gnu.tar.gz -o /tmp/elan.tar.gz && \
    echo '797beeb1244d07a6887942f85b32b5c03339c5a69adbb24ffa6ca747eb6bd5e4  /tmp/elan.tar.gz' | sha256sum -c - && \
    tar xzf /tmp/elan.tar.gz -C /tmp && ELAN_HOME=/opt/elan /tmp/elan-init -y --no-modify-path --default-toolchain none && \
    chmod 755 /opt/elan /opt/elan/bin && rm /tmp/elan-init /tmp/elan.tar.gz
WORKDIR /home/checker
COPY baseline_revisions.py intake.py verification_records.py work_cache.py warning_policy.py resources.py lake_sources.py api_v1.py reports.py sharing.py evidence.py scheduling.py checkpoints.py harbor.py dashboard.py proof_guard.py proof_diff.py proof_policy.py theorem_lock.py theorem_browser.py journal.py lean_diagnostics.py failure.py audit.py checks.py credentials.py transfer.py replay_stats.py versions.py /opt/
COPY docs/openapi.json /opt/docs/openapi.json
COPY web /opt/web
RUN chmod 644 /opt/docs/openapi.json /opt/*.py && chmod -R a+rX /opt/web && \
    install -d -o checker -g checker /registry /reports /journal /credentials && chmod 700 /credentials
USER checker
ENTRYPOINT ["python3", "/opt/harbor.py"]
