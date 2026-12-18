# Immich — Self-Hosted Photo Library

Google Photos replacement running on Proxmox LXC 113 with RTX 3070 GPU for ML acceleration.

## Quick Reference

| | |
|-|-|
| **LXC** | 113 (privileged, Docker, GPU passthrough) |
| **IP** | 192.168.1.113 |
| **Port** | 2283 |
| **Public URL** | https://photos.jackshome.com |
| **GPU** | RTX 3070 (shared via device passthrough) |
| **Upload Storage** | `/mnt/ironwolf/Immich/upload` (IronWolf 8TB) |
| **DB Storage** | NVMe rootfs (32 GB, local Docker storage) |
| **Resources** | 4 cores · 8 GB RAM · 2 GB swap |

## Architecture

```
Cloudflare Tunnel (photos.jackshome.com)
        │
        ▼
LXC 113 (192.168.1.113:2283)
  ├── immich_server        — Web UI + API + media processing
  ├── immich_machine_learning — Face recognition, smart search (CUDA / RTX 3070)
  ├── immich_postgres      — PostgreSQL + VectorChord (vector search)
  └── immich_redis         — Cache (Valkey)

Storage:
  /ironwolf/Immich/upload  ← Photos & videos (IronWolf 8TB bind mount)
  /opt/immich/postgres     ← Database (NVMe rootfs)
  model-cache volume       ← ML models (~4 GB, Docker volume)
```

## Storage boundary and pending isolation

CT113 has only `mp0: /mnt/ironwolf,mp=/ironwolf`, not a
`/media` mount. Docker exposed only `/ironwolf/Immich/upload` as the server's
writable `/data`; `/data/backups` maps to its existing `upload/backups` directory.
PostgreSQL `/opt/immich/postgres` and the model-cache volume are on the guest
rootfs. The broad LXC bind nevertheless lets **guest root** write the sibling
`/ironwolf/backups/homelab-critical/restic`; Docker's narrower app mount does not
protect against compromise of the privileged guest.

