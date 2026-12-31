# systemd user units

These are **user** units (not system units). `%h` expands to the login user's
home directory, so they assume `ORACLE_HOME=$HOME/oracle`. If your `ORACLE_HOME`
is `/srv/oracle` or another path, edit `Environment=ORACLE_HOME=` and the
`ExecStart=` / `Volume=` paths in each unit before installing.

| Unit | Port | Process |
|---|---|---|
| `strixite.container` (Quadlet) | 5300 | strixite inference server (Qwen4-35B-A3B-Uncensored, 5-bit) — generates `strixite.service` |
| `strixite-autostart.service` | — | pulls the Quadlet `strixite.service` into login autostart |
| `oracle-web.service` | 8090 | `scripts/webd.sh` (waits for the index, then `python -m oracle.web`) |
| `oracle-openwebui.service` | 8095 | `scripts/openwebui.sh` |
| `oracle-kiwix.service` | 8085 | `scripts/kiwixd.sh` watchdog |
| `oracle-maps.service` | 8096 | `pmtiles serve` tile server for `$ORACLE_HOME/maps/us.pmtiles` (binary in `$ORACLE_HOME/tools/`) |
| `valhalla.container` (Quadlet) | 8002 | Valhalla routing engine, US OSM tiles (`$ORACLE_HOME/maps/valhalla`) |
| `valhalla-autostart.service` | — | pulls the Quadlet `valhalla.service` into login autostart |
| `oracle-index.service` | 8091 + indexer | `scripts/index.sh -w 10` |

`oracle-web` (8090) also proxies the maps backends on the same origin: `/map`
serves a vendored MapLibre GL page (`oracle/static/map/`, no CDN at runtime),
`/map/tiles/{z}/{x}/{y}.mvt` forwards to `oracle-maps` and `POST /map/route`
to Valhalla; `ORACLE_MAPS_URL` / `ORACLE_VALHALLA_URL` relocate them.

## Install

The `oracle-*.service` units go in `~/.config/systemd/user/`. The strixite
inference server is a **Quadlet** container, which lives in a *different*
directory (`~/.config/containers/systemd/`), plus an autostart wrapper and an
`oracle-web` drop-in:

```bash
# Oracle user units
mkdir -p ~/.config/systemd/user
cp "$ORACLE_HOME/repo/deploy/systemd/"oracle-*.service ~/.config/systemd/user/

# oracle-web -> strixite wiring (ORACLE_LLM_URL / ORACLE_LLM_BACKEND / ORACLE_LLM_CTX)
mkdir -p ~/.config/systemd/user/oracle-web.service.d
cp "$ORACLE_HOME/repo/deploy/systemd/oracle-web.service.d/"*.conf \
   ~/.config/systemd/user/oracle-web.service.d/

# strixite inference server (Quadlet has its own directory)
mkdir -p ~/.config/containers/systemd
cp "$ORACLE_HOME/repo/deploy/systemd/strixite.container" ~/.config/containers/systemd/

# autostart wrapper (Quadlet's own [Install] does not fire on user systemd)
cp "$ORACLE_HOME/repo/deploy/systemd/strixite-autostart.service" ~/.config/systemd/user/
# valhalla routing engine (Quadlet + autostart wrapper)
cp "$ORACLE_HOME/repo/deploy/systemd/valhalla.container" ~/.config/containers/systemd/
cp "$ORACLE_HOME/repo/deploy/systemd/valhalla-autostart.service" ~/.config/systemd/user/

systemctl --user daemon-reload
systemctl --user enable --now strixite-autostart.service valhalla-autostart.service \
  oracle-index.service oracle-kiwix.service oracle-web.service oracle-openwebui.service
sudo loginctl enable-linger "$USER"
```

`enable-linger` is what makes the user units start at boot without an interactive
login. Without it, they start when you log in.

> `strixite.container` mounts `~/models/strix-infer` as `/models` and expects the
> converted weights there (`converted/Qwen4-35B-A3B-Uncensored.q5/weights.strixw`
> plus the `.ngram-s4` n-gram table). See [docs/HYDRATION.md](../../docs/HYDRATION.md)
> for where those come from. Adjust the `Volume=` host path if yours differs.

## Logs and status

```bash
systemctl --user --no-pager --lines=0 status \
  strixite oracle-web oracle-openwebui oracle-kiwix oracle-index
journalctl --user -u strixite -f
journalctl --user -u oracle-web -f
```

## Inference server: strixite

