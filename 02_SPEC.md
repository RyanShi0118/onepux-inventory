# 1PUX migration inventory

## Selection · 2026-11-30

| Candidate | Pain | Willingness to pay | Competitive gap | MVP feasibility | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dependency cooldown config audit | 4 | 3 | 3 | 3 | 13 |
| 1PUX migration inventory | 5 | 3 | 4 | 5 | 17 |
| Cross-provider structured schema checker | 4 | 4 | 2 | 4 | 14 |
| PostgreSQL migration lock preflight | 5 | 4 | 3 | 2 | 14 |
| Dependency license drift | 4 | 4 | 2 | 4 | 14 |

Choose migration inventory. People reported entire imports failing on particular SSH keys or alias records. An offline report of source counts gives a baseline and highlights SSH keys and attachment entries for manual reconciliation. Willingness to pay is an estimate based on adjacent tools. The gap is a hypothesis about a lightweight, counts-only preflight. [SSH-key import report](https://github.com/bitwarden/clients/issues/20432) · [Alias import report](https://github.com/bitwarden/clients/issues/22838)

Cooldown auditing needs per-tool rules and fixtures. Schema compatibility has direct overlap with Schemafit. PostgreSQL lock analysis needs reliable SQL parsing and baseline semantics. CycloneDX's utility already covers license differences. [Schemafit](https://github.com/OrionArchitekton/schemafit) · [CycloneDX SBOM Utility](https://github.com/CycloneDX/sbom-utility)

## Core flow

1. Obtain a local 1PUX export for an authorized migration.
2. Run the CLI on the archive and read aggregate counts.
3. Use the counts as a source baseline and manually check SSH keys and attachments in the destination.

## Scope and stack

In scope: read-only offline inventory of an existing 1PUX archive, aggregate counts, validated input, and fixed review codes. Use Python 3.11+ with the standard library. All test inputs must be generated from synthetic data.

Out of scope: creating exports, accessing live vaults, extracting attachments, displaying item identifiers or field contents, upload, telemetry, conversion, target compatibility guarantees, passkey inventory, and destination verification.

```text
onepux-inventory/
├── .gitignore
├── README.md
├── 02_SPEC.md
├── onepux_inventory.py
└── tests/
    └── test_onepux_inventory.py
```

README documents usage, output, exit codes, local-only handling of sensitive unencrypted archives, limitations, and the test command. Ignore real exports and generated files in Git. Keep machine-specific paths and internal notes outside this publication tree.

## CLI and data contract

`python3 onepux_inventory.py EXPORT.1pux`

- The positional argument is one local regular file containing a ZIP archive. Its suffix is optional. Exactly one top-level entry named `export.data` is required. Read that entry in memory, without extracting anything. Limit the decompressed read to 16 MiB plus one byte and reject overflow. Count non-directory archive entries beginning with `files/` without opening them. Ignore all other entries.
- Parse strict UTF-8 JSON. Require a root object with `accounts` as an array. Each account must be an object with `vaults` as an array. Each vault must be an object with `items` as an array. Each item must be an object with a nonempty string `categoryUuid`. Count all listed items regardless of state. Category `114` counts as an SSH key. Ignore all remaining fields and never print values or raw input.
- Emit a single JSON object with integer fields `accounts`, `vaults`, `items`, `ssh_keys`, and `attachment_entries`, plus `review` (array of strings). Append `review_ssh_keys` if the SSH key count is positive and then `review_attachments` if attachment entries are present. These codes prompt manual review. They make no claim about import success or what a destination supports. [1PUX format](https://support.1password.com/1pux-format/) · [Bitwarden importer](https://github.com/bitwarden/clients/blob/main/libs/importer/src/importers/onepassword/onepassword-1pux-importer.ts)
- Exit 0 on successful inventory. Exit 2 for invalid arguments, unreadable input, invalid or unreadable ZIP, unsupported or oversized data entry, invalid JSON, or wrong structure. Print one fixed diagnostic to stderr and leave stdout empty on error. Diagnostics must not contain caller-provided paths, archive member names, field content, or raw exceptions. A help invocation may print usage and exit 0.

## Acceptance criteria

1. A synthetic two-account export with three vaults and four total items, including two SSH keys, and two file entries returns exact counts and both review codes in order. The ZIP contains a directory entry under `files/` so the test proves directories are excluded.
2. An empty accounts array returns zero counts and an empty review array. Fixtures containing only ordinary items and only one review trigger verify the independent conditions.
3. Secret markers placed in synthetic filenames, item IDs, titles, notes, passwords, and attachment payloads appear in neither stream. The test also creates a malformed fixture and verifies the error reveals no marker. An unrelated attachment with an unreadable payload does not prevent inventory. Inputs remain byte-for-byte unchanged and no data is extracted.
4. Missing or duplicate `export.data`, invalid UTF-8, NaN, malformed JSON, and an invalid item structure each produce exit 2, empty stdout, and a fixed diagnostic without a traceback.
5. A compressed `export.data` exceeding 16 MiB returns exit 2 without extraction. The documented standard-library test suite and CLI smoke test pass without network access or additional dependencies.
