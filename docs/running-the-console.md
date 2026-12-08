# Running the console

The technical side of the console: its settings, signing in, running it behind NGINX, and translations. The
[README](../README.md) says what the console is.

The console is a Flask app (server-rendered Jinja2 and htmx). It has **no database of its own**: users, activity
and everything else are openrds-api's, through its REST API, and who is signed in lives in Flask's signed session
cookie. The Debian package runs it with gunicorn on `127.0.0.1:5003`, behind NGINX, and `openrds-setup` writes its
settings to `/etc/openrds/ui.env`.

## Development

The console builds on the `api` and `cli` repositories, checked out beside this one; they aren't public yet. With
them in place and `openrds-api` running on `http://127.0.0.1:8080`:

    python3.13 -m venv .venv && source .venv/bin/activate
    pip install -r requirements-dev.txt
    flask run --debug --port 5001
    pytest

## Settings

From the environment, or `instance/config.py`:

| Setting | Default | What it does |
|---|---|---|
| `OPENRDS_ENDPOINT` | `http://127.0.0.1:8080` | where openrds-api is |
| `OPENRDS_TOKEN` | (none) | the console's API token; the API answers nothing without one |
| `OPENRDS_TIMEOUT` | `8` | seconds each API call may take |
| `OPENRDS_DOCS_URL` | the endpoint plus `/docs/` | the API docs link |
| `REQUIRE_LOGINS` | `true` | `false` opens every page without signing in |
| `SECRET_KEY` | `instance/secret_key`, made on first start | signs the session cookie |
| `BEHIND_PROXY` | `false` | trust one proxy's `X-Forwarded-*` headers (see below) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | (none) | Continue with Google (see below) |
| `FEATURE_FLAGS` | (none: all off but `email-logins`) | parts of the console to show: `secrets`, `scheduled-backups`, `larger-instances`, `private-databases`, `two-factor`, `personal-tokens`, `email-logins`. `secrets=on,two-factor=on`, or `all=on`. Off: no card, no links, and its pages are not found. openrds-api and the CLI keep every feature |
| `SITE_URL` | (none) | the website's address; sign-in pages link to it and its Terms and Privacy pages, and `/` sends signed-out visitors there (to sign-in without one) |
| `LANGUAGE` | `en` | the console's default language, for visitors whose browser asks for none of ours (`instance/config.py`; the installer writes it) |
| `ACCENT`, `PRODUCT_NAME` | `#1F5BD8`, `OpenRDS` | look and name |

If the API doesn't answer, pages say so (Tools → Control Plane Status shows which location is down). htmx, xterm
(the browser terminal) and the Inter and JetBrains Mono fonts are served from `app/static/vendor/`, each with its
license; no CDN sees users' addresses.

**Teams.** The console needs openrds-api with teams. A user in more than one team picks one in the header, or "All my
teams": lists then show a Team column and create forms ask which team. With one team picked, lists show only its and
creates go in it. Administrators make shared teams and put people in them under Tools → Teams; My account lists your
teams. openrds-api decides who sees what (its README, "Teams").

**The console's token.** openrds-api records every change in its activity under the token's name. Give the
console's token `trusted_actor: true` in openrds-api's config (`api.tokens`) so changes are recorded under the
signed-in user instead, and so the console may check sign-ins (`/v1/auth/check`).

## Signing in

With `REQUIRE_LOGINS` on, only the home page and the services' (empty) lists are open until someone signs in. Users
are openrds-api's: add the first administrator with its CLI, then more on Tools → Users (administrators only),
along with Tools → Login history.

    openrds add-user NAME --admin

A user an administrator added by email creates their password on the sign-in page, confirmed by an emailed link;
Forgot password emails a reset link. After the password comes a second step, set up at the first sign-in: an
authenticator app, a text message, or a recovery code. "Trust this browser" skips it on that browser.

