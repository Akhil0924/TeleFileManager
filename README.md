# TeleUpload

**TeleUpload** is a full-stack web application with a **frosted glassmorphic UI** that indexes, organizes, uploads, and streams large files stored inside a **Telegram supergroup with forum topics**.

Each Telegram forum topic is presented as a folder in a responsive React + Tailwind CSS management console, while an asynchronous Python (`aiohttp` + `Hydrogram` + `SQLite`) backend keeps Telegram as the source of truth and provides **public, no-login direct download links** (`/d/{group_id}/{topic_id}/{unique_file_id}`) with full HTTP byte-range (`206 Partial Content`) support for browsers and download accelerators (`aria2c`, `1DM`, `curl`, `wget`).

## Key Features & Architecture

1. **Telegram Source of Truth (`backend/telegram_service.py`)**:
   - Connects using a **user session string** (`TG_SESSION_STRING`) via `hydrogram.Client`.
   - Resolves the forum supergroup peer dynamically (`Client.resolve_peer`) rather than constructing invalid raw `InputChannel` objects.
   - Synchronizes forum topics and historical media messages at startup, and registers live Hydrogram handlers (`MessageHandler`, `EditedMessageHandler`, `DeletedMessagesHandler`).
   - Creating, renaming, or deleting a folder in the UI applies the corresponding forum topic change directly on Telegram.

2. **SQLite Metadata Index & Custom Filename Preservation (`backend/db.py`)**:
   - Indexes `topic_id`, `message_id`, `telegram_file_id`, `telegram_filename`, `custom_filename`, `size`, `mime_type`, `file_kind`, `caption`, `has_thumb`, `date`, and `last_seen`.
   - Replaces spaces (`' '`) with dots (`'.'`) automatically in filenames.
   - Defaults the file caption to the dot-normalized filename when no custom caption is entered, and passes the first **60 characters** of the frontend filename as the `file_name` parameter when uploading to Telegram while preserving the full custom filename in SQLite.

3. **Single Unified Direct Download Button & Alphanumeric Links (`backend/security.py`, `backend/routes.py`)**:
   - Every file has a single **Download** button that triggers an immediate direct download and copies the shareable public URL structured as:
     ```text
     /d/{group_id}/{topic_id}/{unique_file_id}
     ```
   - `unique_file_id` is strictly **alphanumeric** (`[A-Za-z0-9]+`), encoding the message reference and a Base62 HMAC-SHA256 signature derived from `SESSION_SECRET`.
   - Verified in constant time via `hmac.compare_digest`; invalid tokens return `404 Not Found`.

4. **Telegram Thumbnails & File-Type Logos (`frontend/src/components/FileThumbnail.jsx`)**:
   - Streams and caches embedded Telegram thumbnails on disk (`data/thumbs/{message_id}.jpg`) served from `/api/files/{message_id}/thumb` with `ETag` and `Cache-Control: immutable`.
   - Automatically renders color-coded vector emblems when a Telegram thumbnail is not present: **PDF** (`PDF`), **Excel / CSV** (`XLS`), **Word** (`DOC`), **PowerPoint** (`PPT`), **Archive** (`ZIP`), **Video** (`VID`), **Audio** (`AUD`), **Image** (`IMG`), and **Code/Text** (`TXT`).

5. **Vertical Upload Tasks Aside with Cancel & Cancel All (`frontend/src/components/UploadActivityArea.jsx`)**:
   - Dedicated right-hand glass Aside panel (and mobile slide-over drawer) displaying vertically stacked upload cards with filename, total size, uploaded size, speed, ETA, elapsed time, a per-task **Cancel** button, and a header **Cancel All** button.

## Why `import secrets; print(secrets.token_hex(32))` Is Used

When setting up `.env`, you generate `SESSION_SECRET` using Python's `secrets` module:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

### How It Works
- Unlike Python's `random` module (which uses the Mersenne Twister PRNG and is completely predictable after observing enough outputs), `secrets.token_hex(32)` reads **32 bytes (256 bits) of true cryptographic entropy** from the operating system's CSPRNG (`/dev/urandom` / `getrandom()` on Linux, `CryptGenRandom` / `BCryptGenRandom` on Windows) and encodes it as a 64-character hexadecimal string.

