"""Installation in a Steam library with synthetic game files."""
from pathlib import Path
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
    def test_native_russian_glyphs_use_game_line_height(self):
        path = ru.DATA / "new/mods/mr"
        template = (path / "font1.aaf").read_bytes()
        russian = (path / "font0.aaf").read_bytes()
        height, glyphs = fonts._read(template, True)
        glyphs[0xc0] = (0, [])
        master = {"text/english/font1.aaf": fonts._write(template, glyphs, True),
                  "text/russian/font1.aaf": russian}
        out = fonts.localized_font(master, "font1.aaf", template)
        new_height, merged = fonts._read(out, True)
        self.assertEqual(height, new_height)
        self.assertEqual(merged[0xc0][0], fonts._read(russian, True)[1][0xc0][0])
        self.assertEqual(len(merged[0xc0][1]), height)

    def test_game_metrics_and_cyrillic(self):
        for name in sorted(fonts.NAMES):
            with self.subTest(font=name):
                template = (ru.DATA / "new/mods/mr" / name).read_bytes()
                aaf = name.endswith(".aaf")
                height, glyphs = fonts._read(template, aaf)
                self.assertEqual(fonts._write(template, glyphs, aaf), template)
                self.assertEqual(fonts.localized_font({name: template}, name, b""), template)
                glyphs[ord("A")] = glyphs[ord("Z")]
                for n in fonts.LETTERS.encode("cp1251"):
                    glyphs[n] = (0, [])
                base = fonts._write(template, glyphs, aaf)
                out = fonts.localized_font({name: base}, name, template)
                new_height, merged = fonts._read(out, aaf)
                self.assertEqual(height, new_height)
                self.assertEqual(glyphs[:128], merged[:128])
                self.assertEqual(merged[0xc0], glyphs[ord("A")])
                for n in fonts.LETTERS.encode("cp1251"):
                    self.assertTrue(any(map(any, merged[n][1])), n)
                with self.assertRaises(ValueError):
                    fonts.localized_font({name: template[:2100]}, name, template)
