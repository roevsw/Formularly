# Release manifest format (`RELEASE.json`)

`scripts/formularly_release.py manifest DIR` writes `RELEASE.json` next to the
release files. The file is UTF-8 JSON with two-space indentation and a trailing
newline. File entries are sorted by their relative POSIX path so repeated runs
over the same directory produce the same order.

## Top-level object

| Field | Type | Meaning |
| --- | --- | --- |
| `schema` | string | Always `formularly-release-manifest/1` |
| `product` | string | Always `Formularly` |
| `version` | string | Product version, `0.4.1.0` unless overridden |
| `created` | string | UTC timestamp `YYYY-MM-DDTHH:MM:SSZ`; taken from `SOURCE_DATE_EPOCH` when set |
| `source` | object, optional | `commit`, `url` and `notes` when supplied on the command line |
| `checksum_files` | array | The checksum files found in the directory |
| `files` | array | Every release artifact except checksum files, the manifest and detached signatures |

## `files` entries

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | Relative path using `/` separators |
| `size` | integer | Size in bytes |
| `sha256` | string | Lower-case SHA-256 hex digest |
| `sha512` | string | Lower-case SHA-512 hex digest |
| `kind` | string | Classified artifact kind (table below) |
| `platform` | string, optional | `windows`, `macos` or `linux` when inferred from the name |
| `arch` | string, optional | `x64`, `x86`, `arm64`, `armv7` or `universal` when inferred |
| `inspection` | object | Embedded signature inspection (below) |
| `detached_signatures` | array, optional | Signature files found beside the artifact (`file`, `scheme`: `openpgp` or `minisign`) |

### Artifact kinds

| Kind | Recognised by |
| --- | --- |
| `windows-executable` | `.exe` |
| `windows-installer` | `.msi` |
| `windows-library` | `.dll` |
| `macos-disk-image` | `.dmg` |
| `macos-installer` | `.pkg` |
| `macos-app-bundle` | `.app` |
| `linux-appimage` | `.AppImage` |
| `linux-deb` | `.deb` |
| `linux-rpm` | `.rpm` |
| `python-wheel` | `.whl` |
| `source-archive` | `.tar.gz`, `.tgz`, `.tar.xz`, `.tar.bz2`, `.tar` |
| `zip-archive` | `.zip` |
| `libreoffice-extension` | `.oxt` |
| `other` | anything else |

### `inspection` object

Every entry has `format` and `size`. PE and Mach-O entries also carry `signed`,
which is the single value compared during manifest verification.

**PE (`"format": "pe"`)**

| Field | Meaning |
| --- | --- |
| `arch` | `x86`, `x64`, `arm64`, `armv7`, `arm`, `ia64` or `machine-0x...` |
| `signed` | `true` when at least one signature parses, digest matches and a signer certificate is present |
| `authenticode.present` | Whether a certificate table exists |
| `authenticode.offset`, `authenticode.size` | File offset and byte length of the certificate table |
| `authenticode.revision` | `2.0` for the current `WIN_CERTIFICATE` revision |
| `authenticode.digest_algorithm` | `sha256` (or the algorithm embedded in the signature) |
| `authenticode.digest_ok` | Whether the recomputed Authenticode file digest equals the embedded digest |
| `authenticode.signatures[]` | One entry per `WIN_CERTIFICATE`: `revision`, `certificate_type`, `size`, `signer_count`, `digest_algorithm`, `digest`, `file_digest`, `digest_ok`, `valid`, `certificates[]` |
| `authenticode.certificates[]` | Extracted certificates: `subject`, `issuer`, `serial`, `not_before`, `not_after`, `sha256` fingerprint |
| `authenticode.errors[]` | Structural problems such as truncated entries |

**Mach-O (`"format": "macho"`)**

| Field | Meaning |
| --- | --- |
| `arch` | `arm64`, `x64`, `x86`, `arm`, `ppc`, or `universal` |
| `architectures` | Architecture list (one entry for thin binaries) |
| `signed` | `true` when every slice carries an `LC_CODE_SIGNATURE` command with a valid superblob magic |
| `code_signature.offset`, `code_signature.size` | Location and size of the embedded signature |
| `code_signature.magic_ok` | Whether the superblob magic is `0xfade0cc0` |
| `slices[]` | Per-slice architecture, `signed` and `code_signature` details for universal binaries |

**Other formats**

`format` is one of `zip`, `gzip`, `xz`, `zstd`, `bzip2`, `ar`, `xar`, `dmg`,
`ole`, `tar`, `elf` or `other`. No embedded signature fields are present.

## `checksum_files` entries

| Field | Meaning |
| --- | --- |
| `name` | `SHA256SUMS` or `SHA512SUMS` |
| `algorithm` | `sha256` or `sha512` |
| `size`, `sha256`, `sha512` | Hashes of the checksum file itself |
| `detached_signatures` | Signature files found beside the checksum file |

## Example

```json
{
  "schema": "formularly-release-manifest/1",
  "product": "Formularly",
  "version": "0.4.1.0",
  "created": "2026-01-15T10:00:00Z",
  "source": {
    "commit": "0123456789abcdef0123456789abcdef01234567"
  },
  "files": [
    {
      "name": "Formularly-0.4.1.0-win-x64.exe",
      "size": 48261120,
      "sha256": "…64 hex characters…",
      "sha512": "…128 hex characters…",
      "kind": "windows-executable",
      "platform": "windows",
      "arch": "x64",
      "inspection": {
        "format": "pe",
        "arch": "x64",
        "signed": true,
        "size": 48261120,
        "authenticode": {
          "present": true,
          "revision": "2.0",
          "digest_algorithm": "sha256",
          "digest_ok": true,
          "signatures": [
            {
              "revision": "2.0",
              "digest_algorithm": "sha256",
              "digest_ok": true,
              "valid": true,
              "signer_count": 1,
              "certificates": [
                {
                  "subject": "CN=Example Publisher, O=Example Publisher",
                  "issuer": "CN=Example Publisher, O=Example Publisher",
                  "serial": "1A2B3C",
                  "not_before": "2026-01-01T00:00:00Z",
                  "not_after": "2027-01-01T00:00:00Z",
                  "sha256": "…64 hex characters…"
                }
              ]
            }
          ],
          "certificates": [],
          "errors": []
        }
      }
    }
  ],
  "checksum_files": [
    {
      "name": "SHA256SUMS",
      "algorithm": "sha256",
      "size": 421,
      "sha256": "…64 hex characters…",
      "sha512": "…128 hex characters…",
      "detached_signatures": [
        { "file": "SHA256SUMS.asc", "scheme": "openpgp" }
      ]
    }
  ]
}
```

## Verification behaviour

`formularly_release.py verify DIR` loads `RELEASE.json` when present and checks
that every listed file exists, has the recorded size and digests, and still has
the recorded embedded signature state. Files in the directory that are missing
from the manifest are reported unless `--allow-extra` is given. `--require-manifest`
turns a missing manifest into a failure instead of a warning.
