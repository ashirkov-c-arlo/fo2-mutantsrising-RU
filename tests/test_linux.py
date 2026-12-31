"""Installation in a Steam library with synthetic game files."""
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import fonts
import install as ru


class LinuxInstallTest(unittest.TestCase):
    dialog = "mods/mr/text/english/dialog/Test.msg"
    line = "<Он^Она> <пришёл^пришла>, <малой^малая>!"

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Fallout 2"
        self.mod = self.root / "MutantsRising"
        self.mod.mkdir(parents=True)
        for name in ("MASTER.DAT", "critter.dat"):
            (self.root / name).touch()
        self.save = Path("data/SaveGame/SLOT01/SAVE.DAT")
        self.config = b"[misc]\r\nDialogGenderWords = 0 ; test\r\nMySetting=42\r\n"
        source = b"{100}{Voice}{Hey!}\r\n"
        for name, data in ((self.save, b"slot one"), (self.dialog, source), (ru.VERSION_FILE, b"1.0.3"),
                           ("ddraw.ini", self.config), ("data/config/game#patch.cfg", b"[dialog]\nkey=1\n"),
                           ("fallout2.cfg", b"personal"), ("f2_res.ini", b"resolution")):
            path = self.mod / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        payload = f"0\t100\t{self.line}\n"
        (self.root / "test.tsv").write_text(payload, encoding="utf-8")
        expected = source.replace(b"Hey!", self.line.encode("cp1251"))
        rows = [row for row in ru.table() if row[0] in ru.GENDER_SETTINGS]
        rows.append((self.dialog, "msg", "file", ru.digest(source), len(expected), ru.digest(expected), "test.tsv"))
        for change in (patch.object(ru, "VERSION_SHA", ru.digest(b"1.0.3")),
                       patch.object(ru, "DATA", self.root), patch.object(ru, "table", return_value=rows),
                       patch.object(ru.shutil, "disk_usage"), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)
        ru.shutil.disk_usage.return_value.free = 3_000_000_000

    def test_install_preserves_original_and_saves(self):
        original = ru.save_hashes(self.mod)
        ru.install_in_place(self.mod)
        backup, = self.root.glob("MutantsRising-before-RU-*/MutantsRising")
        self.assertEqual((backup / "ddraw.ini").read_bytes(), self.config)
        self.assertEqual((backup / self.dialog).read_bytes(), b"{100}{Voice}{Hey!}\r\n")
        self.assertEqual(ru.save_hashes(backup), original)
        self.assertEqual(ru.save_hashes(self.mod), original)
        self.assertEqual((self.mod / "ddraw.ini").read_bytes(), self.config.replace(b"= 0", b"= 1"))
        self.assertEqual((self.mod / "data/config/game#patch.cfg").read_bytes(), b"[dialog]\ngender_words=1\nkey=1\n")
        self.assertEqual((self.mod / "fallout2.cfg").read_bytes(), b"personal")
        self.assertEqual((self.mod / "f2_res.ini").read_bytes(), b"resolution")
        self.assertIn(self.line, (self.mod / self.dialog).read_text("cp1251"))

    def test_fallback_male(self):
        ru.install_in_place(self.mod, "male")
        self.assertEqual((self.mod / self.dialog).read_text("cp1251"), "{100}{Voice}{Он пришёл, малой!}\n")

    def test_fallback_female(self):
        ru.install_in_place(self.mod, "female")
        self.assertEqual((self.mod / self.dialog).read_text("cp1251"), "{100}{Voice}{Она пришла, малая!}\n")

    def test_packed_input(self):
        path = self.mod / "ce.dat"
        content = zlib.compress(b"text")
        base = f"ce.dat:2:{len(content)}"
        path.write_bytes(b"ab" + content)
        self.assertEqual(ru.baseline(self.mod, "test.msg", base), b"text")
        path.write_bytes(b"x" * len(content))
        with self.assertRaisesRegex(ValueError, "Нет ресурса"):
            ru.baseline(self.mod, "test.msg", base)
        path.write_bytes(b"x" * (len(content) + 2))
        with self.assertRaisesRegex(ValueError, "Повреждён ресурс"):
            ru.baseline(self.mod, "test.msg", base)

    def test_wrong_version_or_modified_input(self):
        marker = self.mod / ru.VERSION_FILE
        marker.write_bytes(b"1.0.1")
        with self.assertRaisesRegex(ValueError, "1.0.3"):
            ru.install_in_place(self.mod)
        marker.write_bytes(b"1.0.3")
        (self.mod / self.dialog).write_bytes(b"custom")
        with self.assertRaisesRegex(ValueError, "Исходный файл"):
            ru.install_in_place(self.mod)
        self.assertEqual((self.mod / self.dialog).read_bytes(), b"custom")
        self.assertEqual((self.mod / "ddraw.ini").read_bytes(), self.config)
        self.assertFalse(list(self.root.glob("MutantsRising-before-RU-*")))

    def test_no_external_writes(self):
        dialog = self.mod / self.dialog
        outside = self.root / "outside"
        dialog.rename(outside)
        dialog.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "обычного файла"):
            ru.install_in_place(self.mod)
        self.assertIn(b"Hey!", outside.read_bytes())

    def test_changed_save_aborts_before_activation(self):
        with patch.object(ru, "save_hashes", side_effect=[{self.save: "old"}, {self.save: "new"}]):
            with self.assertRaisesRegex(ValueError, "Сохранения изменились"):
                ru.install_in_place(self.mod)
        self.assertEqual((self.mod / self.save).read_bytes(), b"slot one")
        self.assertFalse(list(self.root.glob("MutantsRising-before-RU-*")))

    def test_rollback_on_failed_activation(self):
        rename = Path.rename

        def fail_activation(source, target):
            if source.parent.name.startswith(".mr-ru-"):
                raise OSError("cannot activate")
            return rename(source, target)

        with patch.object(Path, "rename", fail_activation), self.assertRaisesRegex(OSError, "cannot activate"):
            ru.install_in_place(self.mod)
        self.assertEqual((self.mod / self.save).read_bytes(), b"slot one")
        self.assertEqual((self.mod / "ddraw.ini").read_bytes(), self.config)
        self.assertIn(b"Hey!", (self.mod / self.dialog).read_bytes())


