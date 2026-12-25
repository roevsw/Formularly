# Local equation library format

The library stores Formularly equation objects in a directory so documents,
panels and batch tools can refer to an equation by id and share revisions
instead of copying snapshots around. The format is designed for plain file
systems, atomic replacement and offline use.

## Directory layout

```text
<root>/
  library.json                     format marker: format, created, generator
  .lock                            short-lived mutation lock
  equations/
    <id>/
      meta.json                    current snapshot (replaced atomically)
      revs/
        000001.json                immutable revision snapshots
        000002.json
  leases/
    <id>.json                      active edit lease
  blobs/
    sha256/
      <hex[:2]>/<hex>.json         content-addressed canonical snapshot
  trash/
    <id>-r<rev>-<stamp>-<token>/   deleted equation directories
  cache/
    previews/
      <key[:2]>/<key>.<fmt>        rendered preview files
```

Ids match `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` and may not contain `..`.
Generated ids use `eq_` followed by 12 Crockford base32 characters, matching
`eqbridge.model.new_equation_id`.

`library.json`:

```json
{
  "format": "formularly.library/1",
  "created": "2026-01-01T00:00:00Z",
  "generator": "eq_library"
}
```

## Snapshot

A snapshot is a UTF-8 JSON object written with sorted keys and compact
separators. Every file ends with a newline.

```json
{
  "format": "formularly.library.equation/1",
  "id": "eq_a01b2c3d4e5f",
  "rev": 2,
  "kind": "display",
  "ast": {"version": 1, "type": "math", "children": [{"type": "char", "value": "x"}]},
  "latex": "x^2",
  "style": {},
  "numbering": null,
  "source": "editor",
  "title": "Square",
  "category": "Algebra",
  "description": "A squared variable",
  "tags": ["Algebra"],
  "semantic_hash": "sha256:...",
  "format_hash": "sha256:...",
  "content_hash": "sha256:...",
  "created": "2026-01-01T00:00:00Z",
  "updated": "2026-01-01T00:00:00Z",
  "anchor": {},
  "assets": {},
  "extra": {},
  "snapshot_hash": "sha256:..."
}
```

Rules:

- `kind` is `display` or `inline`.
- At least one of `ast` (a non-empty object) or a non-blank `latex` string is
  required.
- `style`, `anchor`, `assets` and `extra` are JSON objects; `numbering` is an
  object or `null`; `tags` is a list of strings with empty values dropped and
  duplicates removed.
- Unknown top-level keys are preserved under `extra.unmapped` so records
  written by a newer component survive a save/reopen cycle.
- `rev` starts at 1 and increases by 1 for every changed snapshot. `created`
  is kept across updates; `updated` changes on each new revision.
- Timestamps are RFC 3339 UTC with second precision (`2026-01-01T00:00:00Z`).

The first fifteen fields use the names of `eqbridge.model.EquationRecord`
(`id, kind, ast, latex, style, numbering, rev, source, semantic_hash,
format_hash, created, updated, anchor, assets, extra`).
`to_equation_record(snapshot)` projects a snapshot back onto that field set.

## Canonical JSON and hashes

Canonical JSON is `json.dumps(value, ensure_ascii=False, sort_keys=True,
separators=(",", ":"), allow_nan=False)` encoded as UTF-8. This matches
`app/js/core/ast.js` (`canonicalJson`). `NaN` and infinities are rejected.

| Field | Input | Meaning |
|---|---|---|
| `semantic_hash` | `ast`, or `{"latex": latex}` when `ast` is empty | Mathematical content identity |
| `format_hash` | `{ast, kind, latex, numbering, style}` | Everything that affects rendering |
| `content_hash` | same input as `format_hash` | Preview cache key component |
| `snapshot_hash` | snapshot without `rev`, `created`, `updated`, `etag` and hash fields | Whole-record identity |

All digests are `"sha256:" + sha256(canonical UTF-8 bytes)`.

The ETag of a snapshot is the strong value
`"<rev>-<first 16 hex characters of snapshot_hash>"`, for example
`"2-1f0c9a8b7d6e5f40"`. `If-Match` and `If-None-Match` accept the exact value,
a `W/` prefix, `*`, and comma separated lists.

## Content-addressed snapshots

