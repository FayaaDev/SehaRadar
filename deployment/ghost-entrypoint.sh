#!/bin/sh
set -eu
for theme in edition-newsroom-ea97608 seharadar-newsroom; do
    mkdir -p "/var/lib/ghost/content/themes/$theme"
    cp -a "/opt/$theme/." "/var/lib/ghost/content/themes/$theme/"
    chown -R node:node "/var/lib/ghost/content/themes/$theme"
done
if [ -d /var/lib/ghost/content/themes/manfath-newsroom ]; then
    node /opt/legacy-privacy-v1.cjs /var/lib/ghost/content/themes/manfath-newsroom
    chown -R node:node /var/lib/ghost/content/themes/manfath-newsroom
fi
exec docker-entrypoint.sh "$@"
