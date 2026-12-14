#!/bin/sh
set -eu
umask 077
if [ -L /data/.twp-storage.lock ] || { [ -e /data/.twp-storage.lock ] && [ ! -f /data/.twp-storage.lock ]; }; then
    echo "Unexpected storage lock object" >&2
    exit 1
fi
exec flock -n -F /data/.twp-storage.lock /usr/local/bin/twp-local-start-locked "$@"
