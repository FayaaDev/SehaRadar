# Reuse the project's smoke Chrome, without starting its retained browser service.
FROM ghcr.io/astral-sh/uv:0.9.5@sha256:f459f6f73a8c4ef5d69f4e6fbbdb8af751d6fa40ec34b39a1ab469acd6e289b7 AS uv
FROM epinews-smoke-browser:local AS prototype
USER root
COPY --from=uv /uv /usr/local/bin/uv
RUN uv pip install --python python3 --target /opt/print-libs \
    playwright==1.56.0 pymupdf==1.26.5 pillow==12.0.0 \
    greenlet==3.5.6 pyee==13.0.1 typing-extensions==4.16.0
ENV PYTHONPATH=/opt/print-libs PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
ENTRYPOINT ["python3", "/repo/tests/newsletter/check_print_weekly.py"]
