// Standalone .NET Framework installer. Uses the user's original ZIP, with no network access.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

[assembly: AssemblyTitle("Mutants Rising RU")]
[assembly: AssemblyDescription("Русификация для Mutants Rising 1.0.3")]
[assembly: AssemblyProduct("Mutants Rising RU")]
[assembly: AssemblyVersion("1.0.3.1")]
[assembly: AssemblyFileVersion("1.0.3.1")]

namespace MutantsRisingRU
{
    internal sealed class Installer
    {
        internal const string Name = "MutantsRising-RU";
        internal const string Root = "MutantsRising/";
        const long ArchiveBytes = 1265668868L;
        const string OriginalHash = "f07443941c89eeeadf4f9cd5db2ade39cad8bf7fd10306ba86b2937f2ac9ce47";
        static readonly Encoding Utf8 = new UTF8Encoding(false, true);
        static readonly Encoding SingleByte = Encoding.GetEncoding(28591);
        static readonly Encoding Russian = Encoding.GetEncoding(1251, EncoderFallback.ExceptionFallback, DecoderFallback.ExceptionFallback);
        static readonly Regex Fields = new Regex(@"\{([0-9]+)\}\{[^}]*\}\{([^}]*)\}", RegexOptions.CultureInvariant);
        readonly Action<int, string> report;
        readonly CancellationToken cancel;
        int previous = -1;

        public Installer(Action<int, string> report, CancellationToken cancel)
        {
            this.report = report;
            this.cancel = cancel;
        }

        static void Check(bool value, string error)
        {
            if (!value) throw new InvalidDataException(error);
        }

        void Status(int percent, string label)
        {
            cancel.ThrowIfCancellationRequested();
            if (percent == previous) return;
            previous = percent;
            report(percent, label);
        }

        static string Hex(byte[] digest)
        {
            return BitConverter.ToString(digest).Replace("-", "").ToLowerInvariant();
        }

        static string Hash(byte[] bytes)
        {
            using (var h = SHA256.Create()) return Hex(h.ComputeHash(bytes));
        }

        void VerifySource(FileStream stream)
        {
            Check(stream.Length == ArchiveBytes, "Размер архива не совпадает. Нужен оригинальный ZIP Mutants Rising 1.0.3.");
            var block = new byte[1024 * 1024];
            using (var h = SHA256.Create())
            {
                int n;
                while ((n = stream.Read(block, 0, block.Length)) > 0)
                {
                    h.TransformBlock(block, 0, n, block, 0);
                    Status((int)(stream.Position * 18 / ArchiveBytes), "Проверяю версию и целостность архива");
                }
                h.TransformFinalBlock(block, 0, 0);
                Check(Hex(h.Hash) == OriginalHash, "Контрольная сумма ZIP не совпадает. Проверьте версию и загрузку.");
            }
            stream.Position = 0;
        }

        static string Safe(string name)
        {
            foreach (string part in name.Split('/'))
            {
                Check(part.Length > 0 && part != "." && part != ".." && !part.EndsWith(" ") && !part.EndsWith(".")
                    && part.IndexOfAny(Path.GetInvalidFileNameChars()) < 0, "Недопустимый путь в архиве.");
            }
            return name;
        }

        static string Inside(string folder, string name)
        {
            string root = Path.GetFullPath(folder).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            string dest = Path.GetFullPath(Path.Combine(root, Safe(name)));
            Check(dest.StartsWith(root, StringComparison.OrdinalIgnoreCase), "Недопустимый путь установки.");
            return dest;
        }

        static byte[] Member(ZipArchive z, string name)
        {
            var entry = z.GetEntry(name);
            Check(entry != null, "Файл не найден в архиве. " + name);
            using (var contents = entry.Open())
            using (var buf = new MemoryStream())
            {
                contents.CopyTo(buf);
                Check(buf.Length == entry.Length, "Не удалось полностью прочитать " + name);
                return buf.ToArray();
            }
        }

        static byte[] Base(ZipArchive original, string name, string from)
        {
            if (from == "new")
            {
                Check(original.GetEntry(Root + name) == null, "Файл уже есть в архиве. " + name);
                return new byte[0];
            }
            if (from == "file") return Member(original, Root + name);
            string[] parts = from.Split(':');
            Check(parts.Length == 3, "Ошибка описания ресурса DAT.");
            var container = Member(original, Root + Safe(parts[0]));
            int pos = int.Parse(parts[1], CultureInfo.InvariantCulture);
            int size = int.Parse(parts[2], CultureInfo.InvariantCulture);
            // Skip the zlib header and Adler-32. The manifest checks the inflated bytes.
            using (var source = new MemoryStream(container, pos + 2, size - 6, false))
            using (var stream = new DeflateStream(source, CompressionMode.Decompress))
            using (var dest = new MemoryStream())
            {
                stream.CopyTo(dest);
                return dest.ToArray();
            }
        }

