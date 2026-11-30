"""Unit tests and CLI smoke tests for onepux_inventory.py.

Every archive here is built from synthetic data at test time.
Run from the project root:  python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "onepux_inventory.py")
sys.path.insert(0, ROOT)

import onepux_inventory as inv  # noqa: E402

MARKER = "SYNTHETIC-SECRET-7f3a9c"
LOGIN = "001"
PASSWORD = "005"
SSH_KEY = "114"


def item(category, n=0):
    """A synthetic item carrying the marker in every sensitive field."""
    return {
        "uuid": "%s-uuid-%d" % (MARKER, n),
        "favIndex": 0,
        "createdAt": 1700000000,
        "updatedAt": 1700000000,
        "state": "active",
        "categoryUuid": category,
        "details": {
            "loginFields": [{"value": "%s-password-%d" % (MARKER, n),
                             "name": "password", "fieldType": "P"}],
            "notesPlain": "%s-note-%d" % (MARKER, n),
            "password": "%s-pw-%d" % (MARKER, n),
        },
        "overview": {"title": "%s-title-%d" % (MARKER, n), "url": "https://example.invalid/"},
    }


def export(accounts):
    """accounts: list of accounts; each a list of vaults; each a list of items."""
    return {"accounts": [
        {"attrs": {"name": "%s-account" % MARKER, "email": "a@example.invalid"},
         "vaults": [{"attrs": {"name": "%s-vault" % MARKER}, "items": items}
                    for items in vaults]}
        for vaults in accounts
    ]}


# AC1 fixture: 2 accounts, 3 vaults, 4 items (2 SSH keys), 2 file entries.
AC1_EXPORT = export([
    [[item(LOGIN, 1), item(SSH_KEY, 2)], [item(SSH_KEY, 3)]],
    [[item(PASSWORD, 4)]],
])
AC1_FILES = {
    "files/": None,  # directory entry: must not be counted
    "files/%s-dir/" % MARKER: None,
    "files/%s-a.pdf" % MARKER: ("%s-payload-a" % MARKER).encode(),
    "files/b/%s-b.png" % MARKER: ("%s-payload-b" % MARKER).encode(),
}
AC1_REPORT = {"accounts": 2, "vaults": 3, "items": 4, "ssh_keys": 2,
              "attachment_entries": 2, "review": ["review_ssh_keys", "review_attachments"]}


class Workspace(unittest.TestCase):
    """Each test gets its own temporary directory, which also serves as cwd."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="%s-" % MARKER)
        self.addCleanup(shutil.rmtree, self.dir)

    def build(self, entries, name="export.1pux", compression=zipfile.ZIP_DEFLATED):
        """entries: list of (name, bytes|str|dict|None). None makes a directory entry."""
        path = os.path.join(self.dir, name)
        with zipfile.ZipFile(path, "w", compression=compression) as zf:
            for entry_name, content in entries:
                if content is None:
                    zf.writestr(zipfile.ZipInfo(entry_name), b"")
                    continue
                if isinstance(content, dict):
                    content = json.dumps(content)
                zf.writestr(entry_name, content)
        return path

    def build_export(self, data, files=None, name="export.1pux"):
        entries = [("export.attributes", json.dumps({"version": 3})),
                   ("export.data", data)]
        entries += list((files or {}).items())
        return self.build(entries, name=name)

    def run_cli(self, *args):
        proc = subprocess.run(
            [sys.executable, SCRIPT] + list(args), capture_output=True, cwd=self.dir,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def listing(self):
        found = []
        for base, dirs, files in os.walk(self.dir):
            found += [os.path.relpath(os.path.join(base, f), self.dir) for f in files + dirs]
        return sorted(found)

    def assert_ok(self, path, expected):
        code, out, err = self.run_cli(path)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(json.loads(out), expected)
        self.assertEqual(list(json.loads(out)),
                         ["accounts", "vaults", "items", "ssh_keys",
                          "attachment_entries", "review"])
        return out

    def assert_error(self, args, message):
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(err, "onepux_inventory.py: error: %s\n" % message)
        self.assertNotIn("Traceback", err)
        self.assertNotIn(MARKER, err)
        return err


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# --- Acceptance criterion 1 -------------------------------------------------

class TestCounts(Workspace):
    def test_two_accounts_three_vaults_four_items(self):
        path = self.build_export(AC1_EXPORT, AC1_FILES)
        self.assert_ok(path, AC1_REPORT)

    def test_directories_under_files_are_excluded(self):
        with zipfile.ZipFile(self.build_export(AC1_EXPORT, AC1_FILES)) as zf:
            dirs = [i for i in zf.infolist() if i.filename.startswith("files/") and i.is_dir()]
        self.assertEqual(len(dirs), 2)

    def test_suffix_is_optional(self):
        path = self.build_export(AC1_EXPORT, AC1_FILES, name="backup-without-suffix")
        self.assert_ok(path, AC1_REPORT)

    def test_items_counted_regardless_of_state(self):
        archived = item(LOGIN, 1)
        archived["state"] = "archived"
        path = self.build_export(export([[[archived, item(LOGIN, 2)]]]))
        self.assert_ok(path, {"accounts": 1, "vaults": 1, "items": 2, "ssh_keys": 0,
                              "attachment_entries": 0, "review": []})

    def test_other_entries_ignored(self):
        path = self.build([("export.attributes", "not json at all"),
                           ("export.data", AC1_EXPORT),
                           ("nested/export.data", "garbage"),
                           ("filesystem/x.bin", b"x"),
                           ("other/files/y.bin", b"y")])
        self.assert_ok(path, dict(AC1_REPORT, attachment_entries=0,
                                  review=["review_ssh_keys"]))


# --- Acceptance criterion 2 -------------------------------------------------

class TestReviewConditions(Workspace):
    ZERO = {"accounts": 0, "vaults": 0, "items": 0, "ssh_keys": 0,
            "attachment_entries": 0, "review": []}

    def test_empty_accounts(self):
        self.assert_ok(self.build_export({"accounts": []}), self.ZERO)

    def test_ordinary_items_only(self):
        path = self.build_export(export([[[item(LOGIN, 1), item(PASSWORD, 2)]]]))
        self.assert_ok(path, dict(self.ZERO, accounts=1, vaults=1, items=2))

    def test_ssh_keys_only_trigger(self):
        path = self.build_export(export([[[item(SSH_KEY, 1)]]]))
        self.assert_ok(path, dict(self.ZERO, accounts=1, vaults=1, items=1, ssh_keys=1,
                                  review=["review_ssh_keys"]))

    def test_attachments_only_trigger(self):
        path = self.build_export(export([[[item(LOGIN, 1)]]]),
                                 {"files/%s.txt" % MARKER: b"x"})
        self.assert_ok(path, dict(self.ZERO, accounts=1, vaults=1, items=1,
                                  attachment_entries=1, review=["review_attachments"]))

    def test_category_match_is_exact(self):
        path = self.build_export(export([[[item("1140"), item(" 114"), item("11")]]]))
        self.assert_ok(path, dict(self.ZERO, accounts=1, vaults=1, items=3))


# --- Acceptance criterion 3 -------------------------------------------------

class TestPrivacyAndReadOnly(Workspace):
    def test_markers_absent_from_both_streams(self):
        path = self.build_export(AC1_EXPORT, AC1_FILES, name="%s.1pux" % MARKER)
        code, out, err = self.run_cli(path)
        self.assertEqual(code, 0, err)
        self.assertNotIn(MARKER, out)
        self.assertNotIn(MARKER, err)

    def test_malformed_fixture_error_reveals_no_marker(self):
        bad = export([[[item(LOGIN, 1)]]])
        bad["accounts"][0]["vaults"][0]["items"].append({"title": MARKER, "categoryUuid": 5})
        path = self.build_export(bad, AC1_FILES, name="%s-bad.1pux" % MARKER)
        self.assert_error([path], inv.MSG_BAD_STRUCTURE)
        broken = self.build_export('{"accounts": [{"%s": ' % MARKER,
                                   name="%s-broken.1pux" % MARKER)
        self.assert_error([broken], inv.MSG_BAD_JSON)

    def test_unreadable_attachment_payload_does_not_block(self):
        payload = ("%s-corrupt-me" % MARKER).encode()
        path = self.build([("export.data", AC1_EXPORT), ("files/x.bin", payload)],
                          compression=zipfile.ZIP_STORED)
        with open(path, "r+b") as fh:
            raw = fh.read()
            offset = raw.index(payload)
            fh.seek(offset)
            fh.write(b"X" * len(payload))
        with zipfile.ZipFile(path) as zf:
            with self.assertRaises(zipfile.BadZipFile):
                zf.read("files/x.bin")
        self.assert_ok(path, dict(AC1_REPORT, attachment_entries=1))

    def test_input_unchanged_and_nothing_extracted(self):
        path = self.build_export(AC1_EXPORT, AC1_FILES)
        before_hash, before_list = sha256(path), self.listing()
        self.assert_ok(path, AC1_REPORT)
        self.assertEqual(sha256(path), before_hash)
        self.assertEqual(self.listing(), before_list)


# --- Acceptance criterion 4 -------------------------------------------------

class TestInvalidInput(Workspace):
    def test_missing_export_data(self):
        self.assert_error([self.build([("export.attributes", "{}")])], inv.MSG_DATA_COUNT)

    def test_nested_export_data_is_not_top_level(self):
        path = self.build([("sub/export.data", {"accounts": []})])
        self.assert_error([path], inv.MSG_DATA_COUNT)

    def test_duplicate_export_data(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # zipfile warns on duplicate names
            path = self.build([("export.data", {"accounts": []}),
                               ("export.data", {"accounts": []})])
        self.assert_error([path], inv.MSG_DATA_COUNT)

    def test_invalid_utf8(self):
        self.assert_error([self.build_export(b'{"accounts": [], "x": "\xff"}')],
                          inv.MSG_BAD_UTF8)

    def test_non_json_constants(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                path = self.build_export('{"accounts": [], "x": %s}' % token)
                self.assert_error([path], inv.MSG_BAD_JSON)

    def test_malformed_json(self):
        self.assert_error([self.build_export('{"accounts": [')], inv.MSG_BAD_JSON)
        self.assert_error([self.build_export("")], inv.MSG_BAD_JSON)
        self.assert_error([self.build_export("[" * 100000 + "]" * 100000)],
                          inv.MSG_BAD_JSON)

    def test_invalid_structures(self):
        good = item(LOGIN)
        cases = [
            [], {"accounts": {}}, {}, {"accounts": [1]}, {"accounts": [{}]},
            {"accounts": [{"vaults": [None]}]}, {"accounts": [{"vaults": [{}]}]},
            {"accounts": [{"vaults": [{"items": "x"}]}]},
            {"accounts": [{"vaults": [{"items": [good, "item"]}]}]},
            {"accounts": [{"vaults": [{"items": [good, {}]}]}]},
            {"accounts": [{"vaults": [{"items": [{"categoryUuid": ""}]}]}]},
            {"accounts": [{"vaults": [{"items": [{"categoryUuid": 114}]}]}]},
            {"accounts": [{"vaults": [{"items": [{"categoryUuid": None}]}]}]},
        ]
        for case in cases:
            with self.subTest(case=case):
                path = self.build_export(json.dumps(case))
                self.assert_error([path], inv.MSG_BAD_STRUCTURE)

    def test_not_a_zip(self):
        path = os.path.join(self.dir, "%s.1pux" % MARKER)
        with open(path, "wb") as fh:
            fh.write(b"%s plain text" % MARKER.encode())
        self.assert_error([path], inv.MSG_BAD_ZIP)

    def test_truncated_zip(self):
        path = self.build_export(AC1_EXPORT, AC1_FILES)
        with open(path, "r+b") as fh:
            fh.truncate(os.path.getsize(path) // 2)
        self.assert_error([path], inv.MSG_BAD_ZIP)

    def test_corrupt_export_data(self):
        data = json.dumps(AC1_EXPORT).encode()
        path = self.build([("export.data", data)], compression=zipfile.ZIP_STORED)
        with open(path, "r+b") as fh:
            raw = fh.read()
            fh.seek(raw.index(data) + 2)
            fh.write(b"Z")
        self.assert_error([path], inv.MSG_DATA_UNSUPPORTED)

    def test_unsupported_compression(self):
        path = self.build_export(AC1_EXPORT)
        with zipfile.ZipFile(path) as zf:
            header_offset = zf.getinfo("export.data").header_offset
        with open(path, "r+b") as fh:
            fh.seek(header_offset + 8)  # local header compression method
            fh.write((99).to_bytes(2, "little"))
            raw = fh.read()
        # Patch the central directory entry's method too.
        with open(path, "r+b") as fh:
            raw = fh.read()
            name = b"export.data"
            cd = raw.rindex(b"PK\x01\x02", 0, raw.rindex(name))
            fh.seek(cd + 10)
            fh.write((99).to_bytes(2, "little"))
        self.assert_error([path], inv.MSG_DATA_UNSUPPORTED)

    def test_missing_path(self):
        self.assert_error([os.path.join(self.dir, "%s-missing.1pux" % MARKER)],
                          inv.MSG_UNREADABLE)

    def test_directory_path(self):
        os.mkdir(os.path.join(self.dir, MARKER))
        self.assert_error([os.path.join(self.dir, MARKER)], inv.MSG_UNREADABLE)

    def test_fifo_path(self):
        fifo = os.path.join(self.dir, "%s-fifo" % MARKER)
        os.mkfifo(fifo)
        self.assert_error([fifo], inv.MSG_UNREADABLE)

    def test_cli_errors_do_not_echo_arguments(self):
        self.assert_error([], inv.MSG_ARGS)
        self.assert_error(["a.1pux", "%s.1pux" % MARKER], inv.MSG_ARGS)
        self.assert_error(["--%s" % MARKER, "a.1pux"], inv.MSG_ARGS)

    def test_help(self):
        code, out, err = self.run_cli("--help")
        self.assertEqual(code, 0)
        self.assertIn("usage:", out)


# --- Acceptance criterion 5 -------------------------------------------------

class TestSizeLimitAndSmoke(Workspace):
    def test_oversized_export_data_rejected_without_extraction(self):
        data = b'{"accounts": []}' + b" " * (inv.MAX_DATA_BYTES + 1 - 16)
        self.assertEqual(len(data), inv.MAX_DATA_BYTES + 1)
        path = self.build_export(data)
        self.assertLess(os.path.getsize(path), 1024 * 1024)  # compressed is small
        before = self.listing()
        self.assert_error([path], inv.MSG_DATA_TOO_LARGE)
        self.assertEqual(self.listing(), before)

    def test_exactly_16_mib_is_accepted(self):
        data = b'{"accounts": []}' + b" " * (inv.MAX_DATA_BYTES - 16)
        self.assertEqual(len(data), inv.MAX_DATA_BYTES)
        self.assert_ok(self.build_export(data), TestReviewConditions.ZERO)

    def test_module_is_standard_library_only_and_offline(self):
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        imports = sorted({line.split()[1] for line in source.splitlines()
                          if line.startswith("import ") or line.startswith("from ")})
        self.assertEqual(imports, ["argparse", "json", "os", "stat", "sys", "zipfile"])

    def test_readme_command_smoke(self):
        path = self.build_export(AC1_EXPORT, AC1_FILES)
        before = sha256(path)
        out = self.assert_ok(path, AC1_REPORT)
        self.assertTrue(out.endswith("}\n"))
        self.assertEqual(sha256(path), before)


if __name__ == "__main__":
    unittest.main()