### Scenarios Where `secrets.token_hex(32)` Is Useful
1. **HMAC Signing Keys (`SESSION_SECRET`)**: In TeleUpload, `SESSION_SECRET` signs both the `HttpOnly` management session cookies and the alphanumeric `unique_file_id` download tokens (`/d/{group_id}/{topic_id}/{unique_file_id}`). Because it has 256 bits of entropy, an attacker cannot brute-force or forge download URLs for other message IDs.
2. **Instant Link Revocation**: If a shared download link is leaked and you want to revoke all previously shared public links at once, running `secrets.token_hex(32)` to rotate `SESSION_SECRET` immediately invalidates every old `unique_file_id`.
3. **Webhook & API Bearer Secrets**: Generating shared secrets for verifying incoming webhooks (such as Telegram Bot `X-Telegram-Bot-Api-Secret-Token`, GitHub `X-Hub-Signature-256`, or CI/CD deployment hooks).
4. **CSRF Tokens, Password Reset Links & Key Derivation Salts**: Creating unguessable one-time tokens or 256-bit salts for PBKDF2/HKDF/Argon2 encryption keys.

## Optimizations for Google Cloud ($300 Free Trial Credits)

TeleUpload is specifically tuned to minimize CPU time, RAM footprint, disk IOPS, and network egress on GCP:

1. **Smart Adaptive Frontend Polling**: The UI only polls `/api/uploads` while uploads are actively queued or running (and pauses when browser tabs are hidden), dropping idle background requests to **zero** so Cloud Run can scale down or a small GCE VM stays at `< 1%` CPU.
2. **Low-Memory SQLite Pragmas**: Configured with `PRAGMA temp_store = MEMORY`, `PRAGMA cache_size = -4000` (~4 MB page cache), `PRAGMA mmap_size = 0`, and `WAL` mode so the entire backend runs comfortably inside a **128 MB – 256 MB RAM** footprint (`e2-micro` VM or smallest Cloud Run tier).
3. **Disk + HTTP Thumbnail Caching**: Telegram thumbnails are downloaded at most once, cached under `data/thumbs/`, and served with `Cache-Control: private, max-age=86400, immutable` and `ETag` (`304 Not Modified`).
4. **Zero-Buffering Media Streaming**: Large files are streamed in bounded 1 MiB chunks (`Client.stream_media`) with TCP backpressure (`await response.write(chunk)`), so streaming a 2 GB video uses only a few megabytes of RAM.

## Setup & Local Development

### 1. Configure `.env` and Generate Your Session String

```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Populate `TG_API_ID`, `TG_API_HASH`, `TG_CHAT_ID`, `APP_PASSWORD`, and `SESSION_SECRET` in `.env`, then generate your user session string:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m backend.session
```

### 2. Run Locally (Backend + Vite Dev Server)

**Terminal 1 — Python Backend (`:8080`):**
```bash
source .venv/bin/activate
python -m backend
```

**Terminal 2 — React + Vite Frontend (`:5173`, proxying `/api` and `/d` to `:8080`):**
```bash
cd frontend
npm install
npm run dev
```

### 3. Run with Docker Compose

```bash
docker compose up --build -d
```

### 4. Using Direct Download Links with Download Managers

Every file's **Download** button points directly to `/d/{group_id}/{topic_id}/{unique_file_id}` and copies the link when clicked:

```bash
# aria2c multi-connection segmented download with resume
aria2c -c -x 8 -s 8 "https://your-domain.example.com/d/1234567890/42/dwZ7K9mP2xQ4nL8vR1tY5wA3b"

# curl with automatic resume and Content-Disposition filename
curl -fL -C - -O -J "https://your-domain.example.com/d/1234567890/42/dwZ7K9mP2xQ4nL8vR1tY5wA3b"
```

## Google Cloud Platform (GCP) Deployment Notes

> **Cost & Billing Disclaimer**: Cloud resources (compute instances, persistent disks, secret access, and outbound network egress) can incur charges. Even with GCP's $300 trial credit, **no deployment is guaranteed to be free**. Always configure a budget alert first.

1. **Create a Budget Alert**: In [Google Cloud Billing Budgets](https://console.cloud.google.com/billing/budgets), set a monthly alert (e.g., `$5` or `$10`) with notifications at `50%`, `90%`, and `100%`.
2. **Use Secret Manager**: Store `TG_API_HASH`, `TG_SESSION_STRING`, `APP_PASSWORD`, and `SESSION_SECRET` in Google Cloud Secret Manager.
3. **Persistent SQLite Storage**: Mount a persistent volume at `/app/data` (on a Compute Engine `e2-micro` VM with Docker Compose, or Cloud Run Gen2 with `--min-instances=0 --max-instances=1` and a persistent volume).
4. **Public Ingress for `/d/...` Links**: Enable `--allow-unauthenticated` on Cloud Run so download managers can access `/d/{group_id}/{topic_id}/{unique_file_id}` without Google IAM headers while `/api/*` stays protected by `APP_PASSWORD`.
