#!/bin/sh
set -eu
node "$(dirname "$0")/install.cjs" /opt/edition-epinews-ea97608 /opt/smoke-brand-assets
exec /usr/local/bin/epinews-ghost "$@"