**Continue with Google.** Users whose email (Gmail or Google Workspace) an administrator added can sign in with
Google instead. With openrds-api's `auth.self_sign_up` on, a Google account nobody has gets "Choose your username"
and then an account of its own (openrds-api's README). To set it up:

1. In Google Cloud's console, APIs & Services → Credentials → Create credentials → OAuth client ID, type "Web
   application". Add the redirect URI `https://<console address>/login/google/callback`. Google accepts plain
   `http` only for local addresses, such as `http://127.0.0.1:5001/login/google/callback` on a dev host. If the
   consent screen asks, the scopes are `openid` and `email`.
2. Give the console `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. The sign-in page then shows **Continue with
   Google**.
3. Give openrds-api the same client ID, `auth: google_client_id: ...` in its config. It checks each ID token
   itself: Google's signature, issuer, the client ID, expiry and a verified email.

**Personal tokens.** Anyone signed in makes their own on My account, for the `openrds` CLI and scripts
(`OPENRDS_TOKEN`; `openrds whoami` says whose it is). One expires after 30, 90 or 365 days, is shown once, and
acts as its user until then or until it's revoked. `openrds login` asks the signed-in user to approve it on
`/cli/approve` instead.

## Several console processes

Nothing is stored in the console, so processes can run side by side behind a load balancer. Give them all the same
`SECRET_KEY` (so a sign-in made on one works on the others), `OPENRDS_ENDPOINT` and `OPENRDS_TOKEN`. Without a
`SECRET_KEY` each process uses its own `instance/secret_key`, and the console logs a warning.

The load balancer must pass websockets through (the browser terminals and SQL consoles); each one stays on the
process that accepted it, so no other stickiness is needed. Object uploads and downloads stream through the console
and openrds-api, so neither holds a whole file in memory.

## Behind NGINX (HTTPS)

Set `BEHIND_PROXY = True` when the console runs behind NGINX (or another proxy) that serves HTTPS. The console then
trusts one proxy's `X-Forwarded-For`, `-Proto` and `-Host` headers, so it knows the page was served over HTTPS and
to whom, builds the Google redirect URI with the public address, and sends its session cookie over HTTPS only.
Leave it off when nothing is in front: anyone could send those headers. Certificates and security headers (HSTS)
are NGINX's job.

    map $http_upgrade $connection_upgrade { default upgrade; '' close; }

    server {
        listen 443 ssl;
        server_name console.example.com;
        ssl_certificate     /etc/ssl/console.pem;
        ssl_certificate_key /etc/ssl/console.key;
        client_max_body_size 101m;                  # object uploads go up to 100 MB
        location / {
            proxy_pass http://127.0.0.1:5003;
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header X-Forwarded-Host $host;
            proxy_http_version 1.1;                 # websockets: the browser terminals
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection $connection_upgrade;
            proxy_read_timeout 1h;                  # a terminal can sit idle
            proxy_request_buffering off;            # stream uploads instead of holding them
            proxy_buffering off;                    # ... and downloads
        }
    }

The Debian package installs its own site (`packaging/files/nginx-site.conf`). With several console processes, list
them in an `upstream` block and `proxy_pass` to it.

## Translations

Each visitor picks their language from the 🌐 Language menu in the page header (the sign-in pages have it too).
The console uses, in order: the `lang` cookie the menu sets (a year, per browser), then the browser's own languages
(`Accept-Language`), then `LANGUAGE`, the installer's default. `en` is the English in the code and needs no
translation file. A `LANGUAGE` without a translation shows English, and the console logs a warning.

Translations are gettext files in `app/translations/<lang>/LC_MESSAGES/`: `messages.po` (the text) and
`messages.mo` (compiled from it; commit both, so production needs no Babel). `babel.cfg` lists the commands:

    PYTHONPATH=. pybabel extract -F babel.cfg -k N_ -o app/translations/messages.pot --no-location --omit-header .
    pybabel init    -i app/translations/messages.pot -d app/translations -l fr   # a new language, once
    pybabel update  -i app/translations/messages.pot -d app/translations         # after the text changes
    pybabel compile -d app/translations

New text is English-only until the next catch-up. `tools/po_fill.py` does the catch-up after `update`: `check`
lists what each language still needs (missing, empty, fuzzy), `dump <lang>` writes those entries as JSON for
translating, and `apply <lang> <file>` writes the translations back; then compile.

In templates, text is `{{ _("...") }}`, and a sentence with values or a link is one `{% trans %}` block
(`{% trans name=i.name %}Stop {{ name }}?{% endtrans %}`, plurals with `{% pluralize %}`). In Python it's
`from .i18n import _`; a table built when a module loads marks its text with `N_()` and translates it with `_()`
where it's shown. Words the scripts show come from `i18n.js_text()`. Product names, units and commands stay as they
are.

openrds-api's errors and Activity entries are translated by their code (`RDS-2002`): the extract command also takes
every message in openrds-api's `openrds/messages.py`, with its code as a comment (keep the `{name}` values in a
translation). A message the console doesn't know shows openrds-api's English. `tests/test_i18n.py` renders every
page in a pseudo-language and fails on any word that didn't go through gettext, and checks that `messages.pot` and
each `.mo` are up to date.

## Layout

- `rds.py`: the link to openrds-api, through openrds-cli's Python client (server side only)
- `routes.py`: shared filters and globals; pages are one module per area: `home.py`, `databases.py` (list, create
  wizard, an instance's page and changes, replicas, metrics, SQL console), `snapshots.py`, `parameter_groups.py`,
  `activity.py`, `control_plane.py`
- `containers.py`: Compute (`/containers`): list, create, a page per machine, snapshots, and the browser terminal
- `consoles.py`: the browser terminals' websocket relay to openrds-api, so the API token stays on the server
- `apiforms.py`: create forms from the API's catalog; `catalog.py`: the home page's service cards; `charts.py`:
  the Metrics card's SVG charts
- `backups.py`: backups into Object Storage; `sshkeys.py`: SSH keys
- `storage.py`: Object Storage buckets
- `auth.py`, `users.py`, `qr.py`: sign-in, Tools → Users, the authenticator QR code
- `i18n.py`: translations; `clock.py`: time source for tests

## Behavior notes

- The master user defaults to `postgres`; the master password is optional (typed ones are used and never shown,
  empty ones are generated and shown once).
- Pages poll only while something is changing, every 5 s; the Metrics card every 5 s while it's open.
- Prices in the create wizard are sample prices: openrds-api has none yet.