        static byte[] PatchMessage(byte[] src, byte[] payload)
        {
            // SingleByte preserves the original byte offsets, including non-ASCII comments.
            var matches = Fields.Matches(SingleByte.GetString(src));
            string tsv = SingleByte.GetString(payload);
            const string separator = "\n@@APPEND@@\n";
            int boundary = tsv.IndexOf(separator, StringComparison.Ordinal);
            string rows = boundary >= 0 ? tsv.Substring(0, boundary) : tsv;
            using (var outp = new MemoryStream())
            {
                int pos = 0, last = -1;
                foreach (string line in rows.Split('\n'))
                {
                    if (line.Length == 0) continue;
                    string[] cells = line.Split(new char[] { '\t' }, 3);
                    Check(cells.Length == 3, "Повреждена строка TSV.");
                    int k = int.Parse(cells[0], CultureInfo.InvariantCulture);
                    Check(k > last && k < matches.Count, "Неверная позиция реплики.");
                    Match m = matches[k];
                    Check(m.Groups[1].Value == cells[1], "Неверный номер реплики.");
                    Group value = m.Groups[2];
                    outp.Write(src, pos, value.Index - pos);
                    byte[] replacement = SingleByte.GetBytes(cells[2]);
                    outp.Write(replacement, 0, replacement.Length);
                    pos = value.Index + value.Length;
                    last = k;
                }
                outp.Write(src, pos, src.Length - pos);
                if (boundary >= 0)
                {
                    int tail = boundary + separator.Length;
                    outp.Write(payload, tail, payload.Length - tail);
                }
                return outp.ToArray();
            }
        }

        static byte[] ApplyDelta(byte[] basis, byte[] patch, int expected)
        {
            using (var input = new MemoryStream(patch, false))
            using (var rd = new BinaryReader(input))
            using (var output = new MemoryStream(expected))
            {
                Check(rd.ReadUInt32() == 0x3144524D, "Неизвестная версия бинарной правки.");
                while (input.Position < input.Length)
                {
                    int offset = rd.ReadInt32(), len = rd.ReadInt32();
                    Check(len > 0 && len <= expected - output.Position, "Неверная длина блока.");
                    if (offset == -1)
                    {
                        Check(len <= input.Length - input.Position, "Правка обрывается до конца блока.");
                        output.Write(patch, (int)input.Position, len);
                        input.Position += len;
                    }
                    else
                    {
                        Check(offset >= 0 && offset <= basis.Length - len, "Блок вне исходного файла.");
                        output.Write(basis, offset, len);
                    }
                }
                return output.ToArray();
            }
        }

        public string Warning { get; private set; }

        sealed class Master : IDisposable
        {
            const int Limit = 8 * 1024 * 1024;
            sealed class Entry
            {
                internal byte Flag;
                internal uint Size, Packed, Offset;
            }
            readonly Dictionary<string, Entry> files = new Dictionary<string, Entry>(StringComparer.OrdinalIgnoreCase);
            FileStream file;
            long end;

            public Master(string path)
            {
                if (String.IsNullOrEmpty(path)) return;
                try
                {
                    file = File.OpenRead(path);
                    Index();
                }
                catch (IOException) { Dispose(); }
                catch (InvalidDataException) { Dispose(); }
                catch (UnauthorizedAccessException) { Dispose(); }
                catch (ArgumentException) { Dispose(); }
            }

            public void Dispose()
            {
                if (file != null) file.Dispose();
                file = null;
                files.Clear();
            }

            void Index()
            {
                using (var rd = new BinaryReader(file, SingleByte, true))
                {
                    Check(file.Length >= 12, "DAT2");
                    file.Position = file.Length - 8;
                    uint length = rd.ReadUInt32();
                    end = file.Length - 8 - length;
                    Check(rd.ReadUInt32() == file.Length && end >= 0 && length >= 4 && length <= 32 * 1024 * 1024, "DAT2");
                    file.Position = end;
                    uint count = rd.ReadUInt32();
                    Check(count <= 500000 && count <= length / 18, "DAT2");
                    for (int i = 0; i < count; ++i)
                    {
                        int n = rd.ReadInt32();
                        Check(n > 0 && n <= 1024 && file.Position + n + 13 <= file.Length - 8, "DAT2");
                        string key = SingleByte.GetString(rd.ReadBytes(n)).Replace('\\', '/');
                        if (!key.StartsWith("art/", StringComparison.OrdinalIgnoreCase) || !key.EndsWith(".frm", StringComparison.OrdinalIgnoreCase))
                        {
                            rd.ReadBytes(13);
                            continue;
                        }
                        var entry = new Entry { Flag = rd.ReadByte(), Size = rd.ReadUInt32(), Packed = rd.ReadUInt32(), Offset = rd.ReadUInt32() };
                        files[key] = files.ContainsKey(key) ? null : entry;
                    }
                    Check(file.Position == file.Length - 8, "DAT2");
                }
            }

