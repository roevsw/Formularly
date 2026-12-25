# Security review: local handoff API

This review covers `equation_editor/handoff.py`, the `open` dispatcher, the
browser client `app/js/handoff-client.js`, the add-in helper
`office/shared/handoff-link.js` and the server integration in
`equation_editor/server.py`.

## Assets and trust boundaries

- **The local server** listens on a loopback address and serves the editor,
  the export/API endpoints and the handoff API on one port.
- **The bearer token** authorises creating open requests. It is generated per
  server launch with `secrets.token_urlsafe(32)` (256 bits) and stored with
  the instance state file.
- **Local documents** are read only after validation and are handed to the
  app; the server does not expose arbitrary path reads over HTTP.
- **Trusted:** processes running as the same operating-system user. They can
  already read the user's files and the state file.
- **Untrusted:** web pages open in the user's browser (including pages that
  try to reach loopback ports), other local users on a shared machine, and
  documents or addresses passed from outside.

## Controls

### Network exposure

- The handoff API is disabled unless the server is bound to a loopback
  address. When the server is started with `--host` bound to the wildcard address or
  another non-loopback address, every handoff endpoint returns `403 non_loopback_bind`.
- Loopback binding is recorded at server creation (`attach_handoff`), so the
  check cannot be influenced by a request header.

### Host header (DNS rebinding)

- Every handoff request must carry a `Host` header whose host is
  `127.0.0.1`, `localhost` or `::1` and whose port equals the bound port.
  Anything else returns `403 host_not_allowed`. This blocks a page served
  from a hostile DNS name that resolves to `127.0.0.1`.

### Authentication for mutations

- `POST /api/handoff/open` requires `Authorization: Bearer <token>`.
  Comparison uses `hmac.compare_digest`. Missing, malformed or wrong tokens
  return `401 authentication_failed` with a `WWW-Authenticate` header.
- Tokens are rejected in the query string (`400 token_in_url`), so tokens
  never appear in addresses, browser history, referrers or server logs.
- `GET /api/handoff/session` returns the token only to same-origin pages and
  local clients (see below). No response carries CORS headers, so a
  cross-origin page cannot read the token or any other response.
- The server never logs handoff request headers or bodies; the existing
  request log prints method, path and status only.

### Browser-origin checks

- Requests with an `Origin` header must match the server's own origin
  (`http(s)://127.0.0.1:<port>`, `localhost` or `[::1]`). `Origin: null` and
  foreign origins return `403 forbidden_origin`.
- When `Origin` is absent, `Referer` is checked the same way.
- `Sec-Fetch-Site`, when present, must be `same-origin` or `none`;
  `cross-site` and `same-site` are rejected. `same-site` is rejected because
  another port on `localhost` is a different origin.
- `POST` bodies must be `application/json`; HTML form posts, `text/plain`
  and `application/x-www-form-urlencoded` return `415`. Combined with the
  bearer header this forces any browser attempt through a CORS preflight,
  which the server does not grant. `OPTIONS` is not answered with CORS
  headers.
- The event stream and document endpoints require the same Host/origin
  checks. Without CORS headers, a cross-origin `EventSource` or `fetch`
  cannot read the response; the `Sec-Fetch-Site` check rejects the request
  before it reaches the stream.

### Request integrity and replay

- Each open request carries a 32-character lower-case hexadecimal
  `request_id` and an `issued_at` Unix timestamp. Timestamps more than 300
  seconds away from the server clock are rejected (`400 request_expired`).
- A request id is recorded in a replay table for 900 seconds and rejected
  with `409 replayed_request` if reused, including after the pending record
  is acknowledged or expires. Concurrent submissions of the same id are
  serialised by the registry lock: exactly one succeeds.
- Unknown JSON fields are rejected, so a caller cannot smuggle options the
  server does not validate.

### Document path validation

