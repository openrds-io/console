#!/usr/bin/env bash
# Puts the OpenRDS base image (openrds-io/base-images) into docker or podman as openrds/debian13-base, for
# packaging/build.sh to build the .deb on: it has Python's venv and every wheel the package's venv needs, so the
# build needs neither apt nor PyPI.
#
#   packaging/base-image.sh [<tarball path or URL>]
#
# Default: the newest base image release for this machine's architecture. A path or URL is checked against the
# .sha256 beside it, when there is one. Nothing is downloaded when the newest is already here. The image is tagged
# openrds/debian13-base:sha-<first 12 of its sha256> and :latest.
# Settings (environment): CONTAINER_TOOL=docker|podman
set -euo pipefail

die() { echo "base-image.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }

TOOL="${CONTAINER_TOOL:-}"
if [ -z "$TOOL" ]; then
  if command -v docker >/dev/null; then TOOL=docker
  elif command -v podman >/dev/null; then TOOL=podman
  else die "docker or podman is needed"; fi
fi
case $(uname -m) in
  x86_64) ARCH=amd64 ;;
  aarch64|arm64) ARCH=arm64 ;;
  *) die "unsupported architecture $(uname -m)" ;;
esac
SRC=${1:-https://github.com/openrds-io/base-images/releases/latest/download/openrds-debian13-base-$ARCH.tar.gz}
NAME=openrds/debian13-base
have() { "$TOOL" image inspect "$1" >/dev/null 2>&1; }

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# The expected sha256: from the .sha256 beside the tarball, if there is one.
want=
case $SRC in
  http://*|https://*|file://*)
    curl -fsSL --retry 3 -o "$tmp/sha256" "$SRC.sha256" || die "could not download $SRC.sha256"
    want=$(cut -d' ' -f1 "$tmp/sha256") ;;
  *)
    [ -f "$SRC" ] || die "no such file: $SRC"
    [ ! -f "$SRC.sha256" ] || want=$(cut -d' ' -f1 "$SRC.sha256") ;;
esac
if [ -n "$want" ] && have "$NAME:sha-${want:0:12}"; then
  "$TOOL" tag "$NAME:sha-${want:0:12}" "$NAME:latest"
  say "$NAME:latest is the newest base image (sha-${want:0:12}): nothing to do"
  exit 0
fi

case $SRC in
  http://*|https://*|file://*)
    say "Downloading $SRC"
    curl -fL --retry 3 -o "$tmp/image.tar.gz" "$SRC"
    tarball=$tmp/image.tar.gz ;;
  *) tarball=$SRC ;;
esac
got=$(sha256 "$tarball" | cut -d' ' -f1)
[ -z "$want" ] || [ "$got" = "$want" ] || die "the tarball's sha256 is $got, its .sha256 says $want"

# An Incus image tarball holds metadata.yaml and rootfs/: the container image is rootfs/, moved to the top. Done as
# a stream from one tar to the next, so no root is needed and nothing is unpacked to disk; owners and modes come
# from the tar headers as they are.
say "Importing it into $TOOL as $NAME:sha-${got:0:12}"
python3 -I - "$tarball" "$tmp/version" <<'PY' | "$TOOL" import - "$NAME:sha-${got:0:12}" >/dev/null
import re, sys, tarfile
src, version_file = sys.argv[1], sys.argv[2]
with tarfile.open(src, "r|gz") as tin, tarfile.open(fileobj=sys.stdout.buffer, mode="w|", format=tarfile.PAX_FORMAT) as tout:
    for m in tin:
        name = m.name.removeprefix("./")
        if name == "metadata.yaml":
            text = tin.extractfile(m).read().decode()
            v = re.search(r'openrds\.base_version:\s*"?([^"\s]+)', text)
            open(version_file, "w").write(v.group(1) if v else "unknown")
            continue
        if not (name == "rootfs" or name.startswith("rootfs/")):
            continue                                   # templates/ and the rest: Incus's, not the container's
        m.name = "." + name.removeprefix("rootfs")      # rootfs/etc/x -> ./etc/x, rootfs -> .
        if m.islnk():                                  # hard links name another member: strip it there too
            m.linkname = "." + m.linkname.removeprefix("./").removeprefix("rootfs")
        # A long name also sits in the member's pax header, which tarfile would write in place of the new one.
        m.pax_headers.pop("path", None)
        if m.islnk():
            m.pax_headers.pop("linkpath", None)
        tout.addfile(m, tin.extractfile(m) if m.isfile() else None)
PY
"$TOOL" tag "$NAME:sha-${got:0:12}" "$NAME:latest"
say "$NAME:latest is base image $(cat "$tmp/version" 2>/dev/null || echo '?') (sha-${got:0:12})"
