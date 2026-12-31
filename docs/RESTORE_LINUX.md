# Restore Oracle on Linux

This is the runbook for rebuilding the Oracle after reinstalling Linux on the
Z13. It assumes the Linux target is a fresh install on the same machine; the
Windows baseline and exact versions are in
[MACHINE_STATE.md](MACHINE_STATE.md).

> **Validate before wiping a working install.** These steps were written from the
> Windows baseline and have since been executed on this machine; the live Linux
> install is recorded at the end of [MACHINE_STATE.md](MACHINE_STATE.md). On a
> new machine, boot a live USB (Ubuntu 26.04 LTS or Fedora 43), run the GPU/model
> smoke test in Phase 1, and only then repartition.
>
> The fast path is: clone → `bootstrap.sh` → restore the small state archive →
> re-pull models → index → enable the systemd units → `scripts/doctor.sh`.
> The long pole is the corpus (270 GB) and index (109 GB); both can be rebuilt.

## What you need before you start

- A Linux install with **200 GB+** free for the OS, venv, seed corpus and index.
  The current NVMe is 954 GB with 217 GB free on `C:`; shrink `C:` or use an
  external drive. The 28 GB partition is too small for the full corpus.
- The current LAN subnet (DHCP; it roams). On 2026-12-05 it was
  `192.168.1.0/24`, host `192.168.1.196`.
- The BIOS setting for the iGPU UMA/frame buffer: ~**48 GB** (the baseline).
  If the BIOS is reset, re-set it before judging model memory.
- Optional: an external copy of `oracle-state-*.tar.gz` from
  `scripts/backup.sh` (small) and, if you cannot re-download, the corpus/index.

## Phase 0 — before wiping Windows

1. Commit and push everything: `git -C C:\Oracle\repo status`, commit, push.
2. Make the small state backup and copy it off the machine:

   ```powershell
   C:\Oracle\repo\scripts\backup.ps1 --output E:\oracle-backup
   ```

   It contains `local/` (personal lists and audit files), `reference/`,
   `manifest/`, the Open WebUI `data/` database, and the Lemonade JSON configs
   (plus `strixite-config/` when run on a strixite host).
   It does **not** include the 270 GB corpus or 109 GB index unless you pass
   `--with-corpus` / `--with-index`. The default also excludes
   `local/quarantine/` (distribution-restricted PDFs), BIOS packages under
   `local/asus/`, and browser debug screenshots; copy those separately if you
   need them.
3. Record the model list and versions ([MACHINE_STATE.md](MACHINE_STATE.md) is that record).
4. Check BitLocker and Secure Boot **as administrator** before shrinking the
   Windows partition:
   `Get-BitLockerVolume` and `Confirm-SecureBootUEFI`.
5. If you keep Windows, note that its 64 GB pagefile and the SAC hybrid
   `llama-server` workaround are Windows-only and do not carry over.

## Phase 1 — install Linux and prove the GPU

1. Install **Ubuntu 26.04 LTS** or **Fedora 43** (kernel 6.15+; current 6.17/6.18
   is fine) on a 200 GB+ partition. Keep the EFI partition. A normal desktop
   install is enough; no server ISO needed.
2. Update, then install the basics:

   ```bash
   sudo apt update && sudo apt upgrade -y
   sudo apt install -y git curl aria2 python3 python3-venv python3-pip \
     build-essential pkg-config jq mesa-vulkan-drivers vulkan-tools clinfo \
     sqlite3
   # Fedora: sudo dnf install -y git curl aria2 python3 python3-pip gcc gcc-c++ \
   #   make jq mesa-vulkan-drivers vulkan-tools clinfo sqlite
   ```

3. Give your user GPU access (log out/in afterwards):

   ```bash
   sudo usermod -aG render,video "$USER"
   ```

4. Prove the GPU before going further:

   ```bash
   vulkaninfo --summary | head -40     # expect the Radeon 8060S / gfx1151
   clinfo | grep -i "device name"      # optional
   ```

   ROCm for `gfx1151` is installed by Lemonade's `rocm` backend later (TheRock);
   you do not need a system ROCm install for the Oracle. If you want `rocminfo`
   independently, install ROCm from AMD's repo, but do not block the restore on
   it.