- The path must be absolute (relative paths are only accepted from the
  dispatcher's command line), contain no control characters, and resolve to
  an existing regular file (symlinks are resolved first).
- The resolved file's extension must be one of `.eqe`, `.json`, `.tex`,
  `.latex`, `.txt`, `.mml`, `.xml`. A symlink with an allowed name pointing
  at another file type is rejected based on the resolved target.
- Files larger than 5 MiB are rejected, and the file must decode as UTF-8
  (a leading byte-order mark is stripped).
- Resolved paths inside the runtime state directory are rejected
  (`403 forbidden_path`), so `instance.json` and the server log can never be
  opened as documents.
- The document is read and hashed once at submission. HTTP readers fetch it
  by request id (128-bit random, single registered record), never by path, so
  the document endpoint cannot be used to read arbitrary files.

### Event delivery

- Panel requests go to exactly one connected window: the subscriber with the
  most recent activity report, skipping closed streams. Window requests do
  not broadcast; the caller opens the returned `window_url`.
- Subscriber queues are bounded (64 events); a slow reader loses the oldest
  event rather than blocking the server. Pending requests are capped at 32
  records and 32 MiB in total (`429 too_many_requests`), and expire after
  600 seconds.
- Streams send keepalive comments; writes after disconnect clean up the
  subscriber in a `finally` block.

### State file and runtime directory

- The runtime directory is created with mode `0700` and verified to be owned
  by the current user and inaccessible to others (POSIX). A symlinked
  runtime directory is refused.
- The state file is written atomically (temporary file in the same
  directory, `0600`, `fsync`, `os.replace`). Readers reject files that are
  owned by another user or have group/other permission bits (POSIX).
- The state file stores the port, pid, scheme, version, instance id and
  token. The token is compared on shutdown so one instance never deletes a
  newer instance's state.
- `FORMULARLY_RUNTIME_DIR` lets installers and tests place the directory
  elsewhere; it must still pass the same access and permission checks.

### Input limits

- Addresses are limited to 8 KiB, paths to 4096 characters, titles to 200
  characters, origin labels to 40 characters matching
  `[A-Za-z0-9_.-]+`, request bodies to 64 KiB, documents to 5 MiB, and the
  JSON reader requires a valid `Content-Length`.
- Error responses use stable codes and do not echo file contents.

## Attack walkthrough

| Scenario | Result |
|---|---|
| Hostile page posts a form to `http://127.0.0.1:<port>/api/handoff/open` | No bearer token → `401`; form content type → would be `415`; no CORS headers so the response is unreadable. |
| Hostile page uses `fetch` with a guessed token | Preflight `OPTIONS` is not granted; `Sec-Fetch-Site: cross-site` → `403 forbidden_origin`. |
| Hostile page reads the event stream | `Sec-Fetch-Site: cross-site` → `403`; without CORS headers the response cannot be read even if accepted. |
| DNS rebinding to `127.0.0.1` | `Host` is the hostile name → `403 host_not_allowed`. |
| Replaying a captured request body | Second use of the request id → `409 replayed_request`; stale timestamps → `400 request_expired`. |
| Reading `/etc/passwd` through the document endpoint | No request id exists for it; ids are 128-bit random and only created after token-authenticated path validation. |
| Path traversal in the id (`..%2f..%2fetc`) | Id must match `^[0-9a-f]{32}$` → `400 invalid_request_id`. |
| Symlink with `.eqe` name to another file type | Validation uses the resolved path → `415 unsupported_file_type`. |
| Opening the instance state file as a document | Resolved path is inside the runtime directory → `403 forbidden_path`. |
| Another local user on a shared machine | Runtime directory and state file are private to the user; on POSIX group/other access is rejected; the bearer token is required. |
| Non-loopback listener (wildcard `--host` address) | Handoff endpoints return `403 non_loopback_bind`. |
| Oversized body or flood of requests | `413 request_too_large`; pending registry caps return `429 too_many_requests`; file caps return `413 file_too_large`. |

## Residual risks and notes

- **Same-user processes are trusted.** Any program running as the same user
  can read the state file and call the API, exactly as it could read the
  user's documents directly. The token protects against other users and
  against web content, not against local malware.
- **Windows ACLs.** The state file relies on the per-user `%LOCALAPPDATA%`
  directory; Python's `chmod` does not set ACLs on Windows. Installers can
  tighten the directory with `icacls %LOCALAPPDATA%\Formularly\runtime /inheritance:r /grant:r "%USERNAME%":F`
  if the profile is shared. The non-loopback and Host checks still apply.
- **HTTP on loopback.** Plain HTTP is used for the local API. The token and
  document text stay on the loopback interface; local packet capture requires
  elevated privileges. When the server runs with `--https`, the dispatcher
  uses an unverified TLS context for loopback only, because the development
  certificate is self-signed.
- **Window focus.** Browsers may refuse to raise a background window; the
  document is loaded in the targeted window regardless. The desktop wrapper
  can focus its own window directly.
- **Replay cache lifetime.** The replay table is in memory and bounded by
  time; a request id may be reused after 900 seconds if its timestamp is
  still inside the 300-second window, which it is not in practice.
- **Port probing.** A web page can still attempt requests to loopback ports
  and observe timing, as with any local server. Responses are unreadable
  cross-origin and the handoff API rejects them; the existing app endpoints
  keep their previous behaviour.
- **Pending requests.** A queued document stays in server memory until it is
  acknowledged or expires (600 seconds), at most 32 MiB in total.
