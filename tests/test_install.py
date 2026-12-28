"""Offline checks. No Fallout 2 installation is needed for this suite."""
import re
import struct
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

import install as ru


class InstallerTest(unittest.TestCase):
    def test_patch_index(self):
        rows = list(ru.table())
        destinations, payloads = set(), set()
        for name, mode, base, before, size, after, data in rows:
            self.assertNotIn(name.casefold(), destinations)
            destinations.add(name.casefold())
            self.assertNotIn(data, payloads)
            payloads.add(data)
            self.assertRegex(before, r"^[a-f0-9]{64}$")
            self.assertRegex(after, r"^[a-f0-9]{64}$")
            self.assertGreater(size, 0)
            self.assertNotEqual(before, after)
            self.assertNotIn(Path(name).suffix.lower(), {
                ".exe", ".dll", ".acm", ".mve", ".dat", ".zip", ".wav", ".sav"
            })
            if base.startswith("master:"):
                ru.master_key(name, base, mode)
            raw = (ru.DATA / data).read_bytes()
            if mode in ("msg", "text"):
                encoded = raw.decode("utf-8").encode("cp1251")
                if mode == "msg":
                    last = -1
                    for row in encoded.partition(ru.APPEND)[0].split(b"\n"):
                        if not row:
                            continue
                        index, mid, content = row.split(b"\t", 2)
                        self.assertGreater(int(index), last)
                        last = int(index)
                        self.assertTrue(mid.isdigit())
                        self.assertIsNone(re.search(rb"[\0\r{}]", content))
                else:
                    self.assertEqual(len(encoded), size)
                    self.assertEqual(ru.digest(encoded), after)
            elif mode == "delta":
                self.assertEqual(raw[:4], b"MRD1")
            else:
                self.assertEqual(mode, "raw")
                self.assertEqual(len(raw), size)
                self.assertEqual(ru.digest(raw), after)
        actual = {f.relative_to(ru.DATA).as_posix() for f in ru.DATA.rglob("*") if f.is_file()}
        self.assertSetEqual(payloads | {"manifest.tsv"}, actual)

    def test_official_fixes(self):
        # Output checksums taken from the official hotfix_v1.0.0.zip, 2026-12-27.
        expected = {
            "Elevators.ini": "80015a5d7727b7cf8a6aaf4622aa0e72a40d0098999eb84e74b3c8a16ae7eedd",
            "mods/mr/scripts/ECTRVLR.int": "77fb2a0fe35d0dac175570a836cf6cccbe26a9091ef9af71b0418a33579e150d",
            "mods/mr/scripts/GROOMS3.int": "4d67d76b49851bf0b281b19b4d278c88dc0e0d19434aacb2e74cdcafdaee11ac",
        }
        got = {r[0]: r[5] for r in ru.table() if r[0] in expected}
        self.assertEqual(expected, got)

    def test_inherited_dialogs(self):
        tables = {Path(row[0]).stem.casefold(): row for row in ru.table()
                  if row[0].lower().endswith(".msg") and row[1] == "text"}
        required = {
            "cave01": {100},
            "containr": set(range(100, 213)) - {197} | {400},
            "ecmststr": {100, 101},
            "hinote": {100, 101},
            "nicatpw5": {100},
            "zsdrvcar": {100, 101, 200, 210, 300, 400},
        }
        for name, ids in required.items():
            src = (ru.DATA / tables[name][-1]).read_text("utf-8")
            rows = re.findall(r"^\{(\d+)\}\{\}\{([^{}]*)\}", src, re.M)
            self.assertEqual(len(rows), len(ids), name)
            self.assertEqual({int(i) for i, _ in rows}, ids, name)
            self.assertTrue(all(re.search("[а-яё]", row, re.I) for _, row in rows), name)

    def test_layered_signs(self):
        entries = {row[0].lower(): row for row in ru.table()}
        for domain, prefix, parts, master in (
            ("walls", "carw", ("002", "003", "004"), True),
            ("walls", "rstew", tuple(f"{i:03d}" for i in range(35, 44)), False),
            ("scenery", "morrbm", ("12", "13", "14", "17", "18"), False),
        ):
            for part in parts:
                name = f"mods/mr/art/{domain}/{prefix}{part}.frm"
                self.assertEqual(entries[name][1], "delta", name)
                self.assertEqual(entries[name][2].startswith("master:"), master, name)

    def test_msg_ordinals_and_voice_keys(self):
        source = b"# {100}{}{ignored}\r\n{100}{V100}{read me}\r\n"
        patch = b"1\t100\t" + "Привет!".encode("cp1251") + ru.APPEND + b"{501}{}{...}\r\n"
        self.assertEqual(ru.apply_msg(source, patch),
                         source.replace(b"read me", "Привет!".encode("cp1251")) + b"{501}{}{...}\r\n")
        for bad in (b"1\t444\tX", b"2\t100\tX", b"1\t100\t{a}", b"1\t100\ta\n1\t100\tb"):
            with self.assertRaises(ValueError):
                ru.apply_msg(source, bad)

    def test_patch_instructions(self):
        block = lambda x, y: struct.pack("<II", x, y)
        patch = b"MRD1" + block(0, 3) + block(0xffffffff, 2) + b"ab" + block(4, 1)
        self.assertEqual(ru.delta(b"01234", patch), b"012ab4")
        for bad in (b"?", b"MRD1" + block(0xffffffff, 5), b"MRD1" + block(2, 4),
                    b"MRD1" + block(1, 0), b"MRD1" + block(0, 32000001)):
            with self.assertRaises(ValueError):
                ru.delta(b"01234", bad)

    def test_game_archive_index(self):
        name = b"ART\\INVEN\\TEST.FRM"
        source = b"unique synthetic example, not a game asset"
        with TemporaryDirectory() as work:
            path = Path(work) / "master.dat"
            for flag in (0, 1):
                content = zlib.compress(source) if flag else source
                index = struct.pack("<II", 1, len(name)) + name
                index += struct.pack("<BIII", flag, len(source), len(content), 0)
                data = content + index
                path.write_bytes(data + struct.pack("<II", len(index), len(data) + 8))
                with ru.Master(path) as master:
                    self.assertEqual(master.get("art/inven/test.frm"), source)
                    self.assertIsNone(master.get("art/inven/other.frm"))
                path.write_bytes(data[:9])
                with ru.Master(path) as master:
                    self.assertIsNone(master.get("art/inven/test.frm"))

    def test_paths_and_overwrite(self):
        for bad in ("", ".", "../foo", "/a", "foo//b", "c:/a", "a\\b", "dir./b", "a/../b"):
            with self.assertRaises(ValueError):
                ru.safe(bad)
        with TemporaryDirectory() as d:
            target = Path(d) / "existing.zip"
            target.write_bytes(b"untouched")
            with self.assertRaises(ValueError):
                ru.create_zip(target, [("x", b"replacement")])
            self.assertEqual(target.read_bytes(), b"untouched")


if __name__ == "__main__":
    unittest.main()
