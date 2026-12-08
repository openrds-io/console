#!/usr/bin/env bash
# Runs inside a Debian 13 container (see build.sh): builds the .deb from /src/{api,cli,ui,incus}. In the
# OpenRDS base image it needs neither apt nor PyPI: Python's venv is there, and so are the wheels.
#
#   /opt/openrds/venv            openrds-api (with the PostgreSQL driver), openrds-cli, the console's packages, gunicorn
#   /opt/openrds/api             openrds-api's wsgi.py and gunicorn.conf.py
#   /opt/openrds/ui              the web console (app/) and its wsgi.py
#   /opt/openrds/incus-console   Incus Console (app/) and its wsgi.py, run as openrds-incus at /incus/
#   /usr/sbin/openrds-api        the server's own commands, run as the openrds user
#   /usr/sbin/openrds-setup      first-time setup: Incus and ZFS, config, nginx, first admin
#   /usr/bin/openrds             the openrds command
#   /usr/lib/systemd/system/     openrds-api.service, openrds-ui.service, openrds-incus.{service,socket}, openrds-base-image.{service,timer}
#   /usr/share/openrds/          templates that openrds-setup installs
#
# /etc/openrds is made by openrds-setup, not shipped: it holds this server's tokens and keys.
set -euo pipefail

PREFIX=/opt/openrds
WHEELS=/var/cache/openrds/wheels   # the base image's wheel cache
STAGE=/tmp/stage
SRC=/tmp/src
FILES=/src/ui/packaging/files

prepare() {
  export DEBIAN_FRONTEND=noninteractive
  if python3 -c 'import venv, ensurepip' 2>/dev/null && command -v dpkg-deb >/dev/null; then
    echo "==> Python's venv is here already: no apt"
  else
    apt-get update -q
    apt-get install -y -q --no-install-recommends python3 python3-venv ca-certificates
  fi
  # A copy to build from: pip writes into a source tree, and /src is read-only.
  mkdir -p "$SRC"
  tar -C /src --exclude=.git --exclude=.venv --exclude=__pycache__ --exclude='*.egg-info' \
    --exclude=build --exclude=dist --exclude=instance --exclude=.DS_Store \
    -cf - api cli ui incus | tar -C "$SRC" -xf -
}

# The environment is built at its final path, so the paths inside it are right.
# In the base image, from its wheel cache alone (no PyPI: the versions are the ones the image
# was built with); if that lacks something, or there is no cache, from PyPI.
make_venv() {
  local cache=(--no-cache-dir) pip="$PREFIX/venv/bin/pip"
  [ -z "${PIP_CACHE_DIR:-}" ] || cache=(--cache-dir "$PIP_CACHE_DIR")
  python3 -m venv "$PREFIX/venv"
  # The console's own requirements, less the tests and the editable sibling repos.
  grep -vE '^[[:space:]]*(-e|pytest)' "$SRC/ui/requirements.txt" > /tmp/ui-requirements.txt
  # api brings the PostgreSQL driver (psycopg): the metadata store, `database: postgresql+psycopg://...`
  # Incus Console's requirements are the same kind of list (its own tests are in requirements-dev.txt).
  grep -vE '^[[:space:]]*(-e|pytest)' "$SRC/incus/requirements.txt" > /tmp/incus-requirements.txt
  local want=("$SRC/api" "$SRC/cli" -r /tmp/ui-requirements.txt -r /tmp/incus-requirements.txt gunicorn)
  if [ -d "$WHEELS" ] && "$pip" install -q --no-index --find-links "$WHEELS" --upgrade pip \
     && "$pip" install -q --no-index --find-links "$WHEELS" "${want[@]}"; then
    echo "==> The venv: from the base image's wheel cache, without PyPI"
  else
    [ ! -d "$WHEELS" ] || echo "==> The base image's wheel cache lacks something (above): the rest from PyPI"
    "$pip" install -q "${cache[@]}" --upgrade pip
    "$pip" install -q "${cache[@]}" "${want[@]}"
  fi
  "$PREFIX/venv/bin/pip" uninstall -q -y pip
  find "$PREFIX/venv" -name __pycache__ -prune -exec rm -rf {} +
}

