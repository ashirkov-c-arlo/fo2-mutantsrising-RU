#!/usr/bin/env python3
"""Offline installer and verifier for the Russian Mutants Rising patch. Python 3.9+."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
from zipfile import ZipFile, ZipInfo, BadZipFile, ZIP_DEFLATED
import zlib

import fonts

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "patch"
MANIFEST = DATA / "manifest.tsv"
MOD = "MutantsRising/"
DEST = "MutantsRising-RU"
ORIGINAL_SHA = "f07443941c89eeeadf4f9cd5db2ade39cad8bf7fd10306ba86b2937f2ac9ce47"
ARCHIVE_SIZE = 1265668868
VERSION_FILE = "mods/mr/scripts/gl_ncr_loot_bag.int"
VERSION_SHA = "34dc689d10eabd774f08030cc7f34c7046189d0711dabcb28e9c650188788cd6"
GENDER_SETTINGS = {
    "data/config/game#patch.cfg": (b"dialog", b"gender_words"),
    "ddraw.ini": (b"Misc", b"DialogGenderWords"),
}
GENDER_WORDS = re.compile(rb"<([^<>^{}\r\n]+)\^([^<>^{}\r\n]+)>")
FIELD = re.compile(rb"\{(\d+)\}\{[^}]*\}\{([^}]*)\}")
FORMAT = re.compile(rb"%(?:[-+#0]*\d*(?:\.\d+)?)?[cdiufesxX%]")
APPEND = b"\n@@APPEND@@\n"
META = ("OFL.txt", "README-RU.txt")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def safe(name):
    parts = name.split("/")
    require(all(p not in ("", ".", "..") and not p.endswith((" ", "."))
                and not any(c in p for c in "\x00\\:\t\r\n") for p in parts),
            "Недопустимый путь в архиве " + repr(name))
    return name


@contextmanager
def original(path):
    with open(path, "rb") as stream:
        require(os.fstat(stream.fileno()).st_size == ARCHIVE_SIZE,
                "Нужен оригинальный ZIP Mutants Rising 1.0.3. Размер не совпадает.")
        h = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
        require(h.hexdigest() == ORIGINAL_SHA,
                "Контрольная сумма оригинала не совпадает. Проверьте версию и загрузку.")
        stream.seek(0)
        with ZipFile(stream) as z:
            yield z


def table():
    seen = set()
    missing_fonts = fonts.TARGETS.copy()
    for line in MANIFEST.read_text("utf-8").splitlines():
        if line.startswith("#"):
            continue
        name, mode, base, before, size, after, data = line.split("\t")
        safe(name)
        safe(data)
        require(name.casefold() not in seen, "Повторяется " + name)
        require(mode in ("msg", "text", "raw", "delta"), "Неизвестный метод " + mode)
        seen.add(name.casefold())
        if name in missing_fonts:
            require(mode == "raw" and base == "new", "Неверная запись шрифта " + name)
            missing_fonts.remove(name)
        yield name, mode, base, before, int(size), after, data
    require(not missing_fonts, "В переводе нет полного набора шрифтов.")


def mod_file(source, name):
    if isinstance(source, Path):
        path = source / name
        require(path.resolve() == path and path.is_file(), f"Нет обычного файла {path}")
        return path.read_bytes()
    return source.read(MOD + name)


def baseline(z, name, base):
    if base == "new":
        if not isinstance(z, Path):
            require(MOD + name not in z.NameToInfo, "Файл уже есть в архиве " + name)
        return b""
    if base == "file":
        return mod_file(z, name)
    # A packed member of one of the DAT archives shipped with the original mod.
    dat, offset, packed = base.split(":")
    data = mod_file(z, safe(dat))
    pos, length = int(offset), int(packed)
    require(pos >= 0 and 0 < length <= len(data) - pos, f"Нет ресурса {name} в {dat}")
    # An installed DAT has not passed the release ZIP check.
    decoder = zlib.decompressobj()
    try:
        result = decoder.decompress(data[pos:pos + length], Master.LIMIT)
    except zlib.error as error:
        raise ValueError(f"Повреждён ресурс {name} в {dat}") from error
    require(decoder.eof and not decoder.unused_data, f"Неверный размер ресурса {name} в {dat}")
    return result


def apply_msg(source, payload):
    """Match by ordinal AND id. The game recognizes duplicate ids even in # lines."""
    rows, _, tail = payload.partition(APPEND)
    pieces, pos, last = [], 0, -1
    matches = list(FIELD.finditer(source))
    for line in rows.split(b"\n"):
        if not line:
            continue
        idx, msg_id, value = line.split(b"\t", 2)
        i = int(idx)
        require(last < i < len(matches), "Неверная позиция поля " + str(i))
        m = matches[i]
        require(m[1] == msg_id, "Изменился номер реплики " + str(i))
        require(FORMAT.findall(m[2]) == FORMAT.findall(value), "Изменились подстановки в поле " + str(i))
        require(not any(c in value for c in (b"{", b"}", b"\r", b"\0")), "Ошибка в поле " + str(i))
        pieces.extend((source[pos:m.start(2)], value))
        pos, last = m.end(2), i
    return b"".join(pieces) + source[pos:] + tail


