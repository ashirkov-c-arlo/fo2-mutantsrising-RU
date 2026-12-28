using System;
using System.Diagnostics;
using System.Drawing;
using System.Text;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace MutantsRisingRU
{
    internal sealed class Setup : Form
    {
        readonly Color paper = Color.FromArgb(21, 28, 26);
        readonly Color panel = Color.FromArgb(30, 42, 37);
        readonly Color primary = Color.FromArgb(168, 234, 151);
        readonly Color ink = Color.FromArgb(225, 233, 218);
        readonly Color subtle = Color.FromArgb(173, 192, 178);
        readonly Color trim = Color.FromArgb(66, 87, 72);
        readonly Color amber = Color.FromArgb(241, 196, 126);
        readonly float scale;
        readonly TextBox archive, game;
        readonly Button openArchive, openGame, back, start;
        readonly Label detail, percent, step;
        readonly Panel track, fill;
        CancellationTokenSource running;
        string result;

        int D(int n) { return (int)Math.Round(n * scale); }
        T Place<T>(T c, int x, int y, int w, int h) where T : Control
        {
            c.SetBounds(D(x), D(y), D(w), D(h));
            Controls.Add(c);
            return c;
        }
        Font Face(float size, bool bold, bool mono)
        {
            return new Font(mono ? "Consolas" : "Segoe UI", size * scale,
                bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel);
        }
        Label Caption(string text, int x, int y, int w, int h, int font, Color color,
            bool bold = false, bool mono = false)
        {
            var c = new Label { Text = text, AutoSize = false, Font = Face(font, bold, mono),
                ForeColor = color, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false,
                BackColor = Color.Transparent, AutoEllipsis = true };
            return Place(c, x, y, w, h);
        }
        Button ActionButton(string text, int x, int y, int w, int h, bool accent = false)
        {
            Button b = new Button { Text = text, Font = Face(15, true, false), Cursor = Cursors.Hand,
                FlatStyle = FlatStyle.Flat, BackColor = accent ? primary : panel,
                ForeColor = accent ? paper : ink, UseVisualStyleBackColor = false };
            b.FlatAppearance.BorderColor = accent ? primary : trim;
            b.FlatAppearance.MouseOverBackColor = accent ? Color.FromArgb(197, 250, 172) : trim;
            b.FlatAppearance.MouseDownBackColor = accent ? Color.FromArgb(127, 203, 116) : paper;
            return Place(b, x, y, w, h);
        }
        TextBox Entry(string title, int y)
        {
            var holder = Place(new Panel { BackColor = panel }, 32, y, 494, 41);
            var b = new TextBox { Font = Face(15, false, false), BackColor = panel, ForeColor = ink,
                BorderStyle = BorderStyle.None, AccessibleName = title, AllowDrop = true };
            b.SetBounds(D(12), D(10), D(469), D(23));
            b.DragEnter += (s, e) => {
                if (e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy;
            };
            b.DragDrop += (s, e) => {
                var files = e.Data.GetData(DataFormats.FileDrop) as string[];
                if (files != null && files.Length == 1) b.Text = files[0];
            };
            holder.Controls.Add(b);
            holder.Click += (s, e) => b.Focus();
            return b;
        }

        public Setup()
        {
            using (var g = CreateGraphics()) scale = g.DpiX / 96f;
            SuspendLayout();
            AutoScaleMode = AutoScaleMode.None;
            ClientSize = new Size(D(688), D(546));
            Text = "Mutants Rising RU  •  Установка";
            DoubleBuffered = true;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            ShowIcon = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = paper;
            ForeColor = ink;
            Font = Face(15, false, false);
            Caption("FALLOUT 2     /     РУССКАЯ ЛОКАЛИЗАЦИЯ", 30, 17, 510, 22, 14, primary, true, true);
            var version = Caption("ДЛЯ  1.0.0", 532, 17, 124, 22, 14, amber, true, true);
            version.TextAlign = ContentAlignment.MiddleRight;
            Caption("Mutants Rising", 28, 40, 464, 60, 42, ink, true);
            Caption("Перевод текста и графики • Субтитры • Два исправления от авторов мода",
                30, 101, 638, 26, 16, subtle);

            Caption("01   Оригинальный ZIP с модом", 30, 154, 625, 27, 16, ink, true);
            archive = Entry("Архив Mutants Rising 1.0.0", 187);
            openArchive = ActionButton("Обзор…", 538, 187, 118, 41);
            openArchive.Click += PickArchive;

            Caption("02   Папка Fallout 2 с файлами master.dat и critter.dat", 30, 240, 630, 27, 16, ink, true);
            game = Entry("Папка Fallout 2", 272);
            openGame = ActionButton("Обзор…", 538, 272, 118, 41);
            openGame.Click += PickGame;

            detail = Caption("Установим мод в новую папку MutantsRising-RU. Ваша игра и сохранения останутся на месте. Понадобится 2,6 ГБ свободного места.",
                30, 323, 626, 55, 15, subtle);
            track = Place(new Panel { BackColor = trim }, 32, 404, 624, 5);
            fill = new Panel { Dock = DockStyle.Left, BackColor = primary, Width = 0 };
            track.Controls.Add(fill);
            step = Caption("Выберите архив и папку игры", 30, 415, 550, 32, 15, primary, true);
            percent = Caption("0%", 583, 415, 74, 32, 16, primary, true, true);
            percent.TextAlign = ContentAlignment.MiddleRight;
            back = ActionButton("Закрыть", 32, 472, 124, 45);
            back.Click += (s, e) => { if (running == null) Close(); else Stop(); };
            start = ActionButton("Установить перевод", 415, 472, 241, 45, true);
            start.Click += Start;
            AcceptButton = start;
            CancelButton = back;
            FormClosing += (s, e) => { if (running != null) { e.Cancel = true; Stop(); } };
            ResumeLayout(false);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            using (var pen = new Pen(trim, 1))
            {
                e.Graphics.DrawLine(pen, D(32), D(140), D(656), D(140));
                for (int x = 485; x < 652; x += 13)
                    e.Graphics.DrawLine(pen, D(x), D(83), D(x + 9), D(61));
            }
        }

        static string PathText(TextBox field) { return field.Text.Trim().Trim('"'); }
        void PickArchive(object sender, EventArgs e)
        {
            using (var picker = new OpenFileDialog())
            {
                picker.Title = "Оригинальный архив Mutants Rising 1.0.0";
                picker.Filter = "Архив ZIP|*.zip";
                picker.RestoreDirectory = true;
                if (picker.ShowDialog(this) == DialogResult.OK) archive.Text = picker.FileName;
            }
        }
        void PickGame(object sender, EventArgs e)
        {
            using (var picker = new FolderBrowserDialog())
            {
                picker.Description = "Укажите папку Fallout 2 с файлами master.dat и critter.dat";
                picker.ShowNewFolderButton = false;
                if (Directory.Exists(PathText(game))) picker.SelectedPath = PathText(game);
                if (picker.ShowDialog(this) == DialogResult.OK) game.Text = picker.SelectedPath;
            }
        }

        void Stop()
        {
            if (running.IsCancellationRequested) return;
            running.Cancel();
            back.Enabled = false;
            step.Text = "Отменяю установку…";
        }
        void LockInputs(bool locked)
        {
            archive.Enabled = game.Enabled = openGame.Enabled = openArchive.Enabled = !locked;
        }
        void ShowStep(int p, string label)
        {
            step.Text = label;
            percent.Text = p + "%";
            fill.Width = (track.Width * p) / 100;
        }
        async void Start(object sender, EventArgs e)
        {
            if (running != null) return;
            if (result != null)
            {
                try { Process.Start(new ProcessStartInfo(result) { UseShellExecute = true, Verb = "open" }); }
                catch (Exception ex) { MessageBox.Show(this, ex.Message, Text); }
                return;
            }
            string zip = PathText(archive);
            string baseGame = PathText(game);
            running = new CancellationTokenSource();
            LockInputs(true);
            start.Enabled = false;
            back.Text = "Отменить";
            step.ForeColor = primary;
            var job = new Installer((p, info) => BeginInvoke(new Action(() => ShowStep(p, info))), running.Token);
            try
            {
                result = await Task.Run(() => job.Run(zip, baseGame, false));
                ShowStep(100, "Русификация установлена");
                detail.Text = "Запустите fallout2-ce.exe в папке MutantsRising-RU. Оставьте язык english и включите субтитры. Рекомендуем начать новую игру.";
                detail.ForeColor = ink;
                start.Text = "Открыть папку";
                if (job.Warning != null)
                    MessageBox.Show(this, job.Warning, "Mutants Rising RU", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            catch (OperationCanceledException)
            {
                ShowStep(0, "Установка отменена");
            }
            catch (Exception ex)
            {
                ShowStep(0, "Установка не выполнена");
                step.ForeColor = amber;
                MessageBox.Show(this, ex.Message, "Mutants Rising RU", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            finally
            {
                running.Dispose();
                running = null;
                LockInputs(result != null);
                start.Enabled = back.Enabled = true;
                back.Text = "Закрыть";
            }
        }
    }

    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length != 0)
            {
                try
                {
                    Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true });
                    Console.SetError(new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)) { AutoFlush = true });
                    bool verify = (args.Length == 2 || (args.Length == 4 && args[2] == "--master")) && args[0] == "--verify";
                    if (!verify && !(args.Length == 3 && args[0] == "--install")) return 2;
                    var job = new Installer((p, info) => {
                        if (p % 10 == 0) Console.WriteLine("{0}%  {1}", p, info);
                    }, CancellationToken.None);
                    Console.WriteLine(job.Run(args[1], verify ? null : args[2], verify, args.Length == 4 ? args[3] : null));
                    if (job.Warning != null) Console.Error.WriteLine(job.Warning);
                    return 0;
                }
                catch (Exception e)
                {
                    Console.Error.WriteLine(e.Message);
                    return 1;
                }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new Setup());
            return 0;
        }
    }
}