stage() {
  rm -rf "$STAGE"
  install -d "$STAGE$PREFIX/api" "$STAGE$PREFIX/ui" "$STAGE$PREFIX/incus-console" "$STAGE/usr/lib/systemd/system" "$STAGE/usr/bin" "$STAGE/usr/sbin" \
    "$STAGE/usr/share/openrds" "$STAGE/usr/share/doc/openrds" "$STAGE/usr/share/doc/openrds/incus-console"
  cp -a "$PREFIX/venv" "$STAGE$PREFIX/venv"
  cp -a "$SRC/ui/app" "$STAGE$PREFIX/ui/app"
  # The checkout's own permissions do not belong in a package (a Mac checkout can be
  # 0700): the service's user must be able to read the code.
  find "$STAGE$PREFIX/ui/app" -type d -exec chmod 0755 {} +
  find "$STAGE$PREFIX/ui/app" -type f -exec chmod 0644 {} +
  # Incus Console: world-readable, since the web console's About page reads app/version.py as openrds-ui.
  cp -a "$SRC/incus/app" "$STAGE$PREFIX/incus-console/app"
  find "$STAGE$PREFIX/incus-console/app" -type d -exec chmod 0755 {} +
  find "$STAGE$PREFIX/incus-console/app" -type f -exec chmod 0644 {} +
  install -m 0644 "$SRC/incus/wsgi.py" "$STAGE$PREFIX/incus-console/wsgi.py"
  install -m 0644 "$SRC/incus/LICENSE" "$SRC/incus/NOTICE.md" "$STAGE/usr/share/doc/openrds/incus-console/"
  install -m 0644 "$FILES/wsgi.py" "$STAGE$PREFIX/ui/wsgi.py"
  install -m 0644 "$FILES/api/wsgi.py" "$FILES/api/gunicorn.conf.py" "$STAGE$PREFIX/api/"
  install -m 0755 "$FILES/openrds" "$STAGE/usr/bin/openrds"
  install -m 0755 "$FILES/openrds-api" "$STAGE/usr/sbin/openrds-api"
  install -m 0755 "$FILES/openrds-setup" "$STAGE/usr/sbin/openrds-setup"
  install -m 0644 "$FILES/openrds-api.service" "$FILES/openrds-ui.service" "$FILES/openrds-incus.service" "$FILES/openrds-incus.socket" "$FILES/openrds-base-image.service" \
    "$FILES/openrds-base-image.timer" "$STAGE/usr/lib/systemd/system/"
  install -m 0644 "$FILES/nginx-site.conf" "$FILES/openrds.yaml" "$STAGE/usr/share/openrds/"
  install -m 0644 "$SRC/api/dev/linux/incus-preseed.yaml" "$STAGE/usr/share/openrds/incus-preseed.yaml"
  install -m 0644 "$SRC/ui/README.md" "$SRC/ui/LICENSE.md" "$STAGE/usr/share/doc/openrds/"
}

# Load everything the way the services will: as a user who owns none of it. Catches a
# missing dependency, missing package data or unreadable files at build time.
smoke() {
  local data
  data="$(mktemp -d)"
  chmod 0777 "$data"
  ( cd "$STAGE$PREFIX/ui" && OPENRDS_UI_DATA="$data" SECRET_KEY=smoke \
      "$STAGE$PREFIX/venv/bin/python" -c '
import os
os.setgroups([]); os.setgid(65534); os.setuid(65534)
import importlib.resources, gunicorn, openrds, openrds.api, openrds.command, openrds_cli.cli, psycopg, wsgi
assert importlib.resources.files("openrds.providers.incus").joinpath("agent.sh").read_text()
assert importlib.resources.files("openrds.migrations").joinpath("versions").is_dir()
print("the staged package loads: openrds", openrds.__version__, "and", wsgi.app.name, "as uid", os.getuid())' )
  # Incus Console imports too, as the same unprivileged user (it is its own "app", so a process of its own).
  ( cd "$STAGE$PREFIX/incus-console" && "$STAGE$PREFIX/venv/bin/python" -c '
import os
os.setgroups([]); os.setgid(65534); os.setuid(65534)
import app, app.version
print("Incus Console loads: version", app.version.__version__, "as uid", os.getuid())' )
  # openrds-api's gunicorn files: they compile, and the settings are what openrds-api.service needs (loading
  # its wsgi.py would start the server, which needs /etc/openrds).
  "$STAGE$PREFIX/venv/bin/python" - "$STAGE$PREFIX/api" <<'PY'
import sys
d = sys.argv[1]
compile(open(f"{d}/wsgi.py").read(), "wsgi.py", "exec")   # (not py_compile: no __pycache__ in the package)
conf = {}
exec(compile(open(f"{d}/gunicorn.conf.py").read(), "gunicorn.conf.py", "exec"), conf)
assert conf["bind"] == "127.0.0.1:8080" and conf["workers"] == 1 and callable(conf["worker_exit"]), conf
print("openrds-api's gunicorn settings: one process,", conf["threads"], "threads, on", conf["bind"])
PY
  rm -rf "$data"
}

control() {
  local arch="$1" python="$2" next="$3" size
  size="$(du -sk "$STAGE" | cut -f1)"
  install -d "$STAGE/DEBIAN"
  cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: openrds
Version: $VERSION
Architecture: $arch
Maintainer: OpenRDS <https://github.com/openrds-io>
Installed-Size: $size
Depends: python3 (>= $python), python3 (<< $next), postgresql, nginx, openssl, adduser, systemd, curl, gnupg, ca-certificates, iproute2
Section: admin
Priority: optional
Homepage: https://github.com/openrds-io
Description: Managed PostgreSQL databases on Incus, by your friends at OpenRDS
 OpenRDS runs managed databases in Incus system containers on ZFS, with an
 RDS-style API, a web console, Incus Console (at /incus/, for
 admins) and the openrds command line.
 .
 After installing, run openrds-setup: it installs Incus and ZFS, writes the
 configuration, puts the console behind nginx and creates the first admin.
CONTROL
  install -m 0755 "$FILES/postinst" "$FILES/prerm" "$FILES/postrm" "$STAGE/DEBIAN/"
}

main() {
  prepare
  local arch python next
  arch="$(dpkg --print-architecture)"
  python="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
  next="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1] + 1}")')"
  make_venv
  stage
  smoke
  control "$arch" "$python" "$next"
  dpkg-deb --root-owner-group --build "$STAGE" "/out/openrds_${VERSION}_${arch}~debian13.deb"
}

main "$@"