## Phase 2 — clone and bootstrap

```bash
export ORACLE_HOME="$HOME/oracle"          # or /srv/oracle; see the note below
mkdir -p "$ORACLE_HOME"
git clone https://github.com/jbhicks/oracle.git "$ORACLE_HOME/repo"
cd "$ORACLE_HOME/repo"
chmod +x bootstrap.sh scripts/*.sh    # git already records the exec bit; this is a safety net
./bootstrap.sh
```

Add the export to your shell profile so every login and systemd unit sees it:

```bash
echo 'export ORACLE_HOME="$HOME/oracle"' >> ~/.profile
```

`bootstrap.sh` creates `corpus/ logs/ models/ tools/ index/ local/` and installs
aria2, python3, git, curl and the portable kiwix-tools.

**If you choose `/srv/oracle`** (recommended if you also want the Lemonade system
service to see the data — legacy rationale: Lemonade was retired on the live
host 2026-12-31, but this still applies if it is ever reinstated), create it
first and keep it owned by your user:

```bash
sudo install -d -o "$USER" -g "$USER" /srv/oracle
export ORACLE_HOME=/srv/oracle
```

The Lemonade `.deb` runs as the `lemonade` system user with `ProtectHome=yes`;
that service cannot read `/home`. Keep **Lemonade's model store** outside `/home`
(Phase 5) even if `ORACLE_HOME` stays in your home. The Oracle's own Python
processes run as you and can read either location.

## Phase 3 — restore the small state

If you made a backup in Phase 0:

```bash
"$ORACLE_HOME/repo/scripts/backup.sh" --restore /media/you/oracle-backup/oracle-state-YYYYmmdd-HHMM.tar.gz
```

It restores `local/`, `reference/`, `manifest/`, `openwebui/data/` and a
`lemonade-config/` directory. Copy the Lemonade JSONs to wherever the Linux
install keeps its config (system service: `/var/lib/lemonade`; user install:
`~/.config/lemonade`):

```bash
sudo install -d -o lemonade -g lemonade /var/lib/lemonade   # system service only
sudo cp "$ORACLE_HOME/lemonade-config/"*.json /var/lib/lemonade/
```

If `strixite-config/` is in the archive (created on a strixite host), install it
instead of (or alongside) Lemonade:

```bash
sudo install -d ~/.config/containers/systemd ~/.config/systemd/user/oracle-web.service.d
cp "$ORACLE_HOME/strixite-config/containers-systemd/"*.container ~/.config/containers/systemd/
cp "$ORACLE_HOME/strixite-config/user-systemd/"* ~/.config/systemd/user/
cp -r "$ORACLE_HOME/strixite-config/oracle-web.service.d/." ~/.config/systemd/user/oracle-web.service.d/
systemctl --user daemon-reload
```

`strixite-config/oracle-web.service.d/` may also hold non-strixite drop-ins, so
only copy what belongs to the inference server you plan to run.

If you did **not** make a backup, the repo already contains `reference/` and
`manifest/`; the only lost state is `local/` (personal source lists) and the
Open WebUI chat database. They are not required to run.

## Phase 4 — Python venv and the Oracle package

The scripts create the venv on first use, but doing it explicitly makes failures
visible:

```bash
python3 -m venv "$ORACLE_HOME/venv"
"$ORACLE_HOME/venv/bin/python" -m pip install --upgrade pip
"$ORACLE_HOME/venv/bin/python" -m pip install -r "$ORACLE_HOME/repo/requirements.txt"
```

`requirements.txt` includes `libzim`, `pymupdf`, `lancedb`, `pyarrow`, `numpy`,
`requests` and the `fastembed` CPU fallback. If `libzim` fails to build, install
the distro build deps (`libzim-dev`, `zlib1g-dev`, `meson`, `ninja-build`) or use
a wheel from PyPI.

## Phase 5 — embedder + inference server

### 5a. Embedder (`llama-server` on 8091)