def delta(source, patch):
    require(patch[:4] == b"MRD1", "Неизвестная версия бинарной правки")
    pos, out = 4, bytearray()
    while pos < len(patch):
        offset, length = struct.unpack_from("<II", patch, pos)
        pos += 8
        require(0 < length <= 32000000 and len(out) + length <= 32000000, "Размер блока")
        if offset == 0xFFFFFFFF:
            require(pos + length <= len(patch), "Неполный блок данных")
            out.extend(patch[pos:pos + length])
            pos += length
        else:
            require(offset + length <= len(source), "Блок вне исходного файла")
            out.extend(source[offset:offset + length])
    return bytes(out)


class Master:
    """Fallout 2 DAT2. Only decompress the requested original graphics."""
    LIMIT = 8 * 1024 * 1024

    def __init__(self, path):
        self.path, self.stream, self.files = path, None, {}

    def __enter__(self):
        if self.path is not None:
            try:
                self.stream = open(self.path, "rb")
                self.index()
            except (OSError, ValueError, struct.error):
                self.files.clear()
                self.close()
        return self

    def close(self):
        if self.stream:
            self.stream.close()
            self.stream = None

    def __exit__(self, *exc):
        self.close()

    def index(self):
        f = self.stream
        f.seek(-8, 2)
        length, size = struct.unpack("<II", f.read(8))
        require(size == f.tell() and 4 <= length <= min(size - 8, 32 << 20), "DAT2")
        self.end = size - 8 - length
        f.seek(self.end)
        buf = f.read(length)
        count, = struct.unpack_from("<I", buf)
        require(len(buf) == length and count <= min(500000, length // 18), "DAT2")
        pos = 4
        for _ in range(count):
            n, = struct.unpack_from("<I", buf, pos)
            pos += 4
            require(0 < n <= 1024 and pos + n + 13 <= length, "DAT2")
            key = buf[pos:pos+n].decode("latin1").replace("\\", "/").lower()
            pos += n
            if key.startswith("art/") and key.endswith(".frm"):
                self.files[key] = struct.unpack_from("<BIII", buf, pos) if key not in self.files else None
            pos += 13
        require(pos == length, "DAT2")

    def get(self, key):
        row = self.files.get(key)
        if not row:
            return None
        flag, size, packed, offset = row
        if not (flag <= 1 and 0 < size <= self.LIMIT and 0 < packed <= self.LIMIT
                and offset + packed <= self.end):
            return None
        try:
            self.stream.seek(offset)
            data = self.stream.read(packed)
            if len(data) != packed:
                return None
            if flag:
                dec = zlib.decompressobj()
                data = dec.decompress(data, size + 1)
                if not dec.eof or dec.unused_data:
                    return None
            return data if len(data) == size else None
        except (OSError, zlib.error):
            return None


def master_key(name, base, mode):
    key = safe(base[7:])
    require(mode == "delta" and key.startswith("art/") and key.endswith(".frm")
            and name.lower() == "mods/mr/" + key, "Ошибка ссылки на master.dat")
    return key


def gender_config(data, name):
    """Change only the engine switch in a user-edited config."""
    section, key = GENDER_SETTINGS[name]
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    lines = data.splitlines(keepends=True)
    active, header, found = False, None, False
    for i, line in enumerate(lines):
        group = re.match(rb"\s*\[([^]]+)\]", line)
        if group:
            active = group[1].strip().lower() == section.lower()
            if active:
                header = i
            continue
        label, sep, value = line.partition(b"=")
        if active and sep and label.strip().lower() == key.lower():
            lines[i] = label + sep + re.sub(rb"^([ \t]*)[^;#\s]*", rb"\g<1>1", value, count=1)
            found = True
    if not found:
        if header is None:
            lines.append(newline + b"[" + section + b"]" + newline)
            header = len(lines) - 1
        if not lines[header].endswith(b"\n"):
            lines[header] += newline
        lines.insert(header + 1, key + b"=1" + newline)
    return b"".join(lines)


def assembled(z, refresh=False, master=None, strict=False):
    skipped = total = 0
    with Master(master) as dat:
        for name, mode, base, before, size, after, data in table():
            if isinstance(z, Path):
                require(name.startswith("mods/mr/") or name in GENDER_SETTINGS or name in META,
                        f"Файл вне области перевода: {name}")
                if base != "file":
                    require(not os.path.lexists(z / name), f"Файл уже существует: {name}")
            if base.startswith("master:"):
                total += 1
                src = dat.get(master_key(name, base, mode))
                if src is None or digest(src) != before:
                    require(not (refresh or strict), f"Нужна английская master.dat для файла {name}")
                    skipped += 1
                    continue
            else:
                src = baseline(z, name, base)
                if isinstance(z, Path) and name in GENDER_SETTINGS and digest(src) != before:
                    yield name, gender_config(src, name)
                    continue
            yield name, assemble_one(src, name, mode, before, size, after, data, refresh)
    if skipped:
        print(f"Предупреждение. Пропущено {skipped} из {total} изображений Fallout 2. "
              "Файл master.dat отсутствует или отличается. Для полного перевода используйте "
              "английскую версию Fallout 2 (для --verify и --overlay укажите --master ПУТЬ).",
              file=sys.stderr)


def assemble_one(src, name, mode, before, size, after, data, refresh):
    try:
        require(digest(src) == before, "Исходный файл не совпадает")
        patch = (DATA / data).read_bytes()
        if mode == "delta":
            out = delta(src, patch)
        elif mode in ("msg", "text"):
            encoded = patch.decode("utf-8").encode("cp1251")
            out = apply_msg(src, encoded) if mode == "msg" else encoded
        else:
            out = patch
        if not refresh:
            require(len(out) == size and digest(out) == after, "Итоговый файл не совпадает")
    except (ValueError, KeyError, OSError, zlib.error, struct.error) as error:
        raise ValueError(f"{name} — {error}") from error
    return out


def store(z, name, data):
    info = ZipInfo(name, (2026, 12, 31, 0, 0, 0))
    info.compress_type = ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    z.writestr(info, data, compresslevel=9)


def create_zip(target, entries):
    target = target.absolute()
    require(not os.path.lexists(target), f"Архив уже существует — {target}")
    n = 0
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".mr-ru-") as work:
        tmp = Path(work) / "build.zip"
        with ZipFile(tmp, "w") as archive:
            for name, data in entries:
                store(archive, safe(name), data)
                n += 1
        with ZipFile(tmp) as archive:
            require(archive.testzip() is None, "Ошибка проверки архива")
        # Hard linking fails instead of replacing a concurrently created target.
        try:
            os.link(tmp, target)
        except OSError:
            with tmp.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
    print(f"Готово. Файлов в архиве — {n}. {target}")


def bundle():
    yield "manifest.tsv", MANIFEST.read_bytes()
    for data in sorted({row[-1] for row in table()}):
        yield data, (DATA / data).read_bytes()


def game_master(game):
    files = {p.name.lower(): p for p in game.iterdir() if p.is_file()}
    for name in ("master.dat", "critter.dat"):
        require(name in files, f"В папке Fallout 2 отсутствует {name}")
    return files["master.dat"]


def save_hashes(folder):
    hashes = {}
    for data in folder.iterdir():
        if data.name.lower() != "data" or not data.is_dir():
            continue
        for saves in data.iterdir():
            if saves.name.lower() != "savegame":
                continue
            require(not data.is_symlink() and not saves.is_symlink() and saves.is_dir(),
                    f"Нужна отдельная копия сохранений. Проверьте {saves}")
            for path in saves.rglob("*"):
                require(not path.is_symlink(), f"Ссылка в папке сохранений: {path}")
                if path.is_file():
                    hashes[path.relative_to(folder)] = digest(path.read_bytes())
    return hashes


def installed_mod(mod):
    require(mod.is_dir() and not mod.is_symlink(), "Укажите папку установленного MutantsRising.")
    mod = mod.resolve()
    require((mod / VERSION_FILE).is_file() and digest(mod_file(mod, VERSION_FILE)) == VERSION_SHA,
            "Нужна папка Mutants Rising 1.0.3, не папка Fallout 2.")
    return mod


def repair_fonts(mod):
    mod = installed_mod(mod)
    require((mod / "README-RU.txt").is_file(), "В этой папке нет установленного перевода.")
    originals = {name: mod_file(mod, name) for name in fonts.TARGETS}
    replacements = {}
    for name, mode, base, before, size, after, data in table():
        if name in fonts.TARGETS:
            replacements[name] = assemble_one(b"", name, mode, before, size, after, data, False)
    if originals == replacements:
        print("Шрифт «Мохаве» уже установлен.")
        return

    backup = Path(tempfile.mkdtemp(dir=mod.parent, prefix=mod.name + "-before-fonts-"))
    print(f"Резервная копия шрифтов: {backup}", flush=True)
    with tempfile.TemporaryDirectory(dir=mod, prefix=".mr-fonts-") as tmp:
        stage = Path(tmp)
        for name, data in replacements.items():
            (backup / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mod / name, backup / name)
            require((backup / name).read_bytes() == originals[name], "Шрифт изменился: " + name)
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            (stage / name).write_bytes(data)
            require((stage / name).read_bytes() == data, "Ошибка записи " + name)
        replaced = []
        try:
            for name in replacements:
                (stage / name).replace(mod / name)
                replaced.append(name)
        except BaseException:
            for name in replaced:
                (backup / name).replace(mod / name)
            raise
    print("Шрифт «Мохаве» установлен. Запустите игру заново.")


def install_in_place(mod, gender=None):
    mod = installed_mod(mod)
    master = game_master(mod.parent)
    require(not (mod / "README-RU.txt").exists(),
            "Перевод уже установлен. Для замены шрифта укажите --repair-fonts вместо --in-place.")
    require(shutil.disk_usage(mod.parent).free >= 2600000000, "Для копии нужно не менее 2,6 ГБ.")
    print("Проверяю исходные файлы и собираю перевод…", flush=True)
    translated = dict(assembled(mod, master=master))
    with tempfile.TemporaryDirectory(dir=mod.parent, prefix=".mr-ru-") as tmp:
        stage = Path(tmp) / mod.name
        print("Копирую игру вместе с сохранениями…", flush=True)
        shutil.copytree(mod, stage, symlinks=True)
        for name, data in translated.items():
            path = stage / name
            require(path.resolve() == path, f"Символьная ссылка в пути {name}")
            if gender and name.lower().startswith("mods/mr/text/english/dialog/"):
                data = GENDER_WORDS.sub(rb"\1" if gender == "male" else rb"\2", data)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            require(path.read_bytes() == data, "Ошибка записи " + name)
        require(save_hashes(stage) == save_hashes(mod), "Сохранения изменились. Закройте игру и повторите установку.")
        # Keep the original outside the temporary tree, even if activation fails.
        backup = Path(tempfile.mkdtemp(dir=mod.parent, prefix=mod.name + "-before-RU-")) / mod.name
        print(f"Резервная копия: {backup}", flush=True)
        mod.rename(backup)
        try:
            stage.rename(mod)
        except BaseException:
            backup.rename(mod)
            raise
    print(f"Перевод со шрифтом «Мохаве» установлен: {mod}. Запускайте игру прежним способом.")


def install(z, game):
    game = game.resolve()
    master = game_master(game)
    dest = game / DEST
    require(not os.path.lexists(dest), f"{dest} уже существует. Сохраните копию отдельно.")
    require(shutil.disk_usage(game).free >= 2600000000, "Освободите 2,6 ГБ на диске.")
    print("Собираю русификацию и проверяю файлы…", flush=True)
    localized = dict(assembled(z, master=master))
    count = len(localized)
    with tempfile.TemporaryDirectory(dir=game, prefix=".mr-ru-") as tmp:
        work = Path(tmp) / DEST
        work.mkdir()
        print("Распаковываю оригинал в отдельную папку…", flush=True)
        for entry in z.infolist():
            require(entry.filename.startswith(MOD), "Неизвестный корень в ZIP")
            name = entry.filename[len(MOD):]
            if not name:
                continue
            if entry.is_dir():
                (work / safe(name[:-1])).mkdir(parents=True, exist_ok=True)
            elif name not in localized:
                path = work / safe(name)
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(entry) as src, path.open("xb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
        for name, data in localized.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as f:
                f.write(data)
            require(path.read_bytes() == data, "Ошибка записи " + name)
        require(not os.path.lexists(dest), f"Папка уже существует — {dest}")
        work.rename(dest)
    print(f"Перевод со шрифтом «Мохаве» установлен. Русифицировано файлов — {count}. "
          f"Запуск из {dest / 'fallout2-ce.exe'}")


def refresh_manifest(z, master=None):
    rows = list(table())
    header = MANIFEST.read_bytes().split(b"\n", 1)[0].decode("utf-8")
    lines = [header]
    for row, (name, data) in zip(rows, assembled(z, refresh=True, master=master)):
        lines.append("\t".join((*row[:4], str(len(data)), digest(data), row[-1])))
    tmp = MANIFEST.with_suffix(".tmp")
    with tmp.open("xb") as f:
        f.write(("\n".join(lines) + "\n").encode("utf-8"))
    os.replace(tmp, MANIFEST)
    print("Контрольные суммы локальных правок обновлены.")


def main():
    parser = argparse.ArgumentParser(description="Русификация Mutants Rising 1.0.3")
    parser.add_argument("archive", nargs="?", type=Path, help="Оригинальный архив мода")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--in-place", type=Path, metavar="MOD",
                         help="Установить перевод поверх MutantsRising и сохранить оригинал")
    actions.add_argument("--repair-fonts", type=Path, metavar="MOD",
                         help="Установить только шрифт «Мохаве» для действующего перевода")
    actions.add_argument("--game", type=Path, help="Папка Fallout 2 с master.dat и critter.dat")
    actions.add_argument("--overlay", type=Path, help="Создать ZIP перевода для ручной установки")
    actions.add_argument("--verify", action="store_true", help="Собрать и проверить в памяти")
    actions.add_argument("--bundle", type=Path, help="Собрать ресурс для Windows-установщика")
    actions.add_argument("--refresh", action="store_true", help="Для редакторов. Пересчитать манифест")
    parser.add_argument("--master", type=Path, help="Английский master.dat для --overlay, --verify и --refresh")
    parser.add_argument("--gender", choices=("male", "female"),
                        help="Только для --in-place: задать род героя, если движок не выбирает его сам")
    args = parser.parse_args()
    if args.repair_fonts:
        if args.archive or args.master or args.gender:
            parser.error("Для --repair-fonts укажите только папку мода.")
        repair_fonts(args.repair_fonts)
        return
    if args.in_place:
        if args.archive or args.master:
            parser.error("Для --in-place укажите только папку мода, без ZIP и --master.")
        install_in_place(args.in_place, args.gender)
        return
    if args.gender:
        parser.error("--gender применим только с --in-place.")
    if args.master and (args.game or args.bundle):
        parser.error("--master применим только к --overlay, --verify и --refresh.")
    if args.bundle:
        create_zip(args.bundle, bundle())
        return
    if not args.archive:
        parser.error("Укажите оригинальный ZIP версии 1.0.3.")
    with original(args.archive) as z:
        if args.game:
            install(z, args.game)
        elif args.overlay:
            create_zip(args.overlay, ((n if n in META else MOD + n, d) for n, d in assembled(z, master=args.master)))
        elif args.refresh:
            refresh_manifest(z, args.master)
        else:
            count = sum(1 for _ in assembled(z, master=args.master))
            print(f"Проверено файлов — {count}. Контрольные суммы проверенных файлов совпадают.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, BadZipFile) as exc:
        sys.exit(f"Ошибка установки. {exc}")
    except KeyboardInterrupt:
        sys.exit("Установка отменена.")
