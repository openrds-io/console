#!/usr/bin/env bash
# The inside-the-container half of packaging/repo.sh: sign and add one openrds package.
# In: CHANNEL, DEB; /gnupg (the signing key), /dist (repo and repo-state).
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
if ! command -v reprepro >/dev/null || ! command -v gpg >/dev/null; then
  apt-get update -qq
  apt-get install -y -qq reprepro gnupg >/dev/null
fi

export GNUPGHOME=/gnupg
chmod 700 "$GNUPGHOME"
if ! gpg --list-secret-keys --with-colons 2>/dev/null | grep -q '^sec'; then
  echo "==> making the openrds signing key (kept outside the repo, in OPENRDS_PKGS_GNUPG)"
  gpg --batch --passphrase '' --quick-gen-key "OpenRDS packages <packages@openrds.io>" ed25519 sign never
fi
key="$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/ {print $10; exit}')"

# reprepro's own records stay out of the tree that gets published.
state="/dist/repo-state/openrds/$CHANNEL"
out="/dist/repo/openrds/$CHANNEL"
mkdir -p "$state/conf" "$out"
cat > "$state/conf/distributions" <<CONF
Origin: OpenRDS
Label: OpenRDS
Codename: trixie
Architectures: amd64 arm64
Components: main
Description: OpenRDS (API, console and openrds command), $CHANNEL channel, Debian 13
SignWith: $key
CONF

# One version per suite: a rebuild of the same version replaces the old one (reprepro refuses a second,
# different file under one name). Published channels should get new versions.
reprepro -b "$state" --outdir "$out" remove trixie openrds >/dev/null 2>&1 || true
reprepro -b "$state" --outdir "$out" deleteunreferenced >/dev/null 2>&1 || true
reprepro -b "$state" --outdir "$out" includedeb trixie "$DEB"
reprepro -b "$state" --outdir "$out" list trixie
gpg --armor --export "$key" > /dist/repo/openrds/key.asc
echo "Signed with $key"