The Oracle looks for `llama-server` in this order: `$ORACLE_LLAMA_SERVER`, a
binary under `$ORACLE_HOME/tools/llama.cpp` (searched recursively), `PATH`, then
Lemonade's bundled builds (`~/.cache/lemonade/bin/llamacpp/...` or
`~/.local/lemonade/cache/bin/llamacpp/...`).

The cleanest restore is a standalone llama.cpp under `$ORACLE_HOME/tools`:
(the live host's vulkan build was rescued from the retired Lemonade and now
lives at `$ORACLE_HOME/tools/llama.cpp/llamacpp/vulkan/`):

```bash
mkdir -p "$ORACLE_HOME/tools/llama.cpp"
# Download a current llama.cpp Linux (Vulkan or ROCm) release asset, e.g.
# llama-b12973-bin-ubuntu-vulkan-x64.zip from github.com/ggml-org/llama.cpp/releases
unzip llama-b12973-bin-ubuntu-vulkan-x64.zip -d "$ORACLE_HOME/tools/llama.cpp"
# verify:
"$ORACLE_HOME/tools/llama.cpp/llama-server" --version
```

Alternatively set `ORACLE_LLAMA_SERVER=/path/to/llama-server`. The embedder
downloads `bge-small-en-v1.5-f16.gguf` to `$ORACLE_HOME/models/embed/` on first
use (`ORACLE_EMBED_GGUF` overrides the path). The CPU fallback is `fastembed`,
same model, and is slower; keep the GPU path.

### 5b. strixite inference server (the current default)

The Oracle's default LLM is **strixite**: a podman Quadlet container running
Qwen4-35B-A3B-Uncensored (5-bit experts) on the Strix Halo iGPU, publishing an
OpenAI-compatible API on `:5300` (`/health`, `/v1/models`, LAN + loopback;
`/v1/chat/completions`). The repo ships everything needed in
[deploy/systemd/](../deploy/systemd/): `strixite.container` (the Quadlet),
`strixite-autostart.service` (a real `Wants=` unit — Quadlet's own `[Install]`
does not fire on user systemd), and the
`oracle-web.service.d/strixite.conf` drop-in that points oracle-web at it.

The weights are the `strixw` conversion of the Qwen4 checkpoint (conversion
steps in [HYDRATION.md](HYDRATION.md), "Example: strixite on AMD Strix Halo").
Put them under `$ORACLE_HOME/models/strix-infer/` so the container sees them at
`/models`:

```
$ORACLE_HOME/models/strix-infer/converted/Qwen4-35B-A3B-Uncensored.q5/weights.strixw
$ORACLE_HOME/models/strix-infer/converted/Qwen4-35B-A3B-Uncensored.ngram-s4/ngram.table
```

Install and start (adjust the `Volume=` host path in `strixite.container` if
your `ORACLE_HOME` differs):

```bash
mkdir -p ~/.config/containers/systemd
cp "$ORACLE_HOME/repo/deploy/systemd/strixite.container" ~/.config/containers/systemd/

mkdir -p ~/.config/systemd/user
cp "$ORACLE_HOME/repo/deploy/systemd/strixite-autostart.service" ~/.config/systemd/user/
cp -r "$ORACLE_HOME/repo/deploy/systemd/oracle-web.service.d" ~/.config/systemd/user/

systemctl --user daemon-reload
systemctl --user enable --now strixite-autostart.service
```

Verify before moving on:

```bash
curl -s http://127.0.0.1:5300/health
curl -s http://127.0.0.1:5300/v1/models
```

Tuning notes (all live in `strixite.container`):

- `--capacity 131072` (one 128k slot) is the tuned value for this 62 GiB
  machine sharing the GPU with the desktop. At 262k the KV cache had no growth
  headroom and strixite refused K/V expansion; halving the context fixed it.
  `--low-memory adapt` lets strixite lower its own allocation floor when free
  RAM is tight instead of refusing to start (it turns back on automatically
  when ~10 GiB are available).
- `--prompt-cache-ram-margin-gib 8` and `--prompt-cache-disk-free-gib 105`
  keep the project's 100 GB free-disk floor intact while the prompt cache
  spills to disk.
