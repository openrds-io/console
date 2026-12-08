#!/usr/bin/env bash
# Build OpenRDS's Debian 13 package: openrds-api (with its worker), the web console and
# the openrds command, in one .deb.
#
#   packaging/build.sh   -> dist/openrds_<version>_<arch>~debian13.deb
#
# The api, cli and incus-console repos must be checked out beside this one (~/dev/openrds-io/{api,cli-src,incus-console,console-src}):
# the package is built from all four as they are on disk. The cli is the private cli-src (where it is
# developed; the public cli checkout is only its release snapshot), or cli where there is no cli-src. Needs docker or podman (on a
# Mac: Colima or Docker Desktop). The package is built inside a Debian 13 container, so
# its bundled Python environment matches Debian 13's Python: the OpenRDS base image when
# docker or podman has it (packaging/base-image.sh puts it there), whose wheel cache makes
# the build need neither apt nor PyPI; otherwise debian:13.
#
# Settings (environment): CONTAINER_TOOL=docker|podman  PLATFORM=linux/amd64
# (default: this machine's own architecture; packages are per architecture)
# BUILD_IMAGE (default: openrds/debian13-base:latest if it's there and PLATFORM isn't set,
# else debian:13).

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
UI="$(dirname "$HERE")"
TOP="$(dirname "$UI")"
DIST="$UI/dist"

die() { echo "build.sh: $*" >&2; exit 1; }

[ -f "$TOP/api/openrds/__init__.py" ] || die "no api repo at $TOP/api"
CLI="$TOP/cli-src"
[ -f "$CLI/openrds_cli/__init__.py" ] || CLI="$TOP/cli"
[ -f "$CLI/openrds_cli/__init__.py" ] || die "no cli repo at $TOP/cli-src or $TOP/cli"

INCUS="$TOP/incus-console"
[ -f "$INCUS/app/__init__.py" ] || die "no incus-console repo at $INCUS"
if [ -d "$INCUS/.git" ] && command -v git >/dev/null && [ -n "$(git -C "$INCUS" status --porcelain)" ]; then
  die "incus-console at $INCUS has uncommitted changes: the package is built from what is committed there"
fi

TOOL="${CONTAINER_TOOL:-}"
if [ -z "$TOOL" ]; then
  if command -v docker >/dev/null; then TOOL=docker
  elif command -v podman >/dev/null; then TOOL=podman
  else die "docker or podman is needed"; fi
fi

version() { sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' "$1"; }
VERSION="$(version "$TOP/api/openrds/__init__.py")"
CLI_VERSION="$(version "$CLI/openrds_cli/__init__.py")"
[ -n "$VERSION" ] || die "no version in api/openrds/__init__.py"
[ "$VERSION" = "$CLI_VERSION" ] || die "api is $VERSION but cli is $CLI_VERSION: they are released together"

# (Written so that the empty case also works with the bash 3.2 that macOS ships.)
PLATFORM_ARGS=()
[ -z "${PLATFORM:-}" ] || PLATFORM_ARGS=(--platform "$PLATFORM")

# The base image is this machine's architecture only, so not for a PLATFORM build.
BUILD_IMAGE="${BUILD_IMAGE:-}"
if [ -z "$BUILD_IMAGE" ]; then
  if [ -z "${PLATFORM:-}" ] && "$TOOL" image inspect openrds/debian13-base:latest >/dev/null 2>&1; then
    BUILD_IMAGE=openrds/debian13-base:latest
  else
    BUILD_IMAGE=debian:13
    [ -n "${PLATFORM:-}" ] || echo "==> (no openrds/debian13-base in $TOOL: building on debian:13; packaging/base-image.sh imports it)"
  fi
fi

mkdir -p "$DIST"
echo "==> openrds $VERSION for Debian 13, built on $BUILD_IMAGE"
"$TOOL" run --rm ${PLATFORM_ARGS[@]+"${PLATFORM_ARGS[@]}"} \
  -v "$TOP/api:/src/api:ro" -v "$CLI:/src/cli:ro" -v "$UI:/src/ui:ro" -v "$INCUS:/src/incus:ro" -v "$DIST:/out" \
  -v openrds-pip:/pip-cache -e PIP_CACHE_DIR=/pip-cache \
  -e VERSION="$VERSION" \
  "$BUILD_IMAGE" bash /src/ui/packaging/inside-deb.sh
ls -l "$DIST"/openrds_"$VERSION"_*
