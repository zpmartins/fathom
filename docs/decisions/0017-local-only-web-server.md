# ADR-0017: The web server answers only the computer Fathom runs on

- **Status:** Accepted
- **Date:** 2026-12-18
- **Amends:** [ADR-0013](0013-web-ui-inside-serve.md) (the web UI inside `fathom serve`)

## Context
Fathom is a local application: it runs on the owner's laptop, next to their notes, keys and git history. The web server inside `fathom serve` listened on `127.0.0.1` by default, but `--host` and `web.host` accepted any address, and 0.1.0 documented reaching it from a phone over Tailscale, with an offline capture outbox in the browser (F-036). That opens a personal application to other devices. The service should accept requests only from the computer where Fathom itself runs. Capture away from the desk moves to email (F-037).

A listen address alone is not enough. A web page on another site can point a name of its own at `127.0.0.1` (DNS rebinding) and read a local server through the visitor's browser; the token stops it from using the API, but the server should not answer that name at all.

## Decision
1. **Two checks before any route**, on every HTTP and WebSocket request, the MCP endpoint `/mcp` included (`fathom.web.local_only.LocalOnly`, the outermost middleware):
   - the caller's address must be loopback (`127.0.0.0/8`, `::1`, or IPv4 loopback mapped into IPv6);
   - the `Host` header must be `localhost`, `127.0.0.1` or `[::1]`, with any port, and there must be exactly one.
   Anything else gets `403` with a one-line reason, even with the right token.
2. **`fathom serve` listens on loopback only.** `--host` and `web.host` accept `127.0.0.1`, `localhost` or `::1`; anything else stops `serve` with an error, `fathom service install` refuses it, and the setup check fails it.
3. **Docker is the one exception for the listen address.** Inside the image (`FATHOM_CONTAINER=1`, set by the Dockerfile) `serve` may listen on `0.0.0.0`, because Docker's port proxy is the caller there; `compose.yaml` publishes the port on the host's `127.0.0.1` only. In the container only the `Host` check runs.
4. **No phone access.** The Tailscale how-to, the offline outbox and the caching service worker are removed. `/sw.js` stays as a worker that deletes what 0.1.0's worker kept and unregisters itself, and the app unregisters any worker it finds, so a browser that installed 0.1.0 loads straight from Fathom again.

## Alternatives considered
- **Keep phone access over a private network (Tailscale).** Useful away from the desk, but it opens the laptop's Fathom to another device and needs the owner to run and secure a network. Rejected.
- **Only bind to 127.0.0.1.** Already the default, but a changed `web.host` or `--host` would open Fathom to the network, and binding does nothing against DNS rebinding.
- **An allow list of client addresses in `config.yaml`.** More flexible, but it brings phone and remote access back through configuration. Rejected.

## Consequences
- Another device can no longer reach Fathom, by design. Capture away from the desk goes through email ([F-037](../features/F-037-mail-capture.md)).
- A reverse proxy or tunnel in front of Fathom (for example `tailscale serve`) now gets `403`: its requests carry another `Host`.
- Tests call the app as a local browser (`TestClient` with `127.0.0.1` as client and host, set in `tests/conftest.py`).
- Upgrading: a `web.host` other than loopback must be changed to `127.0.0.1`; `fathom doctor` says so.