- Exit status 4 means the startup memory check refused. Free RAM, then
  `systemctl --user restart strixite`; `journalctl --user -u strixite` shows
  why.

### 5c. Lemonade (legacy fallback; also the Windows path)

**Retired on the live Linux host 2026-12-31**: `lemonade.service`/
`lemonade-load.service`, `~/.local/lemonade`, `~/.config/lemonade` (JSONs kept
in `$ORACLE_HOME/local/lemonade-config/`), `lemonade-load-qwen4` and the 34 GB
Q4_K_M GGUF were removed; `oracle/config.py` now defaults to strixite. This
section is only for reinstating Lemonade (or a fresh Windows-style install).

Lemonade is the fallback inference server and the original Windows path. It
serves Qwen3.6-35B-A3B (the pre-strixite default) and can serve Qwen4
uncensored through llama.cpp. Install the Linux package for the **2026.50.5 or
newer** release (Qwen4 needs 2026.50.5+):

```bash
# Debian/Ubuntu (check the current asset name on the release page)
sudo apt install ./lemonade-server_2026.50.5-debian13_amd64.deb
# Fedora:
# sudo dnf install ./lemonade-server-2026.50.5-fc43.x86_64.rpm
sudo systemctl enable --now lemond
```

Prepare a model store outside `/home` and give the service user GPU access:

```bash
sudo install -d -o lemonade -g lemonade /srv/lemonade/models
sudo usermod -aG render,video lemonade
sudo systemctl restart lemond
```

Apply the two settings the restore needs (the REST endpoint writes the service's
config; it is loopback-only):

```bash
curl -s -X POST http://127.0.0.1:13305/internal/set \
  -H 'Content-Type: application/json' \
  -d '{"host":"0.0.0.0","models_dir":"/srv/lemonade/models"}'
sudo systemctl restart lemond
```

If your Lemonade build rejects `models_dir` on `/internal/set`, put it in
`/var/lib/lemonade/config.json` (`"models_dir": "/srv/lemonade/models"`), keep
the file owned by `lemonade`, and restart `lemond`.

> `models_dir` must be outside `/home` because the `.deb` unit sets
> `ProtectHome=yes`. If you prefer to keep the default cache, add a systemd
> drop-in with `BindReadOnlyPaths=` for the `lemonade` user's cache and model
> directory instead; the `/srv` path is simpler and survives reinstalls.

Install a backend and pull the vetted model:

```bash
curl -s -X POST http://127.0.0.1:13305/v1/install \
  -H 'Content-Type: application/json' -d '{"recipe":"llamacpp","backend":"rocm"}'
# or vulkan if you prefer the Mesa path; the vetted 3.6 used Vulkan on Windows

curl -s -X POST http://127.0.0.1:13305/v1/pull \
  -H 'Content-Type: application/json' \
  -d '{"model_name":"Qwen3.6-35B-A3B-GGUF","recipe":"llamacpp"}'
```

Set the vetted model's options (the Windows baseline used 262,144 context and
Vulkan; ROCm is a valid alternative on Linux):

```bash
curl -s -X POST http://127.0.0.1:13305/api/v1/models/Qwen3.6-35B-A3B-GGUF/options \
  -H 'Content-Type: application/json' \
  -d '{"ctx_size":262144,"llamacpp_backend":"vulkan"}'

# Load it once; the Oracle uses the loaded model and never loads one implicitly.
curl -s -X POST http://127.0.0.1:13305/api/v1/load \
  -H 'Content-Type: application/json' \
  -d '{"model_name":"Qwen3.6-35B-A3B-GGUF"}'
```

Verify the server before moving on:

```bash
curl -s http://127.0.0.1:13305/api/v1/health | jq '{version, model_loaded}'
curl -s http://127.0.0.1:13305/api/v1/models | jq -r '.data[].id'
```

### 5d. Optional: Qwen4 uncensored on Lemonade

Only needed if you serve Qwen4 through Lemonade — the strixite path in 5b
already runs the same model natively. On the Lemonade path it is an
owner-requested extra that was **not** made the default until the deep battery
passes. Pull it with the REST body (the CLI can auto-detect the projector, but
the explicit form is unambiguous):

