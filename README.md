# local-ai-email-digest

A private, read-only Gmail morning digest that runs 100% on your own mini PC with a local LLM — no cloud AI, no inbox data leaves the box.

## What it does

Every morning at 07:00, a small job on your home server / mini PC:

- reads new Gmail messages **read-only** over IMAP,
- pre-sorts known senders with local rules (banks, shipping, subscriptions, security alerts),
- sends everything else to a **local** [Ollama](https://ollama.com) model (`qwen3:8b`) that returns a strict JSON category + suggested action,
- redacts names and addresses you list in `redact.yml`,
- writes a Markdown + HTML digest served by nginx **only on your Tailscale network**,
- sends a **counts-only** push ("digest ready, 12 new, 2 need a reply") through a **self-hosted** ntfy server.

Suggested actions (reply, pay, unsubscribe, archive) are reminders on the page. Nothing is ever done to your mail.

## Why (privacy)

- **No cloud AI.** Classification happens on your own hardware with Ollama.
- **No third-party notification service.** Pushes go to your own ntfy container, and the code refuses to start if `NTFY_URL` points at ntfy.sh.
- **Minimal data stored.** Logs keep UID, date, category, action, and a redacted subject. No bodies.
- **Read-only by design.** The tool cannot change your inbox even if something goes wrong.

## How it works

```mermaid
flowchart LR
    T["systemd timer<br/>07:00 daily"] --> S["sorter container<br/>(one-shot)"]
    G["Gmail IMAP<br/>EXAMINE + BODY.PEEK (read-only)"] --> S
    S --> R{"rules pre-sort<br/>rules.yml + List-Unsubscribe"}
    R -- known sender --> X["redaction<br/>redact.yml"]
    R -- unknown sender --> O["local Ollama<br/>qwen3:8b, JSON classify"]
    O --> X
    X --> D["HTML + Markdown digest"]
    X --> N["self-hosted ntfy<br/>counts-only push"]
    D --> W["nginx :8780<br/>Tailscale-only"]
    N --> P["phone (ntfy app)<br/>Tailscale-only :8781"]
```

## Security design

- **EXAMINE + BODY.PEEK only.** The mailbox is opened read-only and messages are fetched without setting the `\Seen` flag. A guard in `ReadOnlyIMAP` blocks `SELECT`, `STORE`, `APPEND`, `COPY`, `EXPUNGE`, and plain `BODY[...]` fetches.
- **Never marks, labels, moves, copies, deletes, or sends** mail.
- **PII redaction.** Every name, address, phone, or phrase in `redact.yml` is replaced with `[REDACTED]` before text goes to the model, the logs, or the digest.
- **Untrusted input.** Email content is treated as data; the model is told to ignore instructions inside emails, and its reply must pass a strict JSON schema check or the message is marked "needs review". Model output is never executed.
- **Hardened containers.** `read_only: true`, `cap_drop: ALL`, `no-new-privileges:true`, and non-root users for the sorter, nginx, and ntfy.
- **Tailscale-only binds.** Ports are published on `BIND_IP`, your Tailscale IP, never `0.0.0.0`.
- **Refuses ntfy.sh.** Both at startup and at send time.
- **Secrets stay local.** `.env`, `redact.yml`, and `rules.yml` are git-ignored.

## Requirements

- A Linux home server or mini PC (developed on Ubuntu Server) with Docker Engine and the Compose plugin
- [Ollama](https://ollama.com) on the same host with `ollama pull qwen3:8b` (CPU-only works; allow time for a batch)
- [Tailscale](https://tailscale.com) on the server and on the devices that will read the digest
- A Gmail account with 2-Step Verification and an **App password**, with IMAP enabled
- Optional: the ntfy app on your phone

## Quick start

```bash
# 1. Get the code and enter it
git clone https://github.com/mikeguadalupe/local-ai-email-digest.git
cd local-ai-email-digest

# 2. Create your local config from the examples
cp .env.example .env
cp rules.example.yml rules.yml
cp redact.example.yml redact.yml
mkdir -p data/days digest ntfy-cache

# 3. Fill in .env (IMAP_USER, IMAP_PASSWORD = Gmail app password, BIND_IP, OLLAMA_URL)
nano .env
nano redact.yml     # names/addresses to hide
nano rules.yml      # your known senders

# 4. Lock down the secret files
chmod 600 .env redact.yml

# 5. Build the sorter image and start the digest page + ntfy
docker compose build sorter
docker compose up -d digest-web ntfy

# 6. Practice run: prints classifications, writes nothing
docker compose run --rm sorter --dry-run --limit 10

# 7. One real run, then check http://<your Tailscale IP>:8780/
docker compose run --rm sorter --limit 25

# 8. Enable the 07:00 timer (edit YOUR_USER and WorkingDirectory first)
nano systemd/email-sorter.service
sudo cp systemd/email-sorter.service systemd/email-sorter.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now email-sorter.timer
systemctl list-timers email-sorter.timer
```

What these do: `cp` copies the example files, `nano` edits them, `chmod 600` makes a file readable only by its owner, `docker compose build` builds the sorter image, `up -d` starts services in the background, `run --rm` runs the sorter once and removes the container afterwards, and `systemctl enable --now` turns on the daily timer.

WARNING: Docker-published ports bypass ufw. Keep `BIND_IP` set to your Tailscale IP. Never bind `0.0.0.0`.

Never paste your app password into chat, email, or an issue.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `IMAP_HOST` | `imap.gmail.com` | IMAP server |
| `IMAP_PORT` | `993` | IMAP over TLS port |
| `IMAP_USER` | (empty) | Your Gmail address |
| `IMAP_PASSWORD` | (empty) | Gmail App password (keep in `.env`, `chmod 600`) |
| `BIND_IP` | `100.x.y.z` placeholder | Tailscale IP that nginx (:8780) and ntfy (:8781) are published on. Used by `compose.yml`. |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint. In Docker, set it to the host's Tailscale IP, e.g. `http://100.x.y.z:11434`. |
| `OLLAMA_MODEL` | `qwen3:8b` | Local model used for classification |
| `OLLAMA_NUM_CTX` | `8192` | Model context size |
| `NTFY_URL` | `http://ntfy:8080` | Self-hosted ntfy base URL (ntfy.sh is refused) |
| `NTFY_TOPIC` | `forge-digest` | ntfy topic your phone subscribes to |
| `DIGEST_URL` | (empty) | Optional link shown in the digest footer, e.g. `http://100.x.y.z:8780/`. Omitted if empty. |
| `FIRST_RUN_DAYS` | `2` | On the first run, how many days back to read |
| `TZ` | `America/Chicago` | Time zone for digest dates |
| `DATA_DIR`, `DIGEST_DIR`, `RULES_FILE`, `REDACT_FILE` | container paths | Override only for a host-side run |

Flags: `--dry-run` (print only; write no state, digest, or push) and `--limit N` (process at most N messages).

Files: `rules.yml` maps sender domains, addresses, and subject keywords to categories. `redact.yml` lists names and addresses to scrub.

## Roadmap

- **Phase 2:** opt-in actions (labels, archive) only after phase 1 has been trusted for a while. Never auto-pay, never auto-follow unsubscribe links.
- **Workspace inbox:** a second, separate business inbox.
- **RAG:** search past digests with local embeddings.

## Screenshot

![Sample digest page (fake data)](docs/digest-screenshot.png)

The screenshot is not included yet. To make one safely, open [`docs/sample-digest.html`](docs/sample-digest.html) in a browser and capture it. It is rendered by `sorter.py`'s own HTML renderer from made-up messages with `example.com` senders, so no real email is shown. Never screenshot a real digest.

## Running the tests

```bash
pip install -r requirements.txt pytest
python -m pytest -q tests
```

The tests use fake people and addresses only and need no network.

## License

[MIT](LICENSE)