class FontTest(unittest.TestCase):
    def test_clean_install_uses_mojave_in_both_directories(self):
        built = fonts.build()
        rows = [row for row in ru.table() if row[0] in fonts.TARGETS]
        with TemporaryDirectory() as tmp, patch.object(ru, "table", return_value=rows), \
                patch.object(ru.Master, "get") as get:
            installed = dict(ru.assembled(Path(tmp), master=Path(tmp) / "master.dat"))
        get.assert_not_called()
        self.assertEqual(installed, {name: built[Path(name).name] for name in fonts.TARGETS})

    def test_missing_font_entry_stops_install(self):
        lines = ru.MANIFEST.read_text("utf-8").splitlines()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.tsv"
            path.write_text("\n".join(s for s in lines if not s.startswith("mods/mr/font1.aaf\t")), "utf-8")
            with patch.object(ru, "MANIFEST", path), self.assertRaisesRegex(ValueError, "полного набора шрифтов"):
                list(ru.table())

    def test_mojave_baselines(self):
        letters = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯABCDEFGHIJKLMNOPQRSTUVWXYZ"
        heights = {"font0.aaf": 11, "font1.aaf": 9, "font2.aaf": 16,
                   "font3.aaf": 12, "font4.aaf": 16, "font0.fon": 9}
        for name, height in heights.items():
            data = (ru.DATA / "new/mods/mr" / name).read_bytes()
            actual, glyphs = fonts._read(data, name.endswith(".aaf"))
            self.assertEqual(actual, height, name)
            baseline = {9: 7, 11: 8, 12: 9, 16: 12}[height]
            for char in letters + letters.lower() + "0123456789":
                _, rows = glyphs[char.encode("cp1251")[0]]
                last = height - len(rows) + max(y for y, row in enumerate(rows) if any(row))
                expected = height - 1 if char in "ДЦЩдруфцщQgjpqy" else baseline
                self.assertEqual(last, expected, (name, char))

    def test_mojave_fits_fixed_columns(self):
        data = (ru.DATA / "new/mods/mr/font1.aaf").read_bytes()
        height, glyphs = fonts._read(data, True)
        gap, space, lead = struct.unpack_from(">HHH", data, 6)
        self.assertEqual(height + lead, 9)

        def width(text):
            return sum((space if c == 32 else glyphs[c][0]) + gap for c in text.encode("cp1251"))

        def messages(name):
            lines = (ru.DATA / f"messages/game/{name}.tsv").read_text("utf-8").splitlines()
            return {int(i): text for _, i, text in (line.split("\t", 2) for line in lines)}

        inventory = messages("INVENTRY")
        for i in range(14):
            self.assertLessEqual(width(inventory[i]), 24 if i < 7 else 64, inventory[i])
        self.assertLessEqual(width(inventory[20] + " 999/999"), 120)
        self.assertLessEqual(width(inventory[24] + " 10-36"), 120)
        editor = messages("EDITOR")
        for i in range(301, 312):
            self.assertLessEqual(width(editor[i].rstrip()), 94, editor[i])
        for i, text in messages("PIPBOY").items():
            if 400 <= i <= 420 or i >= 1000:
                self.assertLessEqual(width(text), 175 if i < 1000 else 350, i)


class FontRepairTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mod = Path(tmp.name) / "Fallout 2/MutantsRising"
        for name in fonts.TARGETS | {ru.VERSION_FILE, "README-RU.txt", "data/SAVEGAME/SLOT01/SAVE.DAT", "ddraw.ini"}:
            path = self.mod / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        marker = patch.object(ru, "VERSION_SHA", ru.digest(ru.VERSION_FILE.encode()))
        marker.start()
        self.addCleanup(marker.stop)

    def test_only_fonts_change_and_repeat_is_safe(self):
        saves = ru.save_hashes(self.mod)
        ru.repair_fonts(self.mod)
        ru.repair_fonts(self.mod)
        backup, = self.mod.parent.glob("MutantsRising-before-fonts-*")
        self.assertEqual(len(fonts.TARGETS), 12)
        for name in fonts.TARGETS:
            self.assertEqual((backup / name).read_bytes(), name.encode())
            self.assertEqual((self.mod / name).read_bytes(), (ru.DATA / "new" / name).read_bytes())
        self.assertEqual(ru.save_hashes(self.mod), saves)
        self.assertEqual((self.mod / "ddraw.ini").read_bytes(), b"ddraw.ini")

    def test_reject_symlink_before_changes(self):
        path = self.mod / "mods/mr/font1.aaf"
        path.unlink()
        path.symlink_to(self.mod / "ddraw.ini")
        with self.assertRaisesRegex(ValueError, "обычного файла"):
            ru.repair_fonts(self.mod)
        self.assertFalse(list(self.mod.parent.glob("MutantsRising-before-fonts-*")))
        self.assertEqual((self.mod / "ddraw.ini").read_bytes(), b"ddraw.ini")

    def test_rollback_if_a_font_cannot_be_replaced(self):
        replace = Path.replace

        def fail_one(path, target):
            if path.name == "font2.aaf" and ".mr-fonts-" in str(path):
                raise OSError("cannot replace font")
            return replace(path, target)

        with patch.object(Path, "replace", fail_one), self.assertRaisesRegex(OSError, "cannot replace font"):
            ru.repair_fonts(self.mod)
        for name in fonts.TARGETS:
            self.assertEqual((self.mod / name).read_bytes(), name.encode())