```bash
curl -s -X POST http://127.0.0.1:13305/v1/pull \
  -H 'Content-Type: application/json' -d '{
    "model_name":"user.Qwen4-35B-A3B-Uncensored",
    "recipe":"llamacpp",
    "source":"huggingface",
    "checkpoints":{
      "main":"OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF:Q4_K_M",
      "mmproj":"OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF:mmproj-Qwen4-35B-A3B-Uncensored-BF16.gguf"
    },
    "labels":["chat","vision"],
    "size":34.4
  }'
```

Set its options. On Linux, ROCm can hold the 14 GB PLE table in VRAM; put it
there so the host does not have to. Confirm the device name with the backend's
`llama-server --list-devices` (this was `ROCm0` on Windows; it is normally
`ROCm0` on Linux too):

```bash
curl -s -X POST http://127.0.0.1:13305/api/v1/models/user.Qwen4-35B-A3B-Uncensored/options \
  -H 'Content-Type: application/json' -d '{
    "ctx_size":16384,
    "llamacpp_backend":"rocm",
    "llamacpp_args":"--reasoning off --parallel 1 -ot per_layer_token_embd=ROCm0"
  }'
```

Qwen4 defaults to thinking; `--reasoning off` is required for the emergency
latency budget. With Vulkan, do **not** pass the `-ot` (Vulkan rejects the single
14 GB PLE buffer); use ROCm when you want the PLE in VRAM. Linux has no Smart
App Control, so the Windows trusted-launcher workaround is not used or needed.

## Phase 6 — index and the library

Re-index the vetted reference first, then start the incremental indexer:

```bash
cd "$ORACLE_HOME/repo"
scripts/index.sh -r                 # reference/critical-numbers.md, tier 0
scripts/index.sh -w 10 -b           # everything; starts the embedder on 8091
scripts/index.sh -s                 # progress
```

`-w 10` keeps picking up downloads; it exits once nothing is pending. The
embedding server is started on demand and should answer
`http://127.0.0.1:8091/health`.

The corpus itself is downloaded by the existing tooling:

```bash
scripts/download.sh -t 1            # Essentials, ~15 GB
scripts/download.sh -t 2            # Core, +~125 GB
scripts/status.sh
scripts/verify.sh                   # checksums (run --write once after a fresh copy)
```

A full 270 GB corpus and 109 GB index take hours; a tier-1 seed is enough to
prove the pipeline, then let the downloader/indexer run.

Kiwix is started by the watchdog unit below. The raw `scripts/serve.sh` also
works for a foreground test.

Maintenance — vector fragments: every indexing batch appends a small lancedb
fragment, and lancedb logs `Table has N small fragments ... Run optimize()`
once they pile up. With the **indexer stopped**, merge them with:

```bash
cd "$ORACLE_HOME/repo"
"$ORACLE_HOME/venv/bin/python" -m oracle.store --compact
```

On a large vector store this merges small fragments and removes versions older
than 1 day. Restart `oracle-web` afterward if it was running so it reopens the
compacted snapshot (`systemctl --user restart oracle-web`). Verify active
fragments with `t.stats()["fragment_stats"]` rather than counting `.lance` files
on disk (old versions still count on disk until pruned). The IVF_PQ ANN index
survives `optimize()`.

Vector search uses an IVF_PQ ANN index (`python -m oracle.store --index`,
idempotent): 4096 partitions / 96 sub-vectors / 8-bit PQ over the chunk
vectors (~2.2 GB, 66 s build on 21.3M vectors). `Store.vector` scans
`VECTOR_NPROBE=256` partitions and re-ranks `VECTOR_REFINE_FACTOR=10` x k
candidates against the exact vectors - measured recall@40 = 1.000 vs the flat
scan at ~20 ms vs ~6 s (tune with `ORACLE_VECTOR_NPROBE` /
`ORACLE_VECTOR_REFINE_FACTOR`). Rows appended after the build are flat-merged
into results; re-run `--index` after a large ingest. With no index present the
search silently falls back to the flat cosine scan.

## Phase 7 - systemd user units

