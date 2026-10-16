# Official multi-arch manifest resolved read-only on 2026-10-15. Never use latest.
FROM nousresearch/hermes-agent@sha256:36099926da316742423544e055d4734777105ffe6341873af5459b957d0c2919
USER root
# No package install or secret/profile copy. Volume ownership is pre-provisioned
# offline at cutover; entrypoint MUST NOT chown or silently create a new profile.
COPY deployment/seha-bot/start.py /usr/local/lib/seha-bot-start.py
COPY deployment/hermes-seha-voting/ /opt/seha-voting/
ENV PYTHONDONTWRITEBYTECODE=1
USER 10000:10000
WORKDIR /workspace
# Bypass upstream root/s6 initialization. Compose init reaps; no in-process
# automatic gateway restarts. A failed gateway exits for explicit intervention.
ENTRYPOINT ["/opt/hermes/.venv/bin/python", "/usr/local/lib/seha-bot-start.py"]
CMD []
