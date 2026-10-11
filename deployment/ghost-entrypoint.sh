#!/bin/sh
set -eu
for theme in edition-newsroom-ea97608 seharadar-newsroom; do
    mkdir -p "/var/lib/ghost/content/themes/$theme"
    cp -a "/opt/$theme/." "/var/lib/ghost/content/themes/$theme/"
    chown -R node:node "/var/lib/ghost/content/themes/$theme"
done
exec docker-entrypoint.sh "$@"