The repo ships [deploy/systemd/](../deploy/systemd/) user units for the
long-running pieces (see [its README](../deploy/systemd/README.md)): the
`oracle-*` services plus the strixite Quadlet, its autostart wrapper and the
oracle-web drop-in. They assume `ORACLE_HOME=~/oracle`; edit the
`Environment=`/`Volume=`/paths if yours is different. The units call
`/bin/bash` explicitly, so they do not depend on the checkout's executable bit.

```bash
# Oracle user services + the strixite wiring for oracle-web
mkdir -p ~/.config/systemd/user
cp "$ORACLE_HOME/repo/deploy/systemd/"oracle-*.service ~/.config/systemd/user/
cp -r "$ORACLE_HOME/repo/deploy/systemd/oracle-web.service.d" ~/.config/systemd/user/

# strixite inference server (Quadlet has its own directory)
mkdir -p ~/.config/containers/systemd
cp "$ORACLE_HOME/repo/deploy/systemd/strixite.container" ~/.config/containers/systemd/
cp "$ORACLE_HOME/repo/deploy/systemd/strixite-autostart.service" ~/.config/systemd/user/

systemctl --user daemon-reload
systemctl --user enable --now strixite-autostart.service \
  oracle-index.service oracle-kiwix.service oracle-web.service
sudo loginctl enable-linger "$USER"    # start at boot, before/without a login
```

`oracle-maps.service` (8096) is **optional**: it needs `$ORACLE_HOME/tools/pmtiles`
(go-pmtiles >= 1.31) and a `*.pmtiles` archive in `$ORACLE_HOME/maps/` (the US
basemap is built per [PLANNED.md](PLANNED.md)); enable it after restoring those.

`valhalla.container` (8002, routing) is optional too: it needs the US Valhalla
tiles in `$ORACLE_HOME/maps/valhalla/` (built per [PLANNED.md](PLANNED.md), about
20 GB tiles plus a 20 GB tar) and a `valhalla-autostart.service` wrapper to start
at login.

Both backends surface in the web UI at `http://127.0.0.1:8090/map`: a
same-origin MapLibre GL page (vendored under `oracle/static/map/`, no CDN at
runtime) with a dark Protomaps-style basemap and Valhalla routing. `oracle-web`
proxies tiles (`/map/tiles/...`) and routes (`POST /map/route`) to the two
services; relocate them with `ORACLE_MAPS_URL` / `ORACLE_VALHALLA_URL`. If a
backend is down the page still loads and its status LED goes amber.

Open WebUI is optional. Install its venv **before** enabling its unit; otherwise
the unit restart-loops while the venv is missing:

```bash
python3 -m venv "$ORACLE_HOME/openwebui/venv"
"$ORACLE_HOME/openwebui/venv/bin/pip" install open-webui
systemctl --user enable --now oracle-openwebui.service
```

If you serve through Lemonade instead of strixite (fallback/Windows path), its
`lemond` is a **system** service and stays separate:

```bash
sudo systemctl enable --now lemond
```

Check them:

```bash
systemctl --user --no-pager --lines=0 status strixite oracle-web oracle-openwebui oracle-kiwix oracle-index
journalctl --user -u strixite -f
journalctl --user -u oracle-web -f
```

## Phase 8 — LAN exposure

**strixite (`:5300`): LAN-reachable by default on this host (owner decision
2026-12-29).** The shipped `strixite.container` has `PublishPort=0.0.0.0:5300:5300`
and strixite runs with `--host 0.0.0.0`, so it listens on both loopback and the
host's LAN IP. On hosts with ufw active (`DEFAULT_INPUT_POLICY="DROP"`, e.g. this
Omarchy install), allow port 5300 from the LAN subnet only (substitute your subnet
if not `192.168.1.0/24`):

```bash
sudo ufw allow from 192.168.1.0/24 to any port 5300 proto tcp comment "strixite LAN LLM"
```

Test from another machine on the LAN:

```bash
curl http://<linux-host-ip>:5300/v1/models
```

There is **no API key** on strixite's OpenAI API: any device on that subnet can
use the model, and it has **1 slot** (`--total-slots 1`) — LAN clients share/queue
with the Oracle's own local requests. strixite's RAM margin protection applies to
all clients equally (under low `MemAvailable` it refuses K/V growth).

