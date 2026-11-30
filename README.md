# onepux-inventory

An offline, counts-only inventory of a 1Password **1PUX** export. Use it before you migrate to another password manager. Run it on your export to get a baseline of how many accounts, vaults and items the source holds. It also flags SSH keys and attachments, which importers are known to stumble on, so you know to check those by hand in the destination.

It prints numbers only, never item names, IDs, field values or file names. It runs entirely on your machine with Python 3.11+ and the standard library. It makes no network calls and never unpacks the archive to disk.

## Usage

```sh
python3 onepux_inventory.py EXPORT.1pux
```

The argument is one local file containing a ZIP archive. The `.1pux` suffix is optional. There is nothing to install and there are no environment variables.

### Output

A single JSON object on stdout:

```json
{
  "accounts": 2,
  "vaults": 3,
  "items": 4,
  "ssh_keys": 2,
  "attachment_entries": 2,
  "review": [
    "review_ssh_keys",
    "review_attachments"
  ]
}
```

| Field | Meaning |
| --- | --- |
| `accounts`, `vaults`, `items` | Totals in `export.data`. Every listed item counts, whatever its state (active or archived) |
| `ssh_keys` | Items with category `114` (SSH Key) |
| `attachment_entries` | File entries under `files/` in the archive. Directories aren't counted, and the files are never opened |
| `review` | `review_ssh_keys` if there is at least one SSH key, then `review_attachments` if there is at least one attachment entry. Otherwise empty |

The review codes are prompts to check those records yourself after importing. They make no claim about whether an import will succeed or what a destination supports.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Inventory printed |
| 2 | Invalid arguments, an unreadable or non-regular file, an invalid ZIP, a missing, duplicate, unreadable or over-16 MiB `export.data`, invalid UTF-8 or JSON (including `NaN`/`Infinity`), or an unexpected structure |

On exit 2, stdout is empty and stderr has one fixed message. Messages never include your file path, archive member names, field contents or raw exception text. `--help` prints usage and exits 0.

## How it reads the archive

- Exactly one top-level entry named `export.data` must exist. It is read in memory, never written to disk. Reading stops after 16 MiB plus one byte, and anything larger is rejected.
- `export.data` must be strict UTF-8 JSON with this shape: `accounts[]` → `vaults[]` → `items[]`. Each item needs a nonempty string `categoryUuid`. All other fields are ignored.
- Entries under `files/` are counted from the ZIP directory alone, so an attachment with an unreadable payload doesn't stop the inventory. All other entries are ignored.

## Handling your export safely

A 1PUX export is **unencrypted**: anyone with the file can read every secret in it.

- Keep it on a local disk you control. Don't put it in synced folders, chat, email, issue trackers or a Git repository. The `.gitignore` here ignores `*.1pux`, `export.data` and `files/`.
- This tool only reads the file. It doesn't copy, upload or modify it.
- Delete the export securely as soon as your migration is verified.

## Limitations

- It doesn't create exports, open live vaults, extract or inspect attachments, or convert to any other format.
- It doesn't verify the destination or count passkeys.
- It doesn't guarantee that any importer will accept your data.
- The counts describe the source only. Compare them with the destination yourself.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Every test archive is built from synthetic data at test time. The suite includes CLI smoke tests that run the script as a subprocess and confirm three things: the input file is byte-for-byte unchanged, nothing is extracted, and no synthetic secret marker appears in stdout or stderr. It needs no network access and no extra packages.
