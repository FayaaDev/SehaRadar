#!/bin/sh
set -eu
for theme in edition-epinews-ea97608 epinews; do
    mkdir -p "/var/lib/ghost/content/themes/$theme"
    cp -a "/opt/$theme/." "/var/lib/ghost/content/themes/$theme/"
    chown -R node:node "/var/lib/ghost/content/themes/$theme"
done
if [ -d /var/lib/ghost/content/themes/manfath-newsroom ]; then
    node /opt/legacy-branding-v1.cjs /var/lib/ghost/content/themes/manfath-newsroom
    node /opt/legacy-privacy-v1.cjs /var/lib/ghost/content/themes/manfath-newsroom
    for template in custom-newsletter.hbs tag-weekly-newsletter.hbs; do
        cp "/opt/edition-epinews-ea97608/$template" "/var/lib/ghost/content/themes/manfath-newsroom/$template"
    done
    cp /opt/edition-epinews-ea97608/assets/css/newsroom-newsletter.css /var/lib/ghost/content/themes/manfath-newsroom/assets/css/newsroom-newsletter.css
    chown -R node:node /var/lib/ghost/content/themes/manfath-newsroom
fi
node /opt/install-weekly-access-v1.cjs
node /opt/install-feedback-v1.cjs
node /opt/install-print-v1.cjs
node /opt/install-weekly-editor-v1.cjs
exec docker-entrypoint.sh "$@"
