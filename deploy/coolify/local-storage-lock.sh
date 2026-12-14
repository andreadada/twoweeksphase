#!/bin/sh
set -eu
umask 077
# The standalone full-backup command takes the same lock.
# Never delete the lock file while a server or backup may hold it.
exec flock -n -F /data/.twp-storage.lock /usr/local/bin/sharedworld-entrypoint "$@"