To lock strixite back to loopback-only: edit `~/.config/containers/systemd/strixite.container`
to `PublishPort=127.0.0.1:5300:5300`, run `systemctl --user daemon-reload && systemctl --user restart strixite.service`,
and remove the ufw rule (`sudo ufw delete allow from 192.168.1.0/24 to any port 5300 proto tcp`).

If you serve through Lemonade fallback instead (5c): allow `13305` from the LAN
subnet only (`sudo ufw allow from 192.168.1.0/24 to any port 13305 proto tcp`).

The Oracle UI (8090), Open WebUI (8095), kiwix (8085) and embedder (8091) remain
bound to `127.0.0.1` and are reached locally or through an SSH tunnel.

## Phase 9 — verify the restore

Run the doctor first; it checks the paths, DB, reference, disk, services, model
list and ports:

```bash
"$ORACLE_HOME/repo/scripts/doctor.sh" --strict
```

Then the project gates:

```bash
cd "$ORACLE_HOME/repo"
"$ORACLE_HOME/venv/bin/python" -m oracle.battery          # CORE 18/18
"$ORACLE_HOME/venv/bin/python" -m oracle.refcheck         # 0 CHANGED; 403s expected
```

The deep LLM gate runs the served model through the multi-turn scenarios:

```bash
"$ORACLE_HOME/venv/bin/python" -m oracle.battery --llm --all
```

As of 2026-12-29 the 5-bit strixite default passes CORE 18/18 and `--llm --all`
(30/30 entries pass, including both expected-fail entries; 0 failed), run on
strixite with `ORACLE_LLM_BACKEND=openai ORACLE_LLM_URL=http://127.0.0.1:5300/v1`.
That clears the repo's Qwen4 battery gate. Re-run it after any model change
(weights, quantisation, abliteration): keyword checks only catch what they assert.

Smoke the UI and a cited answer:

```bash
scripts/ask.sh "how many drops of bleach per gallon of water to sanitize it?"
curl -s http://127.0.0.1:8090/api/llm-stats | jq
```

## Phase 10 — power and hardware

Keep the model online while plugged in, as on Windows:

```bash
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

For the lid, set `HandleLidSwitchExternalPower=ignore` in
`/etc/systemd/logind.conf` and restart `systemd-logind` (this ends the graphical
session; do it deliberately). Battery behaviour is left as-is.

Check the UMA/VRAM split after a BIOS change:

```bash
vulkaninfo --summary | grep -i memory
# with ROCm installed:
rocminfo | grep -i "size"
```

The baseline is ~48.9 GB dedicated VRAM and ~15.6 GB system RAM. If the BIOS
resets, re-set the GPU memory to ~48 GB. The 64 GB Windows pagefile is not
needed on Linux.

## Troubleshooting

| Symptom | Check |
|---|---|
| `strixite` exits with status 4 | Startup memory check refused — weights + KV don't fit. Free RAM, then `systemctl --user restart strixite`; `--low-memory adapt` lowers the allocation floor automatically. Check `journalctl --user -u strixite`. |
| oracle-web answers show the model offline | The `oracle-web.service.d/strixite.conf` drop-in is missing, or strixite is down: `curl -s http://127.0.0.1:5300/health`, then `systemctl --user restart oracle-web`. |
| `lemond` sees no models / model load fails with a path error | `ProtectHome=yes`; `models_dir` must be `/srv/lemonade/models` or a drop-in `BindReadOnlyPaths=`. Check `journalctl -u lemond`. |
| 13305 returns 401 | An `ORACLE_LLM_KEY`/`LEMONADE_API_KEY` or `local/lemonade_api_key.txt` is set; remove it or send the header. |
| 8091 down / indexer idle | Set `ORACLE_LLAMA_SERVER` or install llama.cpp under `$ORACLE_HOME/tools/llama.cpp`; read `logs/embed-server.log`; the GGUF downloads to `models/embed/` on first use. |
| Qwen4 load fails | Needs Lemonade 2026.50.5+ and llama.cpp with `qwen4exp`; use `--reasoning off`; on Vulkan do not `-ot` the PLE; on ROCm use `-ot per_layer_token_embd=ROCm0`. |
| Model answers are empty | Qwen4 is thinking and the output budget ran out; set `--reasoning off` (or a larger `max_tokens`). |
| Index looks empty after copying | Copy `index/oracle.db` and `index/vectors/` with the indexer stopped; run with `--reindex`/`-r` and check `scripts/index.sh -s`. |
| `scripts/doctor.sh` fails on ports | Start strixite (and `lemond` on the fallback path) and the user units first; the doctor is a post-start check. |
| Disk below 100 GB | The project's hard floor; delete old models/logs or expand the disk before continuing. |

