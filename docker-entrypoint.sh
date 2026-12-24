#!/bin/sh
set -eu

DATA_PATH="${DATA_DIR:-/app/data}"
mkdir -p "$DATA_PATH"

if [ "$(id -u)" = "0" ]; then
  chown -R appuser:appuser "$DATA_PATH"
  exec gosu appuser "$@"
fi

exec "$@"
