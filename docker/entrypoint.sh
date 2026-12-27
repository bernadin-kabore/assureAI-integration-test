#!/bin/sh
# Apply migrations, optionally load the sample catalog, then start the server.
set -eu
alembic upgrade head
if [ "${SHOP_SEED_SAMPLE_DATA:-0}" = "1" ]; then
  python -m app.seed
fi
exec "$@"