            public byte[] Get(string key)
            {
                Entry e;
                if (!files.TryGetValue(key, out e) || e == null || e.Flag > 1 || e.Size == 0 || e.Size > Limit ||
                    e.Packed == 0 || e.Packed > Limit || (long)e.Offset + e.Packed > end) return null;
                try
                {
                    file.Position = e.Offset;
                    byte[] data;
                    using (var reader = new BinaryReader(file, SingleByte, true)) data = reader.ReadBytes((int)e.Packed);
                    if (data.Length != e.Packed) return null;
                    if (e.Flag == 0) return e.Size == e.Packed ? data : null;
                    int n = data.Length;
                    if (n < 8 || (data[0] & 15) != 8 || data[0] > 120 || (data[1] & 32) != 0 ||
                        (data[0] * 256 + data[1]) % 31 != 0) return null;
                    byte[] result = new byte[e.Size];
                    using (var input = new MemoryStream(data, 2, n - 6, false))
                    using (var inflate = new DeflateStream(input, CompressionMode.Decompress))
                    {
                        int pos = 0;
                        while (pos < result.Length)
                        {
                            int read = inflate.Read(result, pos, result.Length - pos);
                            if (read == 0) return null;
                            pos += read;
                        }
                        if (inflate.ReadByte() != -1) return null;
                    }
                    uint a = 1, b = 0;
                    foreach (byte value in result) { a = (a + value) % 65521; b = (b + a) % 65521; }
                    uint expected = ((uint)data[n-4] << 24) | ((uint)data[n-3] << 16) | ((uint)data[n-2] << 8) | data[n-1];
                    return ((b << 16) | a) == expected ? result : null;
                }
                catch (IOException) { return null; }
                catch (InvalidDataException) { return null; }
            }
        }

        Dictionary<string, byte[]> Translate(ZipArchive original, string masterPath)
        {
            int skipped = 0, inherited = 0;
            var result = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
            using (var master = new Master(masterPath))
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("patch.zip"))
            using (var patch = new ZipArchive(stream, ZipArchiveMode.Read))
            {
                var lines = Utf8.GetString(Member(patch, "manifest.tsv")).Split('\n');
                int index = 0;
                foreach (var row in lines)
                {
                    Status(19 + 21 * index++ / lines.Length, "Собираю русские тексты и графику");
                    if (row.Length == 0 || row.StartsWith("#")) continue;
                    string[] c = row.Split('\t');
                    Check(c.Length == 7, "Неверный формат манифеста.");
                    string name = Safe(c[0]);
                    try
                    {
                        byte[] src;
                        if (c[2].StartsWith("master:", StringComparison.Ordinal))
                        {
                            inherited++;
                            string key = Safe(c[2].Substring(7));
                            Check(c[1] == "delta" && key.StartsWith("art/", StringComparison.Ordinal)
                                && key.EndsWith(".frm", StringComparison.Ordinal) && name.ToLowerInvariant() == "mods/mr/" + key,
                                "Ошибка ссылки на master.dat.");
                            src = master.Get(key);
                            if (src == null || Hash(src) != c[3]) { skipped++; continue; }
                        }
                        else src = Base(original, name, c[2]);
                        Check(Hash(src) == c[3], "Исходный файл не совпадает.");
                        int length = int.Parse(c[4], CultureInfo.InvariantCulture);
                        Check(length > 0 && length < 32000000, "Недопустимая длина файла.");
                        byte[] data = Member(patch, Safe(c[6]));
                        if (c[1] == "delta") data = ApplyDelta(src, data, length);
                        else if (c[1] == "msg" || c[1] == "text")
                        {
                            data = Russian.GetBytes(Utf8.GetString(data));
                            if (c[1] == "msg") data = PatchMessage(src, data);
                        }
                        else Check(c[1] == "raw", "Неизвестный метод сборки.");
                        Check(data.Length == length && Hash(data) == c[5], "Итоговый файл не совпадает.");
                        result.Add(name, data);
                    }
                    catch (Exception ex)
                    {
                        throw new InvalidDataException(name + " — " + ex.Message, ex);
                    }
                }
            }
            Check(result.Count > 0, "Пустой манифест.");
            if (skipped > 0)
                Warning = "Предупреждение. Пропущено " + skipped + " из " + inherited + " изображений Fallout 2. "
                    + "Файл master.dat отсутствует или отличается. Для полного перевода используйте английскую версию Fallout 2. "
                    + "При проверке укажите --master и путь к master.dat.";
            return result;
        }

