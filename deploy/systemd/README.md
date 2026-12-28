# systemd user units

These are **user** units (not system units). `%h` expands to the login user's
home directory, so they assume `ORACLE_HOME=$HOME/oracle`. If your `ORACLE_HOME`
is `/srv/oracle` or another path, edit `Environment=ORACLE_HOME=` and the
`ExecStart=` paths in each unit before installing.

| Unit | Port | Process |
|---|---|---|
| `oracle-web.service` | 8090 | `scripts/webd.sh` (waits for the index, then `python -m oracle.web`) |
| `oracle-openwebui.service` | 8095 | `scripts/openwebui.sh` |
| `oracle-kiwix.service` | 8085 | `scripts/kiwixd.sh` watchdog |
| `oracle-index.service` | 8091 + indexer | `scripts/index.sh -w 10` |

## Install

```bash
mkdir -p ~/.config/systemd/user
cp "$ORACLE_HOME/repo/deploy/systemd/"*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now oracle-index.service oracle-kiwix.service \
  oracle-web.service oracle-openwebui.service
sudo loginctl enable-linger "$USER"
```

`enable-linger` is what makes the user units start at boot without an interactive
login. Without it, they start when you log in.

## Logs and status

```bash
systemctl --user --no-pager --lines=0 status oracle-web oracle-openwebui oracle-kiwix oracle-index
journalctl --user -u oracle-web -f
journalctl --user -u oracle-index -f
```

## Lemonade is separate

Lemonade's `.deb`/`.rpm` installs a **system** service (`lemond`), not a user
unit:

```bash
sudo systemctl enable --now lemond
sudo systemctl status lemond
```

The Oracle web UI starts fine before Lemonade; the stats strip and answers show
offline until `lemond` is up.

## Why no `After=network-online.target`

These are user units, and `network-online.target` belongs to the system manager.
The services tolerate an early start (HTTP calls fail and retry) and
`Restart=always`/`on-failure` covers transient failures. If you need strict
network ordering, add a system-level dependency or a small `ExecStartPre` probe.