The [PROXMOX archive-isolation proposal](../PROXMOX/docs/critical-backups.md#archive-exposure)
would narrow the guest bind to `/mnt/ironwolf/Immich → /ironwolf/Immich`, keeping
upload, application-managed backup and documented import paths unchanged.
The proposal is not applied. Host NFS exposure must be corrected in the same
coordinated plan, and the native guest-backup allowlist must support the new exact bind first.
Native guest archives exclude the external Immich tree; they cover the system
and database disk, not original-photo recovery.

## Files

| File | Purpose |
|------|---------|
| `docker-compose.yml` | Immich services with CUDA ML + NVENC transcoding |
| `hwaccel.transcoding.yml` | NVIDIA GPU config for video transcoding |
| `.env.example` | Template environment variables |
| `setup.sh` | Idempotent LXC bootstrap (Docker + NVIDIA toolkit + start) |
| `tv-screensaver/` | Nightly "TV Screensaver" album sync (see below) |
| `immichframe/` | ImmichFrame photo-frame server for the Echo/tablet screens (see below) |
| `info-archive/` | Nightly archive of screenshots and information pictures (see below) |

## TV Screensaver album

The living-room Streamer's screensaver (Immich TV app, Albums mode) shows the album
**TV Screensaver**: Jack's photos and videos from 2021 on that show any detected face
(Immich face detection, named or not) or a dog (smart-search distance to "a photo of a dog" below 0.93, checked by eye on
samples). The script uses whichever smart-search model Immich is set to, but the 0.93 cut-off only suits
the current model: retune it after changing models. Archived pictures are left out (see the
information-picture archive below). Edits to the album by hand are overwritten.

- Installed in CT113: `/opt/immich/tv-screensaver/sync.py`, plus
  `tv-screensaver-album.service` and `.timer` in `/etc/systemd/system`. It runs daily at 04:30
  New York time.
- Its own API key (`/opt/immich/tv-screensaver/api-key`, mode 600, not in Git) has only the
  album.read, album.create, albumAsset.create and albumAsset.delete permissions.
- It won't shrink the album below 1,000 matches. It exits with an error instead, for example
  if ML or face data went missing.
- Check: `pct exec 113 -- journalctl -u tv-screensaver-album -n 5`. Run now:
  `pct exec 113 -- systemctl start tv-screensaver-album`.

## ImmichFrame

[ImmichFrame](https://immichframe.dev) serves the **TV Screensaver** album as a
photo frame with a clock at `http://192.168.1.113:8080` (LAN only). Home Assistant's
hidden "Photos" dashboard keeps it as a fallback view; since 17 Dec the kitchen Echo shows
Home Assistant's own photo viewer instead, because ImmichFrame's web page can't be told to go
to the next or previous photo or pause (see [HOME-ASSISTANT](../HOME-ASSISTANT/AGENTS.md)).

- Installed in CT113 at `/opt/immichframe` from [`immichframe/`](immichframe/), as its
  own compose project (`docker compose` in that folder). The image is pinned to
  v1.0.38.0 because v1.0.39+ needs Immich v3.2 or newer; raise it after an Immich upgrade.
- Settings: `Config/Settings.yml` was imported once into `Config/immichframe.db`
  (owned by uid 1000, the container user). To change them, edit the file here, push it,
  delete the db in CT113 and restart the container (re-add the weather key as below). The admin UI stays disabled because no
  admin password is set.
- Its own API key (`/opt/immichframe/Config/api.key`, mode 600, uid 1000, not in Git) is
  named "ImmichFrame (Echo screens, read-only)" and has only the read permissions
  ImmichFrame documents.
- Weather uses Jack's OpenWeather key (`OPENWEATHER_API_KEY` in the Bitwarden Homelab
  project; ImmichFrame calls only the free current-weather API, not his capped One Call
  plan). The key lives only in `immichframe.db`, never in Git: when re-importing the
  settings, add `WeatherApiKey` to a temporary copy of `Settings.yml` in CT113, start the
  container, then restore the Git version of the file.
- Check: `pct exec 113 -- docker logs --tail 20 immichframe`;
  `curl -s -o /dev/null -w '%{http_code}' http://192.168.1.113:8080/api/Asset/RandomImageAndInfo`.

## Information-picture archive

Jack's screenshots, downloads (Reddit, browser, Instagram, AI images), WhatsApp pictures and
pictures taken for information (documents, IDs, medical screens, receipts, labels, parts,
screens) are archived automatically. They leave the timeline and,
because the screensaver sync only takes timeline pictures, the TV too. They stay
searchable under Archive. Nothing is deleted.

- Screenshots are recognised by file name, or as PNG/WebP without a camera. WhatsApp
  pictures are recognised by their `-WA` name; other downloads as pictures without a camera
  whose names aren't a camera's (`IMG_`, `PXL_`, `DSC`, date-time). Other pictures
  are compared with "information" and "memory" descriptions via smart search, plus the amount
  of text Immich's OCR read. A picture with a face needs stronger evidence. The cut-offs suit only
  `ViT-SO400M-16-SigLIP2-384__webli`; the script refuses to run under another model.
- Each picture is judged once, after smart search, OCR and face detection have finished on it.
  Judged IDs go to `/opt/immich/info-archive/seen.txt`, so a picture Jack unarchives stays
  unarchived.
- Installed in CT113: `/opt/immich/info-archive/archive.py`, `info-archive.service` and
  `.timer`. It runs daily at 04:00 New York time, before the screensaver sync.
- Its own API key (`/opt/immich/info-archive/api-key`, mode 600, not in Git) has only
  `asset.update`.
- It stops with an error instead of archiving more than 1,000 pictures in one run. For a
  deliberate large run, use `--backfill`.
- Check: `pct exec 113 -- journalctl -u info-archive -n 5`. Run now:
  `pct exec 113 -- systemctl start info-archive`.

## Home Assistant photo search

The kitchen Echo's photo viewer and voice photo search (see [HOME-ASSISTANT](../HOME-ASSISTANT/AGENTS.md))
calls Immich's search API with its own key, "Home Assistant (Echo photos, read-only)"
(`asset.read`, `asset.view`, `album.read`, `person.read`), kept only in Home Assistant's
`secrets.yaml`. The machine-learning container keeps its models loaded
(`MACHINE_LEARNING_MODEL_TTL=0`, text model preloaded, about 3 GB of the card), so a spoken
search answers in about 0.2 s instead of 3-6 s after idle.

## Assistant access

Winston (`jack_personal`) and Penelope (`default`) each have their own all-permission API key on
Jack's account, as `IMMICH_URL` and `IMMICH_API_KEY` in their profile `.env`, so they can tag,
organise and delete like Karen. Karen works through root on CT113. Revoke a key under Account
Settings → API Keys.

## Deploy

### Prerequisites (Proxmox host)

1. **NVIDIA driver** installed on Proxmox host (`nvidia-smi` shows RTX 3070); the
   [recovery guide](../PROXMOX/docs/recovery-guide.md) owns driver packages and updates
2. **LXC 113** created with GPU device passthrough (see LXC Config below)

### LXC Creation

```bash
pct create 113 local:vztmpl/debian-13-standard_13.0-1_amd64.tar.zst \
  --hostname immich \
  --cores 4 --memory 8192 --swap 2048 \
  --net0 name=eth0,bridge=vmbr0,ip=192.168.1.113/24,gw=192.168.1.1 \
  --storage local-lvm --rootfs local-lvm:32 \
  --mp0 /mnt/ironwolf,mp=/ironwolf \
  --unprivileged 0 \
  --features nesting=1 \
  --onboot 1 \
  --start 0
```

### GPU Passthrough (run on the Proxmox host)

```bash
pct set 113 --dev0 /dev/nvidia0 --dev1 /dev/nvidiactl \
  --dev2 /dev/nvidia-uvm --dev3 /dev/nvidia-uvm-tools
```

Use Proxmox `devN` entries, not hand-written `lxc.cgroup2.devices.allow` lines:
the `nvidia-uvm` device number is assigned at boot and can change, and a stale
number makes CUDA fail (`CUDA failure 999`) so machine learning silently falls
back to the CPU. `devN` reads the current numbers at container start.

### GPU settings inside Immich

Administration → Settings → Video Transcoding → Hardware Acceleration is set to
**NVENC** with hardware decoding on, so video conversion runs on the RTX 3070.
Machine Learning → Smart Search uses `ViT-SO400M-16-SigLIP2-384__webli` (best English model in
Immich's list that fits the card). Changing it needs a full Smart Search re-run (about 45 minutes on
the card) and a TV Screensaver dog cut-off retune.
To confirm both GPU paths after a driver, kernel or Immich change:

```bash
pct exec 113 -- docker logs --since 10m immich_machine_learning 2>&1 | grep -c "Falling back"  # want 0
pct exec 113 -- docker logs --since 10m immich_server 2>&1 | grep -i nvenc
nvidia-smi --query-compute-apps=process_name,used_memory --format=csv  # python appears after a smart search
```

### Start Immich

```bash
# Start LXC
pct start 113

# Copy files into LXC
pct exec 113 -- mkdir -p /opt/immich
# Copy docker-compose.yml, hwaccel.transcoding.yml, .env.example, setup.sh to /opt/immich/

# Run setup
pct exec 113 -- bash /opt/immich/setup.sh
```

### Verify

```bash
# Health check
curl http://192.168.1.113:2283/api/server/ping

# GPU in Docker
pct exec 113 -- docker run --rm --gpus all nvidia/cuda:12.4.0-base-ubuntu22.04 nvidia-smi

# Logs
pct exec 113 -- docker compose -f /opt/immich/docker-compose.yml logs -f
```

## Google Photos Migration

1. Request **Google Takeout** (photos only, .tgz, 50 GB chunks)
2. Transfer archives to `/ironwolf/Immich/import/` (LAN transfer recommended)
3. Use **[immich-go](https://github.com/simulot/immich-go)** to import with metadata:
   ```bash
   immich-go upload from-google-photos /ironwolf/Immich/import/takeout-*.tgz
   ```
4. Verify: dates, GPS, face recognition, smart search

## Maintenance

```bash
# Update Immich (edit IMMICH_VERSION in .env, then):
pct exec 113 -- bash -c "cd /opt/immich && docker compose pull && docker compose up -d"

# Backup database
pct exec 113 -- docker exec immich_postgres pg_dumpall -U postgres > immich-db-backup.sql

# View logs
pct exec 113 -- docker compose -f /opt/immich/docker-compose.yml logs -f immich-server

# Restart
pct exec 113 -- docker compose -f /opt/immich/docker-compose.yml restart
```

## Related Repos

| Repo | What to update |
|------|---------------|
| [NETWORK](https://github.com/jck411/NETWORK) | IP allocation, DNS records, tunnel ingress |
| [PROXMOX](https://github.com/jck411/PROXMOX) | LXC inventory, resource table |
| [jackshome.com](https://github.com/jck411/jackshome.com) | Tunnel config, DNS records |