        void Expand(ZipArchive original, string folder, Dictionary<string, byte[]> updated)
        {
            long processed = 0, total = 0;
            foreach (var e in original.Entries) total += e.Length;
            byte[] buf = new byte[128 * 1024];
            foreach (var entry in original.Entries)
            {
                Status((int)(41 + processed * 50 / total), "Распаковываю отдельную копию мода");
                string full = entry.FullName;
                Check(full.StartsWith(Root, StringComparison.Ordinal), "Неверная папка в архиве.");
                string name = full.Substring(Root.Length);
                if (name.Length == 0) continue;
                if (name.EndsWith("/"))
                {
                    Directory.CreateDirectory(Inside(folder, name.Substring(0, name.Length - 1)));
                    continue;
                }
                processed += entry.Length;
                if (updated.ContainsKey(name)) continue;
                string path = Inside(folder, name);
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var src = entry.Open())
                using (var target = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    int n;
                    while ((n = src.Read(buf, 0, buf.Length)) > 0)
                    {
                        cancel.ThrowIfCancellationRequested();
                        target.Write(buf, 0, n);
                    }
                    Check(target.Length == entry.Length, "Не удалось записать " + name);
                }
            }
            int i = 0;
            foreach (var item in updated)
            {
                Status(91 + i++ * 9 / updated.Count, "Устанавливаю перевод и проверяю файлы");
                string path = Inside(folder, item.Key);
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var dest = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    dest.Write(item.Value, 0, item.Value.Length);
                Check(Hash(File.ReadAllBytes(path)) == Hash(item.Value), "Ошибка записи. " + item.Key);
            }
        }

        static string GameFolder(string directory)
        {
            Check(!String.IsNullOrWhiteSpace(directory), "Выберите папку Fallout 2.");
            string game = Path.GetFullPath(directory);
            Check(File.Exists(Path.Combine(game, "master.dat")) && File.Exists(Path.Combine(game, "critter.dat")),
                "Выберите папку Fallout 2, в которой лежат master.dat и critter.dat.");
            string dest = Path.Combine(game, Name);
            Check(!Directory.Exists(dest) && !File.Exists(dest),
                "Папка MutantsRising-RU уже существует. Сохраните её вместе с сохранениями под другим именем. Установщик не заменяет прежнюю копию.");
            Check(game.Length < 150, "Слишком длинный путь. Выберите более короткий путь к игре.");
            string drive = Path.GetPathRoot(game);
            if (drive.Length == 3)
                Check(new DriveInfo(drive).AvailableFreeSpace >= 2600000000L, "Для новой копии нужно 2,6 ГБ свободного места.");
            return game;
        }

        public string Run(string archive, string directory, bool verifyOnly, string masterPath = null)
        {
            Check(File.Exists(archive), "Выберите ZIP с оригинальным модом Mutants Rising 1.0.3.");
            string game = verifyOnly ? null : GameFolder(directory);
            Status(0, "Открываю архив");
            using (var stream = new FileStream(archive, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                VerifySource(stream);
                using (var src = new ZipArchive(stream, ZipArchiveMode.Read))
                {
                    var updates = Translate(src, verifyOnly ? masterPath : Path.Combine(game, "master.dat"));
                    if (verifyOnly)
                    {
                        Status(100, Warning == null ? "Все файлы прошли проверку" : "Проверка завершена с предупреждением");
                        return "Проверено файлов — " + updates.Count;
                    }
                    string dest = Path.Combine(game, Name);
                    string staging = Path.Combine(game, ".mr-ru-" + Guid.NewGuid().ToString("N"));
                    Check(!Directory.Exists(staging) && !File.Exists(staging), "Папка установки занята.");
                    Directory.CreateDirectory(staging);
                    bool moved = false;
                    try
                    {
                        Expand(src, staging, updates);
                        cancel.ThrowIfCancellationRequested();
                        Directory.Move(staging, dest);
                        moved = true;
                    }
                    finally
                    {
                        if (!moved && Directory.Exists(staging))
                        {
                            try { Directory.Delete(staging, true); }
                            catch (IOException) { throw new IOException("Осталась временная папка " + staging); }
                            catch (UnauthorizedAccessException) { throw new IOException("Нет доступа к временной папке " + staging); }
                        }
                    }
                    report(100, "Перевод установлен");
                    return dest;
                }
            }
        }
    }
}
