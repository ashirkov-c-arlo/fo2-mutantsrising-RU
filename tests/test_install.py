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

    def test_release_104(self):
        destinations = {r[0] for r in ru.table()}
        self.assertTrue(destinations.isdisjoint({"Elevators.ini", "mods/mr/scripts/CEDC23.int",
                                                "mods/mr/scripts/ECTRVLR.int", "mods/mr/scripts/GROOMS3.int"}))
        self.assertTrue(ru.GENDER_SETTINGS.keys() <= destinations)
        self.assertTrue(destinations.isdisjoint({ru.VERSION_FILE, "npcarmor.ini", "mods/mr/data/quests.txt",
                                                "mods/mr/data/city.txt", "mods/mr/scripts/CEDS6.int"}))
        installer = (ru.ROOT / "windows/Installer.cs").read_text("utf-8")
        self.assertIn(ru.ORIGINAL_SHA, installer)
        self.assertIn(str(ru.ARCHIVE_SIZE) + "L", installer)
        for path, index, mid, text in (
            ("dialog/CEDC19", 83, 480, "завал"),
            ("dialog/CEDS6", 0, 100, "расчистить проход"),
            ("dialog/WENDC10", 25, 200, "<странник^странница>"),
            ("dialog/WENDC15", 10, 157, "Макси,"),
            ("game/scrname", 2528, 2629, "Проход в канализации Сидар-Сити"),
            ("game/COMBATAI", 3241, 42097, "Кэмден"),
            ("game/quests", 81, 514, "Вэлвиса"),
            ("dialog/VLTC2", 75, 337, "кто ещё выбрался"),
            ("dialog/VLTC2", 485, 7086, "Моя не знать"),
            ("dialog/DGC20", 29, 129, "%s"),
            ("dialog/CEDC48", 23, 192, "Братством"),
            ("game/COMBAT", 488, 2020, "голова"),
            ("game/COMBAT", 597, 2141, "левая клешня"),
            ("game/COMBATAI", 2074, 33027, "Кактус"),
            ("game/MAP", 479, 614, "Фермы"),
            ("game/MAP", 480, 615, "Руины"),
        ):
            rows = (ru.DATA / "messages" / (path + ".tsv")).read_text("utf-8").splitlines()
            row, = (r for r in rows if r.startswith(f"{index}\t{mid}\t"))
            self.assertIn(text, row)

    def test_floating_lines_do_not_need_gender_filter(self):
        for name, ids in (
            ("WENDC13", range(150, 156)), ("WENDC35", range(150, 156)),
            ("DGC39", range(150, 160)), ("WENDC10", (167, 170)),
            ("LVC36", (151, 157, 162, 191)), ("pelkc1", (121, 123, 143, 194)),
        ):
            path = ru.DATA / "messages/dialog" / (name + ".tsv")
            rows = path.read_text("utf-8").partition("@@APPEND@@")[0].splitlines()
            messages = {int(mid): text for _, mid, text in (row.split("\t", 2) for row in rows if row)}
            for mid in ids:
                self.assertNotRegex(messages[mid], r"[<>^]", f"{name}:{mid}")

    def test_gender_markers_only_in_dialog(self):
        total = 0
        for name, mode, *_, data in ru.table():
            if mode not in ("msg", "text"):
                continue
            payload = (ru.DATA / data).read_text("utf-8").encode("cp1251")
            if b"^" not in payload:
                continue
            self.assertIn("/dialog/", name)
            total += len(ru.GENDER_WORDS.findall(payload))
            for choice in (rb"\1", rb"\2"):
                resolved = ru.GENDER_WORDS.sub(choice, payload)
                self.assertNotIn(b"^", resolved, data)
                self.assertEqual(ru.FORMAT.findall(payload), ru.FORMAT.findall(resolved), data)
        self.assertGreater(total, 2400)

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

    def test_placeholders(self):
        with self.assertRaisesRegex(ValueError, "подстановки"):
            ru.apply_msg(b"{123}{}{Hello %s: %d}", b"0\t123\t%d %s")
        self.assertEqual(ru.apply_msg(b"{123}{}{5% discount}", b"0\t123\t5%"), b"{123}{}{5%}")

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
