FROM python:3.12.12-slim AS dependencies
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12.12-slim AS backend
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=dependencies /install /usr/local
RUN useradd --uid 10001 --create-home epinews \
    && mkdir -p /data/editorial-memory /var/lib/epinews-monitor /var/log/epinews-monitor \
    && chown epinews:epinews /data/editorial-memory /var/lib/epinews-monitor /var/log/epinews-monitor
COPY backend/newsletter/ ./newsletter/
RUN chmod -R a+rX ./newsletter/
USER epinews
EXPOSE 8000
CMD ["uvicorn", "newsletter.app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM dgtlmoon/changedetection.io:0.50.14 AS changedetection
COPY deployment/changedetection_bootstrap.py /app/epinews-bootstrap.py
COPY deployment/fetch_guard.py /app/fetch_guard.py
COPY deployment/epinews_render.py /app/epinews_render.py
CMD ["python", "/app/epinews-bootstrap.py"]

FROM oven/bun:1.4.0-alpine AS monitoring-build
WORKDIR /build
COPY monitoring-web/package.json monitoring-web/bun.lock ./
RUN bun install --frozen-lockfile
COPY monitoring-web/ ./
RUN bun run build

FROM nginxinc/nginx-unprivileged:1.28.0-alpine AS ui
COPY --from=monitoring-build /build/dist/ /usr/share/nginx/html/monitoring/
COPY deployment/nginx.conf /etc/nginx/templates/default.conf.template
COPY --chmod=755 deployment/19-ghost-origin.envsh /docker-entrypoint.d/19-ghost-origin.envsh
USER root
RUN chmod 755 /docker-entrypoint.d/19-ghost-origin.envsh
USER 101
EXPOSE 8080

# Edition ships compiled CSS/JS in this immutable upstream source archive.
FROM python:3.12.12-slim AS edition
ADD --checksum=sha256:b7004576007e4be9468ea7be92f38db1fd1cfc49d6d6948342a50a6806bdd3d7 https://codeload.github.com/TryGhost/Edition/tar.gz/ea97608b985137e8439e96776a57328702e5b81b /tmp/edition.tar.gz
RUN mkdir /theme && tar -xzf /tmp/edition.tar.gz --strip-components=1 -C /theme
COPY deployment/edition/ /adaptation/
RUN python /adaptation/adapt.py /theme

FROM edition AS epinews
COPY deployment/seharadar/ /seharadar-adaptation/
RUN cp -a /theme /epinews && python /seharadar-adaptation/adapt.py /epinews /epinews.zip

FROM ghost:6.67.0-alpine AS ghost
COPY --from=edition /theme/ /opt/edition-epinews-ea97608/
COPY --from=epinews /epinews/ /opt/epinews/
COPY --from=epinews /epinews.zip /opt/epinews.zip
COPY deployment/edition/check.cjs /tmp/check-edition.cjs
RUN node /tmp/check-edition.cjs && rm /tmp/check-edition.cjs
COPY --chmod=755 deployment/ghost-entrypoint.sh /usr/local/bin/epinews-ghost
COPY deployment/legacy-privacy-v1.cjs /opt/legacy-privacy-v1.cjs
COPY deployment/legacy-branding-v1.cjs /opt/legacy-branding-v1.cjs
COPY deployment/weekly-access-v1.cjs deployment/install-weekly-access-v1.cjs deployment/weekly-index.hbs deployment/weekly-post.hbs deployment/weekly-news.hbs deployment/weekly-navigation-v1.hbs deployment/weekly-citation-date-v1.hbs /opt/
COPY deployment/weekly-print-download-v1.js /opt/weekly-print-download-v1.js
COPY deployment/feedback-bridge-v1.cjs deployment/install-feedback-v1.cjs deployment/epinews-feedback-v1.js deployment/epinews-feedback-v1.css /opt/
COPY deployment/print-bridge-v1.cjs deployment/install-print-v1.cjs deployment/epinews-print-v1.js deployment/epinews-print-v1.css /opt/
COPY deployment/weekly-editor-bridge-v1.cjs deployment/install-weekly-editor-v1.cjs deployment/epinews-weekly-v1.js deployment/epinews-weekly-v1.css deployment/weekly-article-order-v1.js /opt/
RUN chmod a+r /opt/print-bridge-v1.cjs /opt/install-print-v1.cjs /opt/epinews-print-v1.js /opt/epinews-print-v1.css \
    && chmod 755 /usr/local/bin/epinews-ghost
ENTRYPOINT ["epinews-ghost"]
CMD ["node", "current/index.js"]

# Upstream multi-architecture image; update the digest when upgrading Chrome.
FROM dgtlmoon/sockpuppetbrowser@sha256:1d8f72d2ce2085faed4232e5ae1e65c02efe5b831a18e127829b267c260b4fb2 AS browser
USER root
RUN apt-get update && apt-get install -y --no-install-recommends iptables util-linux \
    && rm -rf /var/lib/apt/lists/*
COPY deployment/browser-entrypoint.py /usr/local/bin/epinews-browser
COPY deployment/browser-chrome.py /usr/local/bin/epinews-chrome
RUN chmod 755 /usr/local/bin/epinews-browser /usr/local/bin/epinews-chrome
ENV CHROME_BIN=/usr/local/bin/epinews-chrome LOG_LEVEL=INFO
CMD ["/usr/local/bin/epinews-browser"]
