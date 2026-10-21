FROM node:22.22.0-bookworm-slim AS node

FROM oven/bun:1.4.0 AS dependencies
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY package.json bun.lock ./
RUN bun install --frozen-lockfile

FROM dependencies AS build
COPY . .
RUN bunx wrangler types worker-configuration.d.ts && bun run typecheck && bun run test && bun run build

FROM oven/bun:1.4.0 AS runtime
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY --from=build --chown=bun:bun /app/node_modules ./node_modules
COPY --from=build --chown=bun:bun /app/dist ./dist
COPY --from=build --chown=bun:bun /app/package.json ./package.json
USER bun
ENV WRANGLER_SEND_METRICS=false
EXPOSE 3000
CMD ["bun", "run", "start"]
