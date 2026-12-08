#!/usr/bin/env bash
# The openrds package (packaging/build.sh: the API, the console and the openrds command, in one .deb) as a signed
# apt repository on pkgs.openrds.io, under openrds/ only:
#
#   dist/repo/openrds/key.asc                       the key that signs it (openrds's own)
#   dist/repo/openrds/<channel>/dists/trixie/...    what apt reads
#   dist/repo/openrds/<channel>/pool/...            the packages
#
#   packaging/repo.sh build [channel]   add the newest dist/openrds_*~debian13.deb (default channel: testing)
#   packaging/repo.sh serve             serve dist/repo on port 8080, for a quick try
#   packaging/repo.sh publish           copy dist/repo/openrds to s3://$OPENRDS_PKGS_BUCKET/openrds (aws CLI and its
#                                       credentials; default bucket openrds-pkgs, the one behind pkgs.openrds.io)
#
# Other products on pkgs.openrds.io (incus-console) have their own folders and keys: this never touches them.
# reprepro and gpg run in a Debian 13 container (docker or podman). The signing key lives outside the repo, in
# $OPENRDS_PKGS_GNUPG (default ~/.openrds-pkgs-gnupg), made on first use: keep a copy somewhere safe, as a new key
# means every user fetches key.asc again. Users add:
#
#   curl -fsSL https://pkgs.openrds.io/openrds/key.asc | sudo tee /etc/apt/keyrings/openrds.asc >/dev/null
#   /etc/apt/sources.list.d/openrds.sources:
#     Types: deb
#     URIs: https://pkgs.openrds.io/openrds/testing
#     Suites: trixie
#     Components: main
#     Signed-By: /etc/apt/keyrings/openrds.asc
#   sudo apt-get update && sudo apt-get install openrds

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
DIST="$(dirname "$HERE")/dist"
GNUPG="${OPENRDS_PKGS_GNUPG:-$HOME/.openrds-pkgs-gnupg}"
BUCKET="${OPENRDS_PKGS_BUCKET:-openrds-pkgs}"
PORT=8080

die() { echo "repo.sh: $*" >&2; exit 1; }

build() {
  local channel="${1:-testing}" newest tool
  [[ "$channel" =~ ^[a-z][a-z0-9.-]*$ ]] || die "a channel is a name such as testing or stable"
  newest="$(ls "$DIST"/openrds_*~debian13.deb 2>/dev/null | sort -V | tail -n1 || true)"
  [ -n "$newest" ] || die "no openrds package in dist/. Run: packaging/build.sh"
  if [ -n "${CONTAINER_TOOL:-}" ]; then tool="$CONTAINER_TOOL"
  elif command -v docker >/dev/null; then tool=docker
  elif command -v podman >/dev/null; then tool=podman
  else die "docker or podman is needed"; fi
  mkdir -p "$GNUPG" "$DIST/repo/openrds" "$DIST/repo-state"
  chmod 700 "$GNUPG"
  echo "==> $(basename "$newest") into openrds/$channel"
  "$tool" run --rm -v "$HERE:/packaging:ro" -v "$DIST:/dist" -v "$GNUPG:/gnupg" \
    -e CHANNEL="$channel" -e DEB="/dist/$(basename "$newest")" \
    debian:13 bash /packaging/inside-repo.sh
  echo "Repository: dist/repo/openrds/$channel (key: dist/repo/openrds/key.asc)"
}

serve() {
  [ -d "$DIST/repo/openrds" ] || die "nothing to serve yet. Run: packaging/repo.sh build"
  echo "Serving dist/repo at http://0.0.0.0:$PORT/ (URIs: http://<this machine>:$PORT/openrds/<channel>). Ctrl-C stops."
  exec python3 -m http.server "$PORT" --bind 0.0.0.0 --directory "$DIST/repo"
}

# The index files change with every build, so caches keep them a minute; the packages and the key, a day.
publish() {
  local src="$DIST/repo/openrds" dst="s3://$BUCKET/openrds"
  [ -f "$src/key.asc" ] || die "nothing to publish yet. Run: packaging/repo.sh build"
  # Refuse a stale repository: the newest package in dist/ must be in some channel already, or the upload
  # would republish the previous release.
  local newest version
  newest="$(ls "$DIST"/openrds_*~debian13.deb 2>/dev/null | sort -V | tail -n1 || true)"
  if [ -n "$newest" ]; then
    version="$(basename "$newest")"; version="${version#openrds_}"; version="${version%%_*}"
    compgen -G "$src/*/pool/main/o/openrds/openrds_${version}_*.deb" >/dev/null \
      || die "dist/ has openrds $version, but dist/repo does not. Run: packaging/repo.sh build [channel]"
  fi
  command -v aws >/dev/null || die "the aws CLI is needed"
  echo "==> $src to $dst"
  # New packages first, then the indexes that name them, then old packages go: a machine updating meanwhile
  # never sees an index naming a missing file.
  local pool=(--exclude '*' --include '*/pool/*' --cache-control 'public, max-age=86400')
  aws s3 sync "$src" "$dst" "${pool[@]}"
  aws s3 cp "$src/key.asc" "$dst/key.asc" --cache-control 'public, max-age=86400' --content-type 'text/plain'
  aws s3 sync "$src" "$dst" --delete --exclude '*' --include '*/dists/*' --cache-control 'public, max-age=60'
  aws s3 sync "$src" "$dst" --delete "${pool[@]}"
  echo "Published: https://pkgs.openrds.io/openrds/"
}

case "${1:-}" in
  build) build "${2:-}" ;;
  serve) serve ;;
  publish) publish ;;
  *) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
