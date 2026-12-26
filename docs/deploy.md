# Deployment

Compass is meant to run on a small server inside a private network (a VPN such as Tailscale, Headscale or
WireGuard). CI builds the images and pushes them to GHCR. The server only pulls the images, it never
builds them. To try Compass on your own machine first, the [Setup in the README](../README.md#setup) is
enough.

```
GitHub Actions --push--> ghcr.io/<owner>/compass-{api,web}
                                   |
                                   v  pull
client --VPN--> reverse proxy (TLS) --HTTP--> Compass Caddy (login) -> API / worker -> Postgres
                                                                   |
                                                                   v  nightly pg_dump
                                            /var/backups/compass  <--rsync over VPN--  PC (restic)
```

The examples below use `compass.example.com` for the dashboard and `mcp.example.com` for the MCP server.
Replace them with your own names.

Compass's own Caddy only listens on localhost: `127.0.0.1:8080` for the dashboard and `127.0.0.1:8081` for
MCP. TLS ends at a reverse proxy in front of it, which you already run or set up for this. That proxy must:

- forward `compass.example.com` to `127.0.0.1:8080` and `mcp.example.com` to `127.0.0.1:8081`, with the
  original `Host` header,
- set `X-Forwarded-For` to the real client address and overwrite whatever the client sent,
- only let VPN clients reach `compass.example.com` (see [Restricting the dashboard](#restricting-the-dashboard)).

## 1. One-time setup on the server

### Prerequisites

You need Docker Engine with the compose plugin, `git` and `make`. When idle, the stack uses a few hundred
MB of RAM.

### Repository and images

The server needs a clone of the repository and the images. Choose where they come from:

- **Published images:** the simplest way. Clone this repository and set
  `COMPASS_REGISTRY=ghcr.io/maximilianrau04` below. You need no GitHub account or registry login.
- **Your own fork:** if you change the code. Fork the repository, enable Actions in the fork and push to
  its `main`. CI then builds the images and pushes them to `ghcr.io/<owner>`, where `<owner>` is your
  GitHub user or organisation in lowercase.

Automatic updates (see [Updating](#updating)) deploy every commit on `main` of the repository you cloned.

```bash
sudo mkdir -p /opt/compass && sudo chown "$USER": /opt/compass
git clone https://github.com/MaximilianRau04/Compass.git /opt/compass    # or your fork
```

### Private fork only: deploy key and registry login

A public repository and public images need neither of these. For a private fork, clone it with a
read-only deploy key:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/compass_deploy -N "" -C "compass deploy key"
cat ~/.ssh/compass_deploy.pub
```

Add the public key under GitHub → Compass → Settings → Deploy keys and leave write access off. Then:

```bash
cat >> ~/.ssh/config <<'EOF'
Host github-compass
  HostName github.com
  User git
  IdentityFile ~/.ssh/compass_deploy
  IdentitiesOnly yes
EOF

sudo mkdir -p /opt/compass && sudo chown "$USER": /opt/compass
git clone github-compass:<owner>/Compass.git /opt/compass
```

For the registry, create a classic personal access token with **only** the `read:packages` scope:
<https://github.com/settings/tokens/new?scopes=read:packages&description=compass-server>

```bash
docker login ghcr.io -u <github-user>   # paste the token as the password
```

### DNS

Point `compass.example.com` at the server's VPN address. The name may resolve publicly, but on its own
that does not keep the dashboard private, see below.

If the name does not resolve at home, check whether the router has DNS rebinding protection. For example,
a FritzBox blocks public names that point to private IPs. In that case add the name as an exception.

### Configuration

```bash
cd /opt/compass
cp .env.example .env && chmod 600 .env
```

Set these values in `.env`. The IMAP entries can stay empty for now.

| Variable | Value |
|---|---|
| `POSTGRES_PASSWORD` | output of `openssl rand -base64 32 \| tr -d '/+='` |
| `COMPASS_BASIC_AUTH_USER` | your login name |
| `COMPASS_BASIC_AUTH_HASH` | output of `make password-hash` |
| `COMPASS_REGISTRY` | `ghcr.io/maximilianrau04` for the published images, or `ghcr.io/<owner>` in lowercase for your fork |
| `COMPASS_LANGUAGE` | `en` (default) or `de`: language of push notifications, the weekly review, mail summaries and the MCP prompts |
| `TIMEZONE` | your time zone, default `Europe/Berlin` |

Keep the defaults `COMPASS_HTTP_PORT=127.0.0.1:8080`, `COMPASS_SITE_ADDRESS=:80` and `COMPASS_TLS_MODE=off`.

If there is no proxy in front, Compass's Caddy can terminate TLS itself. Use the domain as
`COMPASS_SITE_ADDRESS` and publish ports 80 and 443 in your own compose override. Then:

- **Server reachable from the internet:** keep `COMPASS_TLS_MODE=off`. With a domain as site address,
  Caddy gets a Let's Encrypt certificate on its own through the HTTP challenge.
- **Server only reachable in the VPN:** Let's Encrypt cannot reach it, so the certificate has to come
  through a DNS challenge. The image has the module for netcup DNS built in: set `COMPASS_TLS_MODE=netcup`
  and fill in the `NETCUP_*` values. For another DNS provider, add its
  [caddy-dns](https://github.com/caddy-dns) module to the `xcaddy build` line in `frontend/Dockerfile` and
  a `(tls-<provider>)` snippet next to `(tls-netcup)` in `infra/caddy/Caddyfile`, then set
  `COMPASS_TLS_MODE=<provider>`.

### Restricting the dashboard

A VPN-only DNS record is not enough if the proxy also accepts connections on a public address: anyone who
connects there with `compass.example.com` as SNI reaches the dashboard, protected only by the basic auth
login. So the proxy has to check the client address for that hostname.

With Caddy as the proxy (2.7 or newer is needed for `trusted_proxies` and `client_ip`; some distributions
ship older versions, so use the [official repository](https://caddyserver.com/docs/install)):

```caddy
{
    servers {
        # Only needed if another proxy sits in front of this one and sets X-Forwarded-For.
        trusted_proxies static <front-proxy-ip>/32
    }
}

http:// {
    @compass host compass.example.com
    handle @compass {
        @outside_vpn not client_ip <vpn-range>
        respond @outside_vpn 403
        reverse_proxy 127.0.0.1:8080
    }

    @mcp host mcp.example.com
    handle @mcp {
        reverse_proxy 127.0.0.1:8081
    }

    handle {
        respond 403
    }
}
```

`<vpn-range>` is the address range of your VPN, for Tailscale and Headscale `100.64.0.0/10`. Two things to
check when the filter blocks VPN clients too:

- A Caddy that listens on IPv6 sees IPv4 peers as `::ffff:a.b.c.d`. Add that spelling to `trusted_proxies`.
- If a proxy in front runs in Docker, VPN clients may arrive with the Docker gateway address instead of
  their VPN address. Then that gateway address is what identifies VPN traffic.

To see what the proxy actually receives, add a temporary route and call it once over the VPN and once
over the public address. Remove it afterwards.

```caddy
    handle /__debug {
        respond "client_ip={client_ip} remote={remote_host} xff={header.X-Forwarded-For}"
    }
```

### Start

```bash
make deploy
curl -s http://127.0.0.1:8080/api/health    # on the server, straight to Compass's Caddy
```

Check from a VPN client:

```bash
curl https://compass.example.com/api/health    # {"status":"ok","database":"ok"}
# through the public address instead of the VPN, must be 403, also with a forged header:
curl -s -o /dev/null -w '%{http_code}\n' --resolve compass.example.com:443:<public-ip> \
  -H 'X-Forwarded-For: <vpn-client-ip>' https://compass.example.com/api/health
```

Then open <https://compass.example.com> in the browser and log in.

## 2. Backups on the server

```bash
sudo mkdir -p /var/backups/compass && sudo chown "$USER": /var/backups/compass
sudo cp infra/backup/systemd/compass-backup.{service,timer} /etc/systemd/system/
sudo sed -i "s/^User=compass/User=$USER/" /etc/systemd/system/compass-backup.service
sudo systemctl daemon-reload
sudo systemctl enable --now compass-backup.timer

sudo systemctl start compass-backup.service   # run once now
ls -l /var/backups/compass
```

Your user must be in the `docker` group, because the service runs as that user.

## 3. Backup pull on the PC

The PC needs key-based SSH to the server without a password prompt, and `restic`. The server's sshd must
allow `PubkeyAuthentication yes`.

```bash
sudo apt install restic

printf '\nHost compass-server\n  HostName <server-vpn-address>\n  User <user>\n' >> ~/.ssh/config
ssh-copy-id compass-server
ssh -o BatchMode=yes compass-server 'echo ok'    # must print ok without asking for a password

mkdir -p ~/.config/compass ~/.local/bin ~/.config/systemd/user
openssl rand -base64 32 > ~/.config/compass/restic-password && chmod 600 ~/.config/compass/restic-password
cat > ~/.config/compass/backup.env <<'EOF'
COMPASS_SERVER=compass-server
EOF
```

To keep the backups somewhere else, e.g. on an external drive, add these lines to `backup.env`. Quote
paths that contain spaces:

```bash
COMPASS_LOCAL_BACKUP_DIR="/media/<user>/<drive>/Backups/compass/dumps"
RESTIC_REPOSITORY="/media/<user>/<drive>/Backups/compass/restic"
```

The examples below use the default `~/Backups/compass/restic`; replace it with your path.

**Store the restic password in your password manager too.** Without it, the backups cannot be read.

```bash
cd <path-to-your-clone>
install -m 755 infra/backup/pull-backup.sh ~/.local/bin/compass-pull-backup
cp infra/backup/systemd/compass-pull-backup.{service,timer} ~/.config/systemd/user/

RESTIC_REPOSITORY=~/Backups/compass/restic RESTIC_PASSWORD_FILE=~/.config/compass/restic-password restic init

systemctl --user daemon-reload
systemctl --user enable --now compass-pull-backup.timer
systemctl --user start compass-pull-backup.service    # run once now
journalctl --user -u compass-pull-backup.service -n 20
```

The timer runs at 09:00, 15:00 and 21:00. If the PC was off, it catches up on the next start.

## 4. Restore test

Do this once after setting up, and again after larger schema changes. Run it on the server:

```bash
cd /opt/compass
infra/backup/restore-test.sh "$(ls -t /var/backups/compass/compass_*.dump | head -1)"
```

The script restores the dump into a temporary database, checks the migration version and drops the
database again.

To restore from the PC after losing the server:

```bash
export RESTIC_REPOSITORY=~/Backups/compass/restic RESTIC_PASSWORD_FILE=~/.config/compass/restic-password
restic snapshots
restic restore latest --target /tmp/compass-restore
# copy a dump to the new server, then:
docker compose --env-file .env -f infra/docker-compose.yml -f infra/docker-compose.prod.yml exec -T db \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < compass_<stamp>.dump
```

## 5. MCP server for AI assistants

The MCP server runs as its own container (`mcp`) behind its own hostname. It is the only part of Compass
that has to be reachable from the internet: hosted assistants call it from their own servers, also when
you use their phone app. Claude, for example, rejects MCP hosts that resolve to private addresses, so this
hostname needs a public address (unlike the dashboard).

Everything else stays behind the VPN. The proxy forwards the MCP hostname only to `127.0.0.1:8081`, where
Compass's Caddy passes it to the `mcp` container. That container serves `/mcp`, the OAuth endpoints and
the login page, nothing from the dashboard.

Authentication is OAuth with the built-in authorization server: the assistant registers itself, opens the
Compass login page in your browser, and you sign in with the same user and password as the
dashboard (`COMPASS_BASIC_AUTH_USER` / `COMPASS_BASIC_AUTH_HASH`). Failed logins are throttled per client
IP, which only works if the proxy passes the real client address in `X-Forwarded-For`.

`.env` on the server:

| Variable | Value |
|---|---|
| `MCP_PUBLIC_URL` | `https://mcp.example.com` |
| `COMPASS_MCP_SITE_ADDRESS` | keep `:8081`. A hostname here would make Caddy try to get its own certificate. |
| `COMPASS_MCP_ALLOWED_IPS` | optional, e.g. `160.79.104.0/21` (Anthropic's outbound range), plus the address of a client of your own |

Then run `make deploy` and check from outside the VPN:

```bash
curl https://mcp.example.com/health                                    # {"status":"ok"}
curl https://mcp.example.com/.well-known/oauth-authorization-server    # JSON with issuer https://mcp.example.com
```

### Connect an assistant

The steps below are for Claude. Any other client with remote MCP, OAuth and dynamic client registration
needs the same URL; for a local model see [below](#chat-with-a-local-model-or-an-api-key).

claude.ai → Settings → Connectors → Add custom connector → URL `https://mcp.example.com/mcp`.
Leave the advanced OAuth fields empty. After the login the connector is also available in the
Claude apps on your phone.

To test locally before deploying, run `make up` and add the server to Claude Code:

```bash
claude mcp add --transport http compass-local http://localhost:8081/mcp
```

Then run `/mcp` in Claude Code and choose "Authenticate"; the login page opens in the browser.

### Chat with a local model or an API key

Any MCP client with Streamable HTTP and OAuth can put a model of your choice in front of the Compass tools.
[Open WebUI](https://docs.openwebui.com/features/tools/mcp) is one: it talks to Ollama and, with an API key,
to OpenRouter and other OpenAI compatible APIs. The sign-in it uses and the tool calls were tested with
`qwen3:8b` on Ollama and a small test client; Open WebUI itself has not been tried yet.

1. Set a fixed `WEBUI_SECRET_KEY` for Open WebUI, otherwise the sign-in is lost with every restart. Open it
   over https or on `localhost`; the Compass login page does not send you back to any other address.
2. Settings → Integrations → Tools → **+** → **MCP**. URL `https://mcp.example.com/mcp`, exactly the
   `MCP_PUBLIC_URL` plus `/mcp`, Auth **OAuth 2.1**, Connection ID `compass`. Then **Register Client** and **Save**.
3. Under Advanced, fill in the **Function Name Filter List** (see below).
4. In a chat, switch the server on under **+ → Tools** and sign in with your Compass login.

`MCP_PUBLIC_URL` has to be reachable from Open WebUI's server and from your browser. With
`COMPASS_MCP_ALLOWED_IPS` set, add the address Open WebUI connects from. If both run on one machine, Open
WebUI in Docker needs `--network host` to reach `http://localhost:8081/mcp`.

**Offer only a few tools.** The definitions of all 52 tools and the instructions take about 6,900 tokens, ten
tools about 2,100. Ollama cuts off what does not fit into its context, so set the context length (`num_ctx`)
to at least 16384. Start with tools that only read:

```
get_today, get_deadlines, list_tasks, list_areas, get_calendar, search, get_note
```

If that works well, add `add_task, add_task_note, update_task, complete_task`. In the test, `qwen3:8b` created
tasks correctly, but made up a task id when asked to complete one without looking it up first. Let a small
model list the tasks before it changes one, and check the result; every write is in the `audit_log`.
Leave out `list_important_mails` and `get_news_digest` while tools that write are on: mails and news are
written by strangers, and small models follow instructions in them more easily.

The read-only mail MCP (`app/mail/mcp_readonly.py`, for the prompt `sort_mails`) speaks stdio only. Open WebUI
needs a proxy such as [mcpo](https://github.com/open-webui/mcpo) for it, added as an OpenAPI connection:

```bash
cd backend && uvx mcpo --port 8002 --api-key <key> -- uv run python -m app.mail.mcp_readonly
```

### Revoke access

Every write through MCP is recorded in the `audit_log` table. To log out all clients at once:

```bash
docker compose --env-file .env -f infra/docker-compose.yml -f infra/docker-compose.prod.yml exec mcp \
  python -m app.cli revoke-mcp-tokens
```

## 6. Calendars and deadlines

The easiest way is the app: under Settings, add a calendar with its subscription URL, an area and,
if needed, a deadline pattern. Compass fetches it right away, so a wrong link shows up at once, and then
syncs every `CALENDAR_SYNC_MINUTES`. A calendar called `ilias` gets the ILIAS deadlines without a pattern.
News feeds work the same way.

Alternatively, add them to `.env` on the server and run `make deploy`. Feeds from `.env` are listed under
Settings too. They can only be hidden there, not edited:

| Variable | Value |
|---|---|
| `CALENDAR_ICS_FEEDS` | calendars as `name=url` pairs separated by spaces, e.g. a Google Calendar "secret address in iCal format" |
| `CALENDAR_DEADLINES` | feeds whose matching entries become tasks, as `feed=regex` separated by semicolons |
| `CALENDAR_FEED_AREAS` | area per feed as `feed=area` pairs: colour and filter for its events, and the area of its deadline tasks |
| `ILIAS_ICS_URL` | the subscription link of your ILIAS calendar (calendar → subscribe / export). Its deadlines need no pattern |

A pattern is a regular expression on the entry's title, and the matching part is cut from the task's
title. How a platform marks deadlines depends on the platform and its language, so look at the titles in
your feed first. A Moodle calendar in English might need this:

```bash
CALENDAR_ICS_FEEDS="moodle=https://moodle.example/calendar/export.php?token=..."
CALENDAR_DEADLINES="moodle= is due$"
CALENDAR_FEED_AREAS="moodle=study"
```

These URLs carry a secret token: anyone with the link can read the calendar. They live in `.env` or, if
added in the app, in the database and therefore in its backups. The API only ever returns their host, and
sync errors are logged without them. Removing a calendar in the app deletes its events; deadline tasks
stay.

Check the first sync in the Tasks tab (calendar view, "fetch now") or on the server with
`curl -u <user> -X POST http://127.0.0.1:8080/api/calendar/sync` (straight to Compass's Caddy, which
asks for the login). Run it twice: the second run must report `"created": 0` for the deadlines, otherwise the feed's UIDs are not
stable.

## 7. Health data from the phone

Sleep and health data arrive from the phone: from the Android app in `android/` (Health Connect), or
on the iPhone from the app in `ios/` or from Health Auto Export (Apple Health). Build and setup are in
their READMEs. The apps post to `/api/ingest/health`, Health Auto Export to
`/api/ingest/health-auto-export`, on the dashboard address. `/api/ingest/*` is exempt from the basic
auth in Caddy and needs a bearer token instead:

| Variable | Value |
|---|---|
| `HEALTH_TOKEN` | output of `openssl rand -hex 32`; empty disables the endpoints (503). The old name `HEALTHCONNECT_TOKEN` still works |
| `HEALTHCONNECT_GYMDAY_APPS` | package of Gym Day (default `com.anthonyng.workoutapp`), for the session durations |

After `make deploy`, check the token from your computer:
`curl -H "Authorization: Bearer <token>" https://<dashboard host>/api/ingest/health`
must answer `{"ok": true, ...}`. Enter the same address and token in the app. The phone reaches the
server over the VPN like the dashboard, nothing new becomes public. Android app versions before
0.2.4 post to `/api/ingest/healthconnect`, which keeps working.

A sync only derives the days it changes. When a release derives something new from the records
(for example meals, or Gym Day sessions without an export), recompute it once for the records that
are already stored:

```bash
docker compose --env-file .env -f infra/docker-compose.yml -f infra/docker-compose.prod.yml \
  exec api python -m app.cli rebuild-health
```

It prints the number of days and Gym Day sessions and can be run again at any time.

## 8. Mails

The worker reads the configured mailboxes every `MAIL_SYNC_MINUTES` over IMAP, read-only (`EXAMINE`,
`BODY.PEEK`): nothing is marked as read, moved or deleted. Only sender, subject, time and the triage
(priority, summary, suggested task) are stored, never the text.

**Server `.env`:**

| Variable | Value |
|---|---|
| `MAIL_ACCOUNTS` | names of your accounts, separated by spaces, e.g. `gmail work`. Without it, no mail is read |
| `<NAME>_IMAP_HOST`, `_PORT`, `_USER`, `_PASSWORD` | the login per account, e.g. `WORK_IMAP_HOST`; an account is active when host and user are set. Gmail needs an app password (Google account → Security → App passwords, requires 2FA) |
| `MAIL_TRIAGE_<NAME>` | who summarises its mails: `claude`, `local` or `rules` (the default, headers only) |
| `MAIL_ACCOUNT_AREAS` | area of tasks made from a mail, as `account=area` pairs |
| `ANTHROPIC_API_KEY` | for `claude`, model `MAIL_CLAUDE_MODEL` (default `claude-haiku-4-5`). Without a key these accounts get rule priorities only |
| `MAIL_TRIAGE_TOKEN` | for `local`: output of `openssl rand -hex 32`, the same value goes into the `.env` of the machine with Ollama |
| `MAIL_AUTH_<NAME>` | `password` (the default) or `microsoft` for Microsoft 365 and Outlook.com, see below |

After `make deploy`, "Fetch now" in the Mail tab runs the first sync (the last `MAIL_LOOKBACK_DAYS` days).
Accounts with `claude` are summarised right away, up to 40 mails per run; `local` accounts show "waiting
for the local model" until the local triage ran.

**Microsoft 365 and Outlook.com** reject IMAP with a password. These accounts sign in with Microsoft
instead (OAuth), and Compass keeps the tokens, encrypted, in its database. You need an app
registration of your own once; Compass uses no shared client.

1. In the [Microsoft Entra admin center](https://entra.microsoft.com), App registrations, New
   registration: any name, supported account types "Accounts in any organizational directory and
   personal Microsoft accounts" (or only your organisation), no redirect URI. Registering needs an
   Entra directory; with only a personal Microsoft account, create one first (a free Azure account
   comes with one).
2. Authentication, Advanced settings: "Allow public client flows" on. Compass signs in with a code
   (device sign-in), so it needs no redirect URL and works when the server is only in your VPN.
3. API permissions, Add a permission, APIs my organization uses, "Office 365 Exchange Online",
   Delegated: `IMAP.AccessAsUser.All`. `offline_access`, `openid` and `profile` are requested
   during the sign-in and need no entry.
4. Copy the Application (client) ID. In `.env`:

   ```bash
   MICROSOFT_CLIENT_ID=<application id>
   MICROSOFT_TENANT=common        # or your tenant id, if the app only accepts your organisation
   COMPASS_SECRET_KEY=<openssl rand -hex 32>
   MAIL_ACCOUNTS=outlook
   MAIL_AUTH_OUTLOOK=microsoft
   OUTLOOK_IMAP_USER=you@outlook.com   # the mail address; host and password stay unset
   ```

5. After `make deploy`, the Mail tab shows the account with "Sign in with Microsoft". It gives a code
   to enter at microsoft.com/devicelogin; sign in there with the account of the mailbox. The first
   sync starts right after.

What to know:

- The permission is IMAP for the whole mailbox; that Compass only reads is ensured by its code
  (`EXAMINE`, `BODY.PEEK`) and tested, not by the token.
- Keep `COMPASS_SECRET_KEY`: without it, or with another value, the stored sign-ins cannot be read and
  each account has to sign in again. A database backup contains the tokens only in encrypted form.
- Work and university accounts: the organisation can require an administrator to approve the app
  first ("Need admin approval"), turn IMAP off for mailboxes, or block it with conditional access.
  Compass cannot get around that; the Mail tab shows Microsoft's reason. Some organisations also make
  you sign in again every few days or weeks.
- A sign-in that expired or was revoked (password change, access removed at account.microsoft.com)
  shows up in the Mail tab with "Sign in again". "sign out" there makes Compass forget the tokens.
- `MAIL_TRIAGE_<NAME>=local` and the read-only mail MCP do not work for these accounts yet: they run on
  another machine without access to the sign-in. Use `claude` or `rules`.

**Local triage on a machine with Ollama** (the mail text stays on that machine, e.g. your laptop):

The server cannot reach that machine, so the machine asks: it fetches the list of pending mails from
`/api/ingest/mail/pending`, reads their text from the mailbox itself, lets Ollama triage them and sends
only the result back.

```bash
sudo systemctl enable --now ollama          # Ollama service, listens on localhost only
ollama pull qwen2.5:7b                      # about 4.7 GB; any model with JSON output works (OLLAMA_MODEL)
```

In that machine's `.env` (the one in the repo checkout): `MAIL_ACCOUNTS` and the IMAP login of the
account, `COMPASS_URL=https://<dashboard host>`, `MAIL_TRIAGE_TOKEN` (same as on the server), optionally
`OLLAMA_MODEL`. For LM Studio or llama.cpp instead of Ollama, set `OLLAMA_URL` to their address with `/v1`
at the end. Test once by hand, then install the timer (every 15 minutes while the machine is on,
catches up after sleep):

```bash
cd backend && uv run python -m app.mail.local_triage     # prints e.g. {"pending": 3, "applied": 3, "failed": 0}
mkdir -p ~/.config/systemd/user
sed "s|@REPO@|$(git rev-parse --show-toplevel)|" infra/laptop/compass-mail-triage.service \
  > ~/.config/systemd/user/compass-mail-triage.service
cp infra/laptop/compass-mail-triage.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now compass-mail-triage.timer
journalctl --user -u compass-mail-triage -n 20            # last runs
```

The model reads untrusted text. A mail that tries to give instructions to an AI is detected with a pattern
check (independent of what the model says), marked with a warning and never ranked below "normal".

## Sharing a workout export from the phone

The installed PWA is a share target for CSV files. After an update that changed the share target,
Android may need a day to refresh the installed app. If Compass does not show up when sharing the export,
remove the app from the home screen and install it again from the browser.

## Updating

### Automatically

A timer on the server checks `main` every two minutes. Once CI has pushed the images for the newest
commit, it pulls the commit, writes a database dump, and restarts the changed containers. If CI fails, no
images appear and the server stays on the old version. A deploy that fails is tried again every two
minutes, with one dump per commit, and shows up as `ops:deploy` among the sources that fail to sync.
One-time setup:

```bash
cd /opt/compass
sudo cp infra/deploy/systemd/compass-deploy.{service,timer} /etc/systemd/system/
sudo sed -i "s/^User=compass/User=$USER/" /etc/systemd/system/compass-deploy.service
sudo systemctl daemon-reload
sudo systemctl enable --now compass-deploy.timer
```

Follow it with `journalctl -u compass-deploy -f`. The deployed commit is in `/opt/compass/.deployed`.
Open dashboards pick up a new version by themselves: the service worker installs it and the page reloads
once. The installed PWA also checks every hour and whenever it comes back to the foreground.
To pause automatic updates, run `sudo systemctl stop compass-deploy.timer`.

To roll back, stop the timer and start the images of an older commit (CI tags every image with its
commit). Then push a revert to `main` and start the timer again:

```bash
sudo systemctl stop compass-deploy.timer
COMPASS_VERSION=<sha> docker compose --env-file .env -f infra/docker-compose.yml -f infra/docker-compose.prod.yml up -d
```

A rollback does not undo database migrations; the dump written before each update has the old state.

### By hand

Push to `main` and wait for CI to finish. Then run on the server:

```bash
cd /opt/compass && make deploy
```