The live Linux host serves chat through **strixite**, a podman Quadlet container
(`strixite.container`) running Qwen4-35B-A3B-Uncensored (5-bit experts) on the
Strix Halo iGPU. It publishes an OpenAI-compatible API on `:5300`
(`/v1/models`, `/v1/chat/completions`, `/health`) on `0.0.0.0` (loopback **and**
LAN, owner-approved 2026-12-29). Local `oracle-web` is pointed at it by the
`oracle-web.service.d/strixite.conf` drop-in
(`ORACLE_LLM_BACKEND=openai`, `ORACLE_LLM_URL=http://127.0.0.1:5300/v1`).

Other machines on the LAN reach it at `http://<host-lan-ip>:5300/v1` (model ID
`qwen4-35b-a3b`). If host ufw is active (`DEFAULT_INPUT_POLICY="DROP"`), allow the
LAN subnet once (`sudo ufw allow from 192.168.1.0/24 to any port 5300 proto tcp`).
strixite's API has **no API key** and **1 shared slot** — LAN clients use the same
slot and RAM margin as local `oracle-web`. To make strixite loopback-only again:
change `PublishPort` in `strixite.container` back to `127.0.0.1:5300:5300`, run
`systemctl --user daemon-reload && systemctl --user restart strixite`, and delete
the ufw rule.

> **Running scripts by hand no longer needs env vars.** Since the 2026-12-31
> Lemonade retirement, `oracle/config.py` defaults to strixite
> (`ORACLE_LLM_URL=http://127.0.0.1:5300/v1`, OpenAI backend, 131072 ctx), so
> `scripts/battery.sh`, `scripts/ask.sh` and `python -m oracle.*` from a plain
> shell hit the right server out of the box. The `oracle-web` drop-in keeps the
> values explicit for the service. To point at a different backend:
>
> ```bash
> export ORACLE_LLM_BACKEND=openai ORACLE_LLM_URL=http://127.0.0.1:5300/v1 ORACLE_LLM_CTX=131072
> ```
>
> Also avoid running a full `--llm` battery alongside other heavy jobs (indexing,
> other large prompts): retrieval caches and answers can use several GB of RAM,
> and strixite refuses K/V growth rather than breach its prompt-cache RAM margin
> (`MemAvailable` below `--prompt-cache-ram-margin-gib`).

Quadlet's own `[Install]` does **not** auto-start on user systemd (the generator
symlink is evaluated after `default.target` has already started on boot), so
`strixite-autostart.service` is a real `Wants=` unit that pulls `strixite.service`
in reliably on every login.

> **Boot stall when `network-online.target` never activates (e.g. Omarchy default):**
> Quadlet adds `Wants=`/`After=` on `podman-user-wait-network-online.service` (a
> user unit shipped by podman that loops until system `network-online.target` is
> active). If `NetworkManager-wait-online.service` is disabled, that target never
> becomes active, so `strixite.service` waits the full **90 s timeout** before
> starting (and holds `default.target` with it). strixite binds loopback only and
> loads local weights — it does not need internet. Fix (user-level, reversible):
>
> ```bash
> systemctl --user mask podman-user-wait-network-online.service
> systemctl --user daemon-reload
> # revert: systemctl --user unmask podman-user-wait-network-online.service
> ```

**Lemonade is retired on this host (2026-12-31) and remains the Windows path.**
On Linux the stack was removed: `lemonade.service`/`lemonade-load.service`,
`~/.local/lemonade`, `~/.config/lemonade` (captured in
`$ORACLE_HOME/local/lemonade-config/`), `lemonade-load-qwen4`, the 34 GB
Q4_K_M GGUF (OS-drive `models-fallback/`) and the unreferenced mmproj. The
vulkan `llama-server` build the embedder ran from now lives in
`$ORACLE_HOME/tools/llama.cpp/` — `oracle/embed.py` finds it there first.
Reinstalls on Linux would use the package's **system** service (`lemond`):

```bash
sudo systemctl enable --now lemond
sudo systemctl status lemond
```

To bring Lemonade back on the Linux host: reinstall the package (plus the Q4_K_M
GGUF), then `ORACLE_LLM_BACKEND=lemonade ORACLE_LLM_URL=http://127.0.0.1:13305/api/v1`
(or swap the `oracle-web` drop-in back). The
Oracle web UI starts fine before either server is up; the stats strip and answers
just show offline until the inference server answers.

## Why no `After=network-online.target`

These are user units, and `network-online.target` belongs to the system manager.
The services tolerate an early start (HTTP calls fail and retry) and
`Restart=always`/`on-failure` covers transient failures. If you need strict
network ordering, add a system-level dependency or a small `ExecStartPre` probe.