## Appendix — exact values

### Qwen4 pull body

See Phase 5d. The repo is
`OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF`, main `Q4_K_M` (33.5 GB) and
`mmproj-Qwen4-35B-A3B-Uncensored-BF16.gguf` (0.84 GB).

### Recipe options after restore

`/var/lib/lemonade/recipe_options.json` (system service) or
`~/.config/lemonade/recipe_options.json` (user install):

```json
{
  "Qwen3.6-35B-A3B-GGUF": {
    "ctx_size": 262144,
    "llamacpp_backend": "vulkan"
  },
  "user.Qwen4-35B-A3B-Uncensored": {
    "ctx_size": 16384,
    "llamacpp_backend": "rocm",
    "llamacpp_args": "--reasoning off --parallel 1 -ot per_layer_token_embd=ROCm0"
  }
}
```

Do not copy the Windows `builtin.`/`extra.` entries for deleted models.

### Systemd unit list

| Unit | Port | What it runs |
|---|---|---|
| `strixite.service` (Quadlet) | 5300 | strixite container — Qwen4-35B-A3B-Uncensored, 5-bit |
| `strixite-autostart.service` | — | pulls Quadlet `strixite.service` into login autostart |
| `oracle-web.service` | 8090 | `oracle.web` |
| `oracle-openwebui.service` | 8095 | `scripts/openwebui.sh` |
| `oracle-kiwix.service` | 8085 | `scripts/kiwixd.sh` watchdog |
| `oracle-maps.service` | 8096 | `pmtiles serve` (optional; US basemap tiles from `$ORACLE_HOME/maps/`) |
| `valhalla.service` (Quadlet) | 8002 | Valhalla routing engine (optional; US OSM tiles) |
| `valhalla-autostart.service` | — | pulls the Quadlet `valhalla.service` into login autostart |
| `oracle-index.service` | 8091 + indexer | `scripts/index.sh -w 10` |
| `lemond.service` (system, legacy fallback — retired on the live host) | 13305 | Lemonade |

### Restore checklist

- [ ] Linux installed; `vulkaninfo`/`clinfo` see gfx1151
- [ ] `ORACLE_HOME` exported; repo cloned; `bootstrap.sh` run
- [ ] small state archive restored (or accepted as unnecessary)
- [ ] venv created and `requirements.txt` installed
- [ ] standalone `llama-server` under `tools/llama.cpp` (or `ORACLE_LLAMA_SERVER`)
- [ ] strixite weights converted (`strixw`) and under `$ORACLE_HOME/models/strix-infer`
- [ ] strixite Quadlet + autostart installed; `127.0.0.1:5300/health` OK
- [ ] oracle-web pointed at strixite (`oracle-web.service.d/strixite.conf`)
- [ ] (optional legacy) Lemonade 2026.50.5+ installed, `lemond` up, models in `/srv/lemonade/models`
- [ ] (optional legacy) Qwen3.6 pulled; health/models OK
- [ ] reference re-indexed; corpus/index running
- [ ] user units + strixite autostart enabled + linger
- [ ] (fallback path) firewall allows 13305 only from the LAN subnet
- [ ] `scripts/doctor.sh --strict` passes
- [ ] CORE battery 18/18; refcheck 0 CHANGED
- [ ] Qwen4 deep gate (`battery --llm --all`) run and recorded
- [ ] sleep masked; UMA/VRAM confirmed
