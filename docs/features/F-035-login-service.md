# F-035: Login service

| | |
|---|---|
| **Status** | Shipped (live check open: the owner installs it on the Mac) |
| **Phase** | 4 (real use) |
| **Depends on** | F-015, F-011, F-033 |
| **Decisions** | None |

## Summary
`fathom service install` runs `fathom serve` (the routines and the web UI) at every login and restarts it if it crashes, so Fathom is up without a terminal left open. On macOS it is a launchd agent; on Linux a systemd user unit.

## Why
Until now Fathom ran only while `uv run fathom serve` stayed open in a terminal: closing it, a restart or a crash stopped the morning routines and the web UI on the phone. It should run as a service.

## Behaviour

```mermaid
flowchart LR
  A["fathom service install"] --> B["writes the service file<br/>(launchd plist or systemd unit)"]
  B --> C["starts it now"]
  L["you log in"] --> D["fathom serve<br/>routines + web UI"]
  C --> D
  D -- "crash" --> E["started again<br/>after 30 s"] --> D
  D -- "output" --> F["&lt;home&gt;/logs/serve.log"]
```

| Command | What it does |
|---|---|
| `fathom service install [--dummy] [--print]` | Writes the service file and starts it. `--print` shows the file and changes nothing; `--dummy` runs it in [dummy mode](F-034-dummy-mode.md). Running it again replaces the old one. |
| `fathom service status` | installed? running? (exit 1 when not running) |
| `fathom service logs [-n 40]` | the end of `<home>/logs/serve.log` |
| `fathom service restart` | after changing `config.yaml` or pulling a new version |
| `fathom service uninstall` | stops it and removes the file |

- **macOS:** `~/Library/LaunchAgents/com.fathom.serve.plist`, loaded with `launchctl bootstrap gui/<uid>`. `RunAtLoad`, `KeepAlive` on a crash only (a clean stop stays stopped), `ThrottleInterval` 30 s so a config error does not restart it in a tight loop.
- **Linux:** `~/.config/systemd/user/fathom.service`, `systemctl --user enable --now`, `Restart=on-failure`.
- **What it runs:** this same Python, `python -m fathom serve --host <web.host> --port <web.port>`, so neither `uv` nor `fathom` needs to be on the PATH.
- **Environment:** the installing shell's `PATH` (launchd starts agents with a bare PATH, and MCP servers need `npx`, `uvx` or `docker` from Homebrew), `FATHOM_HOME`, `LANG` and `TZ`. **No key goes in the service file:** `fathom serve` reads keys from `<home>/.env` as always.
- **Setup check:** a **Login service** line (not installed / running / installed but not running, with the fix).
- The service and a `fathom serve` started by hand use the same port: stop one.

## Out of scope
Windows; running as a system (root) service; log rotation (the log grows; delete it while the service is stopped).

## Tests
`tests/test_service.py`: plist and unit contents (arguments, PATH kept, keys left out, quoting), install, refusal, status, uninstall, the CLI, the setup-check line. `launchctl` and `systemctl` are replaced by a fake; the owner runs the real install.
