#!/usr/bin/env python3
"""onepux-inventory: an offline, counts-only inventory of a 1Password 1PUX export.

Reads an existing .1pux archive and prints aggregate counts (accounts, vaults,
items, SSH keys, attachment entries) as a migration baseline. It never prints
item identifiers, titles, field contents, file names or paths, never extracts
anything to disk, and makes no network calls.

Python 3.11+, standard library only.
"""

import argparse
import json
import os
import stat
import sys
import zipfile

EXIT_OK = 0
EXIT_ERROR = 2

DATA_ENTRY = "export.data"
FILES_PREFIX = "files/"
MAX_DATA_BYTES = 16 * 1024 * 1024
SSH_KEY_CATEGORY = "114"

PROG = "onepux_inventory.py"

# Fixed diagnostics. None of them include paths, member names, field
# contents or exception text.
MSG_ARGS = "invalid arguments; usage: python3 onepux_inventory.py EXPORT.1pux"
MSG_UNREADABLE = "cannot read the input; it must be a readable regular file"
MSG_BAD_ZIP = "the input is not a readable ZIP archive"
MSG_DATA_COUNT = "the archive must contain exactly one top-level export.data entry"
MSG_DATA_UNSUPPORTED = "the export.data entry cannot be read (unsupported, encrypted or corrupt)"
MSG_DATA_TOO_LARGE = "the export.data entry is larger than 16 MiB"
MSG_BAD_UTF8 = "export.data is not valid UTF-8"
MSG_BAD_JSON = "export.data is not valid JSON"
MSG_BAD_STRUCTURE = "export.data does not have the expected 1PUX structure"
MSG_INTERNAL = "could not inventory the archive"


class InventoryError(Exception):
    """An input problem, reported with a fixed message only."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


# ---------------------------------------------------------------------------
# Archive handling
# ---------------------------------------------------------------------------

def open_regular_file(path):
    """Open path read-only and confirm it is a regular file."""
    try:
        # O_NONBLOCK keeps a FIFO from blocking the open; it has no effect on
        # regular files.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except (OSError, ValueError):
        raise InventoryError(MSG_UNREADABLE)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise InventoryError(MSG_UNREADABLE)
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def read_archive(fh):
    """Return (export.data bytes, attachment entry count) without extracting."""
    try:
        zf = zipfile.ZipFile(fh)
    except Exception:
        raise InventoryError(MSG_BAD_ZIP)
    with zf:
        try:
            infos = zf.infolist()
        except Exception:
            raise InventoryError(MSG_BAD_ZIP)

        data_infos = [i for i in infos if i.filename == DATA_ENTRY]
        if len(data_infos) != 1:
            raise InventoryError(MSG_DATA_COUNT)

        attachments = sum(
            1 for i in infos
            if i.filename.startswith(FILES_PREFIX) and not i.is_dir()
        )

        try:
            with zf.open(data_infos[0]) as entry:
                data = entry.read(MAX_DATA_BYTES + 1)
        except Exception:
            raise InventoryError(MSG_DATA_UNSUPPORTED)
        if len(data) > MAX_DATA_BYTES:
            raise InventoryError(MSG_DATA_TOO_LARGE)
    return data, attachments


# ---------------------------------------------------------------------------
# export.data
# ---------------------------------------------------------------------------

def _reject_constant(_token):
    raise ValueError("non-JSON constant")


def parse_export_data(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InventoryError(MSG_BAD_UTF8)
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise InventoryError(MSG_BAD_JSON)


def _array_field(obj, key):
    if not isinstance(obj, dict):
        raise InventoryError(MSG_BAD_STRUCTURE)
    value = obj.get(key)
    if not isinstance(value, list):
        raise InventoryError(MSG_BAD_STRUCTURE)
    return value


def count_export(root):
    counts = {"accounts": 0, "vaults": 0, "items": 0, "ssh_keys": 0}
    for account in _array_field(root, "accounts"):
        counts["accounts"] += 1
        for vault in _array_field(account, "vaults"):
            counts["vaults"] += 1
            for item in _array_field(vault, "items"):
                if not isinstance(item, dict):
                    raise InventoryError(MSG_BAD_STRUCTURE)
                category = item.get("categoryUuid")
                if not isinstance(category, str) or not category:
                    raise InventoryError(MSG_BAD_STRUCTURE)
                counts["items"] += 1
                if category == SSH_KEY_CATEGORY:
                    counts["ssh_keys"] += 1
    return counts


def inventory(path):
    with open_regular_file(path) as fh:
        data, attachments = read_archive(fh)
    counts = count_export(parse_export_data(data))
    review = []
    if counts["ssh_keys"] > 0:
        review.append("review_ssh_keys")
    if attachments > 0:
        review.append("review_attachments")
    return {
        "accounts": counts["accounts"],
        "vaults": counts["vaults"],
        "items": counts["items"],
        "ssh_keys": counts["ssh_keys"],
        "attachment_entries": attachments,
        "review": review,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's own messages can echo caller-provided arguments.
        fail(MSG_ARGS)


def fail(message):
    sys.stderr.write("%s: error: %s\n" % (PROG, message))
    sys.exit(EXIT_ERROR)


def build_parser():
    parser = _Parser(
        prog=PROG,
        description="Offline, counts-only inventory of a 1Password 1PUX export. "
                    "Prints aggregate counts as JSON; never prints item contents.",
    )
    parser.add_argument("export", metavar="EXPORT.1pux",
                        help="path to an existing local 1PUX archive")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        report = inventory(args.export)
    except InventoryError as exc:
        fail(exc.message)
    except Exception:
        fail(MSG_INTERNAL)
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