Each new revision writes the same canonical snapshot JSON to
`blobs/sha256/<first two hex characters of snapshot_hash>/<snapshot_hash hex>.json`
in addition to `equations/<id>/revs/NNNNNN.json`. The blob key is the
`snapshot_hash` digest over the canonical snapshot (excluding revision,
timestamps and hash fields), so identical snapshot content is written once.
`get_blob(digest)` returns the bytes or `None`; `GET /api/library/blobs/<digest>`
serves them as `application/json` with an ETag of the hex digest. `verify`
reports a missing or mismatched blob for any revision.

## References and integrity

`reference_for(snapshot)` returns a compact object for a document or panel:

```json
{
  "id": "eq_a01b2c3d4e5f",
  "rev": 2,
  "etag": "2-1f0c9a8b7d6e5f40",
  "content_hash": "sha256:...",
  "semantic_hash": "sha256:...",
  "format_hash": "sha256:..."
}
```

`EquationLibrary.resolve(reference)` accepts that object (or a plain id) and
loads the named revision. When `etag` or `content_hash` is present and does
not match the loaded snapshot, it raises `PreconditionFailed` with
`current_etag`. A reference that pins `rev` continues to resolve that
immutable revision after newer saves.

`verify_snapshot(snapshot)` and `EquationLibrary.verify(id=None)` recompute
`semantic_hash`, `format_hash`, `content_hash` and `snapshot_hash` and report
every mismatch, including revision files whose header id or revision does not
match their file name.

## Revisions

- `revs/NNNNNN.json` is written before `meta.json`. Revision files are never
  edited or removed.
- A save whose `snapshot_hash` equals the current snapshot returns the current
  snapshot without creating a revision.
- A revision file with a number above `meta.json`'s `rev` is an interrupted
  write and is ignored by `get(id, rev=N)` and `history(id)`.
- `restore(id, rev)` copies the historical snapshot into a new revision number
  with the current `created` timestamp and a fresh `updated`.
- `delete(id)` moves the equation directory to
  `trash/<id>-r<rev>-<stamp>-<token>/`; the id becomes free and can be created
  again from revision 1.

## Leases

`leases/<id>.json`:

```json
{
  "id": "eq_a01b2c3d4e5f",
  "owner": "desk",
  "token": "random-url-safe-token",
  "acquired_at": 1800000000.0,
  "expires_at": 1800000300.0,
  "ttl": 300.0
}
```

While `expires_at` is in the future, `PUT`, `DELETE` and `restore` require the
matching token. A second acquisition by another client is refused with `423`.
Acquiring again as the same client rotates the token. Expired lease files are
removed on the next read. `ttl` is limited to 0–86400 seconds.

## Preview cache

Cache keys are `sha256(canonical_json({content_hash, fmt, params}))`, written
as `cache/previews/<key[:2]>/<key>.<fmt>`. `fmt` is 1–8 lowercase letters or
digits. Reading an entry updates its modification time; pruning removes the
least recently read entries beyond `max_bytes`, or entries older than
`max_age` seconds. Known formats map to `image/svg+xml`, `image/png`,
`image/jpeg`, `image/gif`, `image/webp` and `application/pdf`; anything else
is served as `application/octet-stream`.

## HTTP responses

| Status | Code | When |
|---|---|---|
| 200 | — | Read, update, restore, history, lease or cache success |
| 201 | — | Equation or preview created; includes `ETag` and `Location` where applicable |
| 304 | — | `If-None-Match` matched the current ETag |
| 400 | `invalid_id`, `invalid_equation`, `invalid_query`, `invalid_json` | Malformed request |
| 404 | `not_found`, `revision_not_found` | Missing equation, revision, preview or route |
| 405 | `method_not_allowed` | Unsupported method for a known route |
| 409 | `conflict`, `lease_invalid` | Duplicate id or mismatch of the lease token or owner field |
| 412 | `precondition_failed` | Stale `If-Match`; response includes `current_etag` |
| 423 | `lease_held` | Active lease held by another client |
| 428 | `precondition_required` | Update or delete without `If-Match`; includes `current_etag` |

## Command line

`python -m eq_library --library-dir DIR <command>` (or `python -m
equation_editor library --library-dir DIR <command>` after the integration
patch). Commands print JSON on stdout; failures print `{"ok": false, "error":
..., "code": ...}` on stderr and exit with status 1.

Commands: `init`, `list`, `show`, `search`, `create`, `put`, `delete`,
`history`, `verify`, `resolve`, `restore`, `lease-acquire`, `lease-status`,
`lease-renew`, `lease-release`, `import-json`, `export-json`, `categories`,
`tags`, `stats`, `cache-stats`, `cache-prune`, `serve`.
