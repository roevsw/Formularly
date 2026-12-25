# Delivery archive

The delivery archive is the single zip handed to users and testers. It contains
one project folder, `Formularly/`, and the change notes for the release at the
archive root:

```
formularly-v0.4.1.0.zip
├── CHANGES-0.4.1.0.md
└── Formularly/
    ├── README.md
    ├── app/
    ├── native/
    └── ...
```

## What is packed

`scripts/build_delivery.mjs` walks the project tree and packs only known
top-level project entries. Left out:

- build output and installers (`dist/desktop`, `dist/release`, `dist/delivery`,
  `vendor/`, `build/`, `release/`);
- caches and installed packages (`node_modules`, `target`, `__pycache__`,
  `.pytest_cache`, `.venv`, `.mypy_cache`, `.ruff_cache`, `*.egg-info`);
- working folders and hidden tool directories (all dot-folders except
  `.github`);
- compiled and temporary files (`*.pyc`, `*.pyo`, `*.orig`, `*.rej`,
  `*.swp`, `*.tmp`, `*.bak`, `*.log`, `.DS_Store`, `Thumbs.db`, `.env`);
- the change notes at the project root, which are packed once at the archive
  root instead.

The rules live in `scripts/delivery_rules.mjs` and are shared by the builder,
the verifier and the tests. If a new top-level project folder is added, either
add it to `PROJECT_TOP_LEVEL` in that file or pass `--include-top <name>`.
Top-level entries that are not part of the project are listed on stderr and
left out.

## Determinism

Entries are sorted by their UTF-8 names, every entry carries the timestamp
1980-01-01 00:00:00 and a fixed Unix mode (`0755` for `.sh`/`.command` files
and files starting with `#!`, `0644` otherwise), and names are ASCII unless
they contain non-ASCII characters (then the UTF-8 flag is set). Running the
builder twice on the same tree produces identical archive bytes. Pass
`--store` to leave entries uncompressed; that makes the bytes independent of
the zlib version at the cost of archive size.

## Build

```bash
node scripts/build_delivery.mjs
node scripts/build_delivery.mjs --out release/formularly-v0.4.1.0.zip
node scripts/build_delivery.mjs --out build/delivery/test.zip --json build/delivery/summary.json
```

By default the archive is written to
`build/delivery/formularly-v<version>.zip`. The product version is read from
the project (`equation_editor/__init__.py`, `package.json`,
`desktop/package.json`, `native/crates/formularly-core/src/lib.rs`,
`Cargo.toml`) and checked for agreement; pass `--version x.y.z.w` to state it
explicitly and `--allow-version-mismatch` to build despite a disagreement.
`CHANGES-<version>.md` must exist at the project root (or be passed with
`--changelog`).

The builder prints the archive path, file and entry counts, sizes and the
SHA-256 digest of the finished archive.

## Verify

```bash
node scripts/verify_delivery.mjs --archive build/delivery/formularly-v0.4.1.0.zip
node scripts/verify_delivery.mjs --archive build/delivery/formularly-v0.4.1.0.zip --json build/delivery/verification.json
```

The verifier first checks the archive itself:

| Stage | What it checks |
|---|---|
| `archive.integrity` | ZIP structure, every CRC and size, entry count |
| `layout.root` | `Formularly/` project folder plus `CHANGES-<version>.md` at the root, nothing else |
| `layout.required` | required project files and documentation |
| `hygiene.structure` | no caches, build output, working folders or unknown top-level entries |
| `hygiene.case` | no case-insensitive name collisions |
| `permissions` | launchers and shebang scripts have executable mode bits |
| `encoding` | every text file decodes as UTF-8 |
| `paths.leaks` | no host-specific absolute paths in shipped text files |
| `changelog` | change notes present, items 1-41 answered, platforms mentioned |
| `manifests.version` | manifest versions agree with the archive version |

Then it extracts the archive to a fresh temporary directory and runs the
checks from that clean extraction:

| Stage | Command |
|---|---|
| `selftest` | `python3 -m equation_editor selftest`, or `formularly selftest` when the native CLI is built |
| `node.tests` | `node --test tests/js/*.test.mjs` (TAP summary parsed) |
| `acceptance.maths` | `node tests/acceptance/bin/run-acceptance.mjs --adapter tests/acceptance/js/formularly-adapter.mjs` |
| `acceptance.chemistry` | `tests/chemistry_acceptance/scripts/run_acceptance.py --strict` (or its Node runner when present) |
| `rust.tests` | `cargo test --workspace --locked` when a Cargo workspace with crates and `cargo` are available |
| `audit.packaging` | `python3 scripts/audit_packaging.py --root <archive> --delivery --target-version <version>` |
| `audit.version` | `node scripts/ci/check_version.mjs --expect <version>` |
| `audit.docs` | `node scripts/check_docs.mjs` |

Optional stages: `--python-tests` runs
`python3 -m unittest discover -s tests -p 'test_*.py' -q`; `--object-suites`
runs `python3 scripts/run_object_suites.py`. Use `--skip <name>` or
`--only <name>` to select stages, `--skip-extract` for archive checks only,
`--keep` to keep the extracted tree and `--work <dir>` to choose where it is
created. `--list-checks` lists every stage name.

Every stage prints `PASS`, `FAIL`, `WARN` or `SKIP` with its exact numbers;
the last two lines are the summary and `Result: PASS` or `Result: FAIL`. The
process exits `0` when nothing failed, `1` when a stage failed and `2` for
usage errors. `--strict-warnings` turns warnings into failures.
