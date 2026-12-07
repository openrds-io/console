# OpenRDS Console

The web console for [OpenRDS](https://github.com/openrds-io): managed databases on your own servers. It's the
point-and-click side of OpenRDS, in your browser, with no cloud account needed.

## What you can do with it

- **Databases.** Create PostgreSQL, MariaDB, Oracle and SQL Server databases in a few clicks. Start, stop and reboot them,
  change their size, take snapshots and restore them, add read replicas, and watch their metrics. Run SQL right in
  the browser.
- **Backups.** Back up a database now, or every day, into Object Storage.
- **Object Storage.** S3-compatible buckets, with a file browser for uploading and downloading.
- **Compute.** Linux machines you SSH into, or open a terminal on from the browser.
- **Activity.** Every change, who made it and when.
- **Users.** Administrators add people by email. They sign in with their Google account, or with a password and a
  second step (an authenticator app or a text message). Anyone signed in can make personal tokens for the
  `openrds` command line.

The console is in English, and in 15 more languages: Czech, German, Spanish, French, Indonesian, Italian, Japanese,
Korean, Polish, Brazilian Portuguese, Russian, Swedish, Swahili, and Simplified and Traditional Chinese. The
translations are machine-drafted and still need a review by native speakers; corrections are welcome. The console
opens in your browser's language, and the 🌐 menu in the header switches it at any time.

## How it fits together

The console is only the screens. The work (making databases, storing backups, keeping track of users) is done by
the OpenRDS server, `openrds-api`, which the console talks to. The console keeps nothing of its own, so it can be
restarted or run several times side by side.

OpenRDS installs as one Debian 13 package that holds the server, the console and the `openrds` command.

Settings, sign-in setup, running behind NGINX, translations and a development setup are in
[docs/running-the-console.md](docs/running-the-console.md).

## License

[Business Source License 1.1](LICENSE.md): you may use OpenRDS in production, but not to offer it to others as a
hosted service. Each version becomes AGPL-3.0 four years after its release, and all of them by December 31, 2029.
