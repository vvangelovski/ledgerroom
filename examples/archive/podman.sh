#!/bin/sh
set -eu
engine=${LEDGER_CONTAINER_ENGINE:-podman}
RUSTFS_ACCESS_KEY=ledgerroomtest
RUSTFS_SECRET_KEY=$(python -c 'import secrets;print(secrets.token_hex(24))')
export RUSTFS_ACCESS_KEY RUSTFS_SECRET_KEY
case "$(uname -m)" in
  x86_64|amd64) digest=731e5da6197ab36a70be97a3fc094e9b56958c2f6ec2c1386189c5817f28b249 ;;
  aarch64|arm64) digest=502109e401e377cb4bfb3fd3e2980aebaadbe21fd9db859deb967030107e6af7 ;;
  *) echo 'Unsupported Podman architecture' >&2; exit 2 ;;
esac
id=$("$engine" run --rm -d -p 127.0.0.1::9000 -e RUSTFS_ACCESS_KEY -e RUSTFS_SECRET_KEY docker.io/rustfs/rustfs@sha256:$digest)
trap '"$engine" stop -t 30 "$id" >/dev/null' EXIT
port=$("$engine" port "$id" 9000/tcp | cut -d: -f2)
export ARCHIVE_TEST_PORT="${port:?Missing port}"
if [ "${1:-}" = pitr ]; then sh examples/archive/pitr.sh; exit 0; fi
if [ "${1:-}" = cross ]; then sh examples/archive/cross.sh; exit 0; fi
python -m django test examples.archive.checks --settings=tests.settings
if [ "${1:-}" = drill ]; then python -m examples.archive.drill; fi
