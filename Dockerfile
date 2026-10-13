FROM python:3.12.12-slim AS dependencies
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12.12-slim AS backend
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=dependencies /install /usr/local
RUN useradd --uid 10001 --create-home newsroom
COPY backend/newsletter/ ./newsletter/
USER newsroom
EXPOSE 8000
CMD ["uvicorn", "newsletter.app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM dgtlmoon/changedetection.io:0.50.14 AS changedetection
COPY deployment/changedetection_bootstrap.py /app/newsroom-bootstrap.py
COPY deployment/fetch_guard.py /app/fetch_guard.py
COPY deployment/newsroom_render.py /app/newsroom_render.py
CMD ["python", "/app/newsroom-bootstrap.py"]

FROM nginxinc/nginx-unprivileged:1.28.0-alpine AS ui
COPY deployment/nginx.conf /etc/nginx/templates/default.conf.template
COPY --chmod=755 deployment/19-ghost-origin.envsh /docker-entrypoint.d/19-ghost-origin.envsh
COPY frontend/ /usr/share/nginx/html/admin/
EXPOSE 8080

# Edition ships compiled CSS/JS in this immutable upstream source archive.
FROM python:3.12.12-slim AS edition
ADD --checksum=sha256:b7004576007e4be9468ea7be92f38db1fd1cfc49d6d6948342a50a6806bdd3d7 https://codeload.github.com/TryGhost/Edition/tar.gz/ea97608b985137e8439e96776a57328702e5b81b /tmp/edition.tar.gz
RUN mkdir /theme && tar -xzf /tmp/edition.tar.gz --strip-components=1 -C /theme
COPY deployment/edition/ /adaptation/
COPY docs/tham/*.woff2 /theme/assets/fonts/
RUN python /adaptation/adapt.py /theme

FROM edition AS seharadar
COPY deployment/seharadar/ /seharadar-adaptation/
RUN cp -a /theme /seharadar && python /seharadar-adaptation/adapt.py /seharadar /seharadar-newsroom.zip

FROM ghost:6.67.0-alpine AS ghost
COPY --from=edition /theme/ /opt/edition-newsroom-ea97608/
COPY --from=seharadar /seharadar/ /opt/seharadar-newsroom/
COPY --from=seharadar /seharadar-newsroom.zip /opt/seharadar-newsroom.zip
COPY deployment/edition/check.cjs /tmp/check-edition.cjs
RUN node /tmp/check-edition.cjs && rm /tmp/check-edition.cjs
COPY --chmod=755 deployment/ghost-entrypoint.sh /usr/local/bin/newsroom-ghost
COPY deployment/legacy-privacy-v1.cjs /opt/legacy-privacy-v1.cjs
ENTRYPOINT ["newsroom-ghost"]
CMD ["node", "current/index.js"]

# Upstream multi-architecture image; update the digest when upgrading Chrome.
FROM dgtlmoon/sockpuppetbrowser@sha256:1d8f72d2ce2085faed4232e5ae1e65c02efe5b831a18e127829b267c260b4fb2 AS browser
USER root
RUN apt-get update && apt-get install -y --no-install-recommends iptables util-linux \
    && rm -rf /var/lib/apt/lists/*
COPY deployment/browser-entrypoint.py /usr/local/bin/newsroom-browser
COPY deployment/browser-chrome.py /usr/local/bin/newsroom-chrome
RUN chmod 755 /usr/local/bin/newsroom-browser /usr/local/bin/newsroom-chrome
ENV CHROME_BIN=/usr/local/bin/newsroom-chrome LOG_LEVEL=INFO
CMD ["/usr/local/bin/newsroom-browser"]
