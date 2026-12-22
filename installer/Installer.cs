// Українізатор Moon Sweepers. Збірка: build.ps1 (компілятор csc.exe вже є в кожній Windows, залежностей немає).
// Чужих файлів гри в програмі немає: лише переклад. Вона вписує його у файли, які вже стоять у гравця.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Українізатор Moon Sweepers")]
[assembly: AssemblyProduct("Українізатор Moon Sweepers")]
[assembly: AssemblyVersion(Info.Version)]
[assembly: AssemblyFileVersion(Info.Version)]

static class Info
{
    public const string Version = "1.0.1";
    public const string AppId = "5335510";
}

static class T   // усі написи програми лежать у strings.json
{
    static readonly Dictionary<string, object> all = Patcher.Json("strings.json");
    public static string Get(string key) { return (string)all[key]; }
    public static string Get(string key, object x) { return Get(key).Replace("{0}", x.ToString()); }
}

class PatchError : Exception { public PatchError(string m) : base(m) { } }

class Part { public long At; public byte[] Data; public Part(long at, byte[] d) { At = at; Data = d; } }

class Patcher
{
    static readonly byte[] Mark = Encoding.ASCII.GetBytes("# Moon Sweepers UA ");
    static readonly string[] Docs = { "PlayerContract.russian", "Amendment.russian", "Slides.russian", "IntroSlides.russian" };
    static readonly string[] Fonts = { "Jost-61128", "Jost-61136" };
    static readonly UTF8Encoding Utf = new UTF8Encoding(false, true);
    static string Verify { get { return " " + T.Get("verify"); } }

    readonly string assets, backup, meta, metaOrig;
    public readonly List<string> Notes = new List<string>();
    public Action<string> Say = delegate { };

    public Patcher(string game)
    {
        string data = Path.Combine(game, "MoonSweepers_Data");
        assets = Path.Combine(data, "resources.assets");
        backup = assets + ".ua-backup";
        meta = Path.Combine(data, "il2cpp_data", "Metadata", "global-metadata.dat");
        metaOrig = meta + ".orig";
    }

    public static bool IsGame(string dir)
    {
        return !string.IsNullOrEmpty(dir) && File.Exists(Path.Combine(dir, "MoonSweepers_Data", "resources.assets"));
    }

    // ---------- дані всередині програми ----------
    static byte[] Res(string name)
    {
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using (var m = new MemoryStream()) { s.CopyTo(m); return m.ToArray(); }
    }

    public static Dictionary<string, object> Json(string name)
    {
        return new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.Deserialize<Dictionary<string, object>>(Utf.GetString(Res(name)));
    }

    // ---------- пошук ----------
    static List<int> FindAll(byte[] b, byte[] n)   // Boyer-Moore-Horspool
    {
        var hits = new List<int>();
        var skip = new int[256];
        int last = n.Length - 1;
        for (int i = 0; i < 256; i++) skip[i] = n.Length;
        for (int i = 0; i < last; i++) skip[n[i]] = last - i;
        for (int p = 0; p <= b.Length - n.Length; p += skip[b[p + last]])
        {
            int j = last;
            while (j >= 0 && b[p + j] == n[j]) j--;
            if (j < 0) hits.Add(p);
        }
        return hits;
    }

    // TextAsset: u32 довжина імені, ім'я (вирівняне до 4), u32 довжина тексту, текст
    static bool FindText(byte[] b, string name, out int at, out int size)
    {
        byte[] n = Encoding.ASCII.GetBytes(name);
        byte[] head = BitConverter.GetBytes(n.Length).Concat(n).Concat(new byte[(4 - n.Length % 4) % 4]).ToArray();
        int count = 0; at = size = 0;
        foreach (int i in FindAll(b, head))
        {
            int a = i + head.Length;
            if (i % 4 != 0 || a + 4 > b.Length) continue;
            int s = BitConverter.ToInt32(b, a);
            if (s <= 200 || s >= 3000000 || a + 4 + (long)s > b.Length || Array.IndexOf(b, (byte)0, a + 4, s) >= 0) continue;
            at = a + 4; size = s; count++;
        }
        return count == 1;
    }

    // ---------- каталог (gettext) ----------
    static string Unq(string s)
    {
        return Regex.Replace(s, @"\\(.)", m => { char c = m.Groups[1].Value[0]; return c == 'n' ? "\n" : c == 't' ? "\t" : c == 'r' ? "\r" : c.ToString(); });
    }

    static string Q(string s)
    {
        return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", "\\n").Replace("\t", "\\t").Replace("\r", "\\r");
    }

    static readonly Regex Field = new Regex("^(msgctxt|msgid|msgstr) \"(.*)\"$"), More = new Regex("^\"(.*)\"$");

    static string Key(string block, out string english)   // null: у блоці немає рядка
    {
        var e = new Dictionary<string, string>(); string key = null;
        foreach (string raw in block.Split('\n'))
        {
            string line = raw.TrimEnd('\r');
            if (line.Trim() == "" || line.StartsWith("#", StringComparison.Ordinal)) continue;
            Match m = Field.Match(line);
            if (m.Success) { key = m.Groups[1].Value; e[key] = Unq(m.Groups[2].Value); continue; }
            m = More.Match(line);
            if (!m.Success || key == null) throw new PatchError(T.Get("newversion"));
            e[key] += Unq(m.Groups[1].Value);
        }
        english = null;
        if (!e.TryGetValue("msgid", out english)) return null;
        string ctx; e.TryGetValue("msgctxt", out ctx);
        return (ctx ?? "") + "\x04" + english;
    }

    byte[] Catalog(string text, int size)
    {
        Dictionary<string, object> uk = Json("uk.json");
        var seen = new HashSet<string>(); var blocks = new List<string>(); int missing = 0;
        foreach (string b in text.Split(new[] { "\n\n" }, StringSplitOptions.None))
        {
            string block = b, en, k = Key(b, out en);
            if (k != null)
            {
                object ua; seen.Add(k);
                if (!uk.TryGetValue(k, out ua)) { ua = en; missing++; }
                block = b.Substring(0, b.IndexOf("msgstr \"", StringComparison.Ordinal)) + "msgstr \"" + Q((string)ua) + "\"";
            }
            blocks.Add(block);
        }
        if (seen.Count < 1000) throw new PatchError(T.Get("newversion"));
        if (missing > 0) Notes.Add(T.Get("missing", missing));
        foreach (var p in uk.Where(p => !seen.Contains(p.Key)))   // рядки, які розробники забули внести в каталог
        {
            string[] k = p.Key.Split('\x04');
            blocks.Add((k[0] != "" ? "msgctxt \"" + Q(k[0]) + "\"\n" : "") + "msgid \"" + Q(k[1]) + "\"\nmsgstr \"" + Q((string)p.Value) + "\"");
        }
        string t = string.Join("\n\n", blocks.Select(x => x.Trim('\n')).Where(x => x != "")) + "\n\n";
        if (Utf.GetByteCount(t) + Mark.Length > size)
            t = string.Join("\n", t.Split('\n').Where(l => !l.StartsWith("#", StringComparison.Ordinal)));
        byte[] body = Utf.GetBytes(t).Concat(Mark).ToArray();
        if (body.Length > size) throw new PatchError(T.Get("newversion"));
        return Pad(body, size, (byte)'#');
    }

    static byte[] Pad(byte[] b, int size, byte with)
    {
        var r = new byte[size];
        Buffer.BlockCopy(b, 0, r, 0, b.Length);
        for (int i = b.Length; i < size; i++) r[i] = with;
        return r;
    }

    // Каталог завжди перший: у ньому мітка, тож обірваний запис не сплутати з чистим файлом
    List<Part> Build(byte[] g)
    {
        var parts = new List<Part>(); int at, size;
        if (!FindText(g, "russian", out at, out size)) throw new PatchError(T.Get("newversion"));
        string text = Utf.GetString(g, at, size);
        if (text.Count(c => "іїєґ".IndexOf(c) >= 0) > 1000) throw new PatchError(T.Get("foreign") + Verify);
        parts.Add(new Part(at, Catalog(text, size)));
        foreach (string d in Docs)
        {
            byte[] ua = Utf.GetBytes(Utf.GetString(Res(d)).Replace("\r\n", "\n").TrimEnd('\n'));
            if (!FindText(g, d, out at, out size) || ua.Length > size) { Notes.Add(T.Get("doc", d.Replace(".russian", ""))); continue; }
            if (ua.Length < size) ua = Pad(ua.Concat(new[] { (byte)'\n' }).ToArray(), size, (byte)' ');
            parts.Add(new Part(at, ua));
        }
        foreach (string f in Fonts)
        {
            List<int> hit = FindAll(g, Res(f + ".orig"));
            if (hit.Count == 0) Notes.Add(T.Get("font"));
            else parts.Add(new Part(hit[0], Res(f + ".ua")));
        }
        // прапор у меню мов: картинка «russian» показує пікселі прапора України, який у грі вже є (стоїть на Місяці)
        int ru = Texture(g, "russian"), uaFlag = Texture(g, "ua");
        var flag = new byte[132]; Buffer.BlockCopy(g, uaFlag, flag, 0, 132);
        parts.Add(new Part(ru, flag));
        return parts;
    }

    // Texture2D: ім'я (вирівняне до 4), далі 132 байти полів, у кінці шлях до файлу з пікселями
    static int Texture(byte[] b, string name)
    {
        byte[] n = Encoding.ASCII.GetBytes(name), tail = BitConverter.GetBytes(21).Concat(Encoding.ASCII.GetBytes("resources.assets.resS\0\0\0")).ToArray();
        byte[] head = BitConverter.GetBytes(n.Length).Concat(n).Concat(new byte[(4 - n.Length % 4) % 4]).ToArray();
        List<int> hits = FindAll(b, head).Where(i => i % 4 == 0 && i + head.Length + 132 <= b.Length).Select(i => i + head.Length)
            .Where(at => Enumerable.Range(0, tail.Length).All(j => b[at + 132 - tail.Length + j] == tail[j])).ToList();
        if (hits.Count != 1) throw new PatchError(T.Get("newversion"));
        return hits[0];
    }

    // ---------- написи з коду гри (global-metadata.dat) ----------
    static List<byte[]> Literals(byte[] b, out int off, out int data)
    {
        off = BitConverter.ToInt32(b, 8); int size = BitConverter.ToInt32(b, 12), count = BitConverter.ToInt32(b, 16);
        data = BitConverter.ToInt32(b, 20); int dsize = BitConverter.ToInt32(b, 24);
        var bad = new PatchError("metadata");
        if (count < 2 || size != (long)count * 4 || data != off + size || (long)data + dsize > b.Length) throw bad;
        var r = new List<byte[]>(count); int prev = BitConverter.ToInt32(b, off);
        if (prev != 0) throw bad;
        for (int i = 1; i < count; i++)
        {
            int p = BitConverter.ToInt32(b, off + i * 4);
            if (p < prev || p > dsize) throw bad;
            var s = new byte[p - prev]; Buffer.BlockCopy(b, data + prev, s, 0, s.Length); r.Add(s); prev = p;
        }
        return r;
    }

    static string Latin(byte[] b) { return Encoding.GetEncoding(28591).GetString(b); }   // байти як ключ словника

    static bool MetaPatched(byte[] b)
    {
        int x, y; string ua = Latin(Utf.GetBytes("Українська"));
        return Literals(b, out x, out y).Any(l => l.Length == ua.Length && Latin(l) == ua);
    }

    static byte[] BuildMeta(byte[] b)
    {
        int off, data; List<byte[]> lits = Literals(b, out off, out data);
        var at = new Dictionary<string, int>();
        for (int i = 0; i < lits.Count; i++) at[Latin(lits[i])] = i;
        var res = new List<byte[]>(lits); var code = Json("code.json"); int j;
        foreach (var p in (Dictionary<string, object>)code["texts"])
            if (at.TryGetValue(Latin(Utf.GetBytes(p.Key)), out j)) res[j] = Utf.GetBytes((string)p.Value);
        int need = res.Sum(x => x.Length) - lits.Sum(x => x.Length);
        foreach (string d in ((System.Collections.IEnumerable)code["donors"]).Cast<string>())   // місце беремо в довгих службових текстів рушія
        {
            byte[] raw = Utf.GetBytes(d);
            if (need <= 0 || !at.TryGetValue(Latin(raw), out j)) continue;
            int cut = Math.Min(need, raw.Length - 20);
            res[j] = raw.Take(raw.Length - cut).ToArray(); need -= cut;
        }
        if (need > 0) throw new PatchError("metadata");
        int n = res.Count - 1;
        if (need < 0) res[n] = Pad(res[n], res[n].Length - need, (byte)' ');
        var o = (byte[])b.Clone(); int pos = 0;
        for (int i = 0; i < res.Count; i++)
        {
            Buffer.BlockCopy(res[i], 0, o, data + pos, res[i].Length); pos += res[i].Length;
            Buffer.BlockCopy(BitConverter.GetBytes(pos), 0, o, off + (i + 1) * 4, 4);
        }
        Literals(o, out off, out data);
        return o;
    }

    // ---------- резервна копія: лише змінені шматки й SHA-256 цілого файлу ----------
    static byte[] Sha(byte[] b) { using (var h = new SHA256Cng()) return h.ComputeHash(b); }

    void SaveBackup(byte[] original, List<Part> parts)
    {
        string tmp = backup + ".tmp";
        using (var w = new BinaryWriter(File.Create(tmp)))
        {
            w.Write("MSUA1"); w.Write((long)original.Length); w.Write(Sha(original)); w.Write(parts.Count);
            foreach (Part p in parts) { w.Write(p.At); w.Write(p.Data.Length); w.Write(original, (int)p.At, p.Data.Length); }
        }
        if (File.Exists(backup)) File.Delete(backup);
        File.Move(tmp, backup);
    }

    List<Part> LoadBackup(byte[] current)   // повертає в current оригінал; помилка, якщо він не збігся
    {
        var parts = new List<Part>();
        using (var r = new BinaryReader(File.OpenRead(backup)))
        {
            if (r.ReadString() != "MSUA1" || r.ReadInt64() != current.Length) throw new PatchError(T.Get("stale") + Verify);
            byte[] sha = r.ReadBytes(32);
            for (int n = r.ReadInt32(); n > 0; n--)
            {
                long at = r.ReadInt64(); byte[] d = r.ReadBytes(r.ReadInt32());
                Buffer.BlockCopy(d, 0, current, (int)at, d.Length); parts.Add(new Part(at, d));
            }
            if (!Sha(current).SequenceEqual(sha)) throw new PatchError(T.Get("changed") + Verify);
        }
        return parts;
    }

    static bool Patched(byte[] g)
    {
        int at, size;
        if (!FindText(g, "russian", out at, out size)) return false;
        int end = at + size; while (end > at && g[end - 1] == '#') end--;
        return end - Mark.Length >= at && Enumerable.Range(0, Mark.Length).All(i => g[end - Mark.Length + i] == Mark[i]);
    }

    public bool LooksInstalled()   // швидко, без читання всього файлу
    {
        try
        {
            using (var r = new BinaryReader(File.OpenRead(backup)))
            using (var f = File.OpenRead(assets))
            {
                r.ReadString(); if (r.ReadInt64() != f.Length) return false;
                r.ReadBytes(36); long at = r.ReadInt64(); var tail = new byte[r.ReadInt32()];
                f.Position = at; for (int n = 0, k; n < tail.Length && (k = f.Read(tail, n, tail.Length - n)) > 0; n += k) { }
                return FindAll(tail, Mark).Count > 0;
            }
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    static void CheckClosed()
    {
        if (Process.GetProcessesByName("MoonSweepers").Length > 0) throw new PatchError(T.Get("closegame"));
    }

    void Write(List<Part> parts)
    {
        using (var f = new FileStream(assets, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
        {
            foreach (Part p in parts) { f.Position = p.At; f.Write(p.Data, 0, p.Data.Length); }
            f.Flush(true);
        }
    }

    public void Install()
    {
        CheckClosed();
        Say(T.Get("reading"));
        byte[] g = File.ReadAllBytes(assets);
        if (Patched(g))
        {
            if (File.Exists(backup)) LoadBackup(g);
            else if (File.Exists(assets + ".orig") && new FileInfo(assets + ".orig").Length == g.Length) g = File.ReadAllBytes(assets + ".orig");
            else throw new PatchError(T.Get("nobackup") + Verify);
        }
        Say(T.Get("preparing"));
        List<Part> parts = Build(g);
        byte[] m = null;
        try
        {
            m = File.ReadAllBytes(meta);
            if (!MetaPatched(m)) { byte[] ready = BuildMeta(m); File.Copy(meta, metaOrig, true); m = ready; }
            else m = BuildMeta(File.ReadAllBytes(metaOrig));
        }
        catch (Exception e)
        {
            if (!(e is PatchError || e is FileNotFoundException || e is ArgumentException)) throw;
            m = null; Notes.Add(T.Get("units"));
        }
        Say(T.Get("backup"));
        SaveBackup(g, parts);
        Say(T.Get("writing"));
        Write(parts);
        if (m != null) File.WriteAllBytes(meta, m);
    }

    public void Restore()
    {
        CheckClosed();
        Say(T.Get("restoring"));
        if (!File.Exists(backup)) throw new PatchError(T.Get("nobackup") + Verify);
        byte[] g = File.ReadAllBytes(assets);
        if (Patched(g)) Write(LoadBackup(g));   // якщо гра оновилася, файл уже чистий
        if (File.Exists(metaOrig))
        {
            byte[] m = File.ReadAllBytes(meta);
            if (MetaPatched(m)) File.Copy(metaOrig, meta, true);
            File.Delete(metaOrig);
        }
        File.Delete(backup);
    }
}

static class Steam
{
    public static string FindGame()
    {
        var roots = new List<string>();
        foreach (var k in new[] { Tuple.Create(@"HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"), Tuple.Create(@"HKEY_CURRENT_USER\Software\Valve\Steam", "SteamPath") })
        {
            var p = Registry.GetValue(k.Item1, k.Item2, null) as string;
            if (!string.IsNullOrEmpty(p)) roots.Add(p.Replace('/', '\\'));
        }
        foreach (string r in roots.ToArray())
        {
            string vdf = Path.Combine(r, "steamapps", "libraryfolders.vdf");
            if (File.Exists(vdf))
                foreach (Match m in Regex.Matches(File.ReadAllText(vdf), "\"path\"\\s+\"([^\"]+)\"")) roots.Add(m.Groups[1].Value.Replace(@"\\", @"\"));
        }
        foreach (string r in roots)
        {
            string acf = Path.Combine(r, "steamapps", "appmanifest_" + Info.AppId + ".acf");
            if (!File.Exists(acf)) continue;
            Match m = Regex.Match(File.ReadAllText(acf), "\"installdir\"\\s+\"([^\"]+)\"");
            string dir = Path.Combine(r, "steamapps", "common", m.Success ? m.Groups[1].Value : "Moon Sweepers");
            if (Patcher.IsGame(dir)) return dir;
        }
        return null;
    }
}

class MainForm : Form
{
    static readonly Color Bg = Color.FromArgb(17, 20, 30), Panel2 = Color.FromArgb(28, 33, 47), Fg = Color.FromArgb(240, 242, 247),
        Dim = Color.FromArgb(160, 168, 186), Yellow = Color.FromArgb(255, 213, 61), Blue = Color.FromArgb(58, 134, 255);
    readonly Label path = new Label(), status = new Label();
    readonly Button install = new Button(), restore = new Button(), browse = new Button(), play = new Button();
    readonly ProgressBar bar = new ProgressBar();
    readonly float k;
    string game;

    public MainForm(string dir)
    {
        AutoScaleMode = AutoScaleMode.None;
        using (Graphics g = CreateGraphics()) k = g.DpiX / 96f;   // шрифти Windows збільшує сама, розміри рахуємо тут
        Text = T.Get("title");
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = At(0, 0, 560, 372).Size; FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen; BackColor = Bg; ForeColor = Fg; Font = new Font("Segoe UI", 10f);

        Controls.Add(new Panel { BackColor = Blue, Bounds = At(0, 0, 560, 4) });
        Controls.Add(new Panel { BackColor = Yellow, Bounds = At(0, 4, 560, 4) });
        Controls.Add(new Label { Text = T.Get("title"), Font = new Font("Segoe UI Semibold", 19f), Bounds = At(26, 26, 510, 42) });
        Controls.Add(new Label { Text = T.Get("subtitle"), ForeColor = Dim, Bounds = At(29, 68, 500, 24) });

        var box = new Panel { BackColor = Panel2, Bounds = At(28, 108, 504, 62) };
        box.Controls.Add(new Label { Text = T.Get("folder"), ForeColor = Dim, Font = new Font("Segoe UI", 8.5f), Bounds = At(12, 8, 300, 18) });
        path.Bounds = At(12, 28, 380, 24); path.AutoEllipsis = true; box.Controls.Add(path);
        Style(browse, T.Get("change"), At(404, 16, 88, 30), Bg, Fg); box.Controls.Add(browse); Controls.Add(box);

        status.Bounds = At(28, 184, 504, 88); Controls.Add(status);
        bar.Bounds = At(28, 278, 504, 6); bar.Style = ProgressBarStyle.Marquee; bar.Visible = false; Controls.Add(bar);
        Style(install, T.Get("install"), At(28, 302, 210, 44), Yellow, Color.FromArgb(20, 20, 20)); install.Font = new Font("Segoe UI Semibold", 11f); Controls.Add(install);
        Style(restore, T.Get("restore"), At(250, 302, 160, 44), Panel2, Fg); Controls.Add(restore);
        Style(play, T.Get("play"), At(422, 302, 110, 44), Panel2, Fg); Controls.Add(play);

        browse.Click += delegate { Browse(); };
        install.Click += delegate { Run(false); };
        restore.Click += delegate { Run(true); };
        play.Click += delegate { Process.Start("steam://rungameid/" + Info.AppId); };
        SetGame(dir ?? Steam.FindGame());
    }

    Rectangle At(int x, int y, int w, int h) { return new Rectangle((int)(x * k), (int)(y * k), (int)(w * k), (int)(h * k)); }

    static void Style(Button b, string t, Rectangle r, Color back, Color fore)
    {
        b.Text = t; b.Bounds = r; b.BackColor = back; b.ForeColor = fore; b.FlatStyle = FlatStyle.Flat; b.FlatAppearance.BorderSize = 0; b.Cursor = Cursors.Hand;
    }

    void SetGame(string dir)
    {
        game = dir; bool ok = Patcher.IsGame(dir), done = ok && new Patcher(dir).LooksInstalled();
        path.Text = ok ? dir : "—";
        install.Text = T.Get(done ? "update" : "install"); install.Enabled = ok; restore.Visible = done; restore.Enabled = true; play.Enabled = ok;
        status.ForeColor = Fg;
        status.Text = T.Get(!ok ? "notfound" : done ? "installed" : "ready");
    }

    void Browse()
    {
        using (var d = new FolderBrowserDialog { Description = T.Get("pick"), ShowNewFolderButton = false })
        {
            if (d.ShowDialog(this) != DialogResult.OK) return;
            if (Patcher.IsGame(d.SelectedPath)) SetGame(d.SelectedPath);
            else MessageBox.Show(this, T.Get("wrongfolder"), Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    void Run(bool undo)
    {
        install.Enabled = restore.Enabled = browse.Enabled = play.Enabled = false; bar.Visible = true; status.ForeColor = Fg;
        var p = new Patcher(game); string dir = game;
        p.Say = s => BeginInvoke((Action)(() => status.Text = s));
        new Thread(() =>
        {
            Exception err = null;
            try { if (undo) p.Restore(); else p.Install(); } catch (Exception e) { err = e; }
            BeginInvoke((Action)(() => Done(p, undo, dir, err)));
        }) { IsBackground = false }.Start();
    }

    void Done(Patcher p, bool undo, string dir, Exception err)
    {
        bar.Visible = false; browse.Enabled = true; SetGame(dir);
        if (err is UnauthorizedAccessException && !Program.Admin())
        {
            if (MessageBox.Show(this, T.Get("admin"), Text, MessageBoxButtons.YesNo) == DialogResult.Yes)
                try { Process.Start(new ProcessStartInfo(Application.ExecutablePath, "/path \"" + dir.TrimEnd('\\') + "\"") { Verb = "runas", UseShellExecute = true }); Close(); return; }
                catch (System.ComponentModel.Win32Exception) { }
        }
        if (err != null)
        {
            status.ForeColor = Color.FromArgb(255, 140, 120);
            status.Text = err is PatchError ? err.Message : T.Get("error") + ": " + err.Message;
            return;
        }
        status.ForeColor = Yellow;
        status.Text = undo ? T.Get("restored") : T.Get("done")
            + (p.Notes.Count > 0 ? "\n" + string.Join("\n", p.Notes.Distinct()) : "");
    }
}

static class Program
{
    public static bool Admin() { return new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator); }

    // Без вікна: /install або /restore, за потреби /path "тека гри". Код 0 = вдалося; текст помилки йде в /log "файл"
    [STAThread]
    static int Main(string[] a)
    {
        Func<string, string> arg = n => { int i = Array.IndexOf(a, n); return i >= 0 && i + 1 < a.Length ? a[i + 1] : null; };
        string dir = arg("/path"), log = arg("/log");
        if (a.Contains("/install") || a.Contains("/restore"))
        {
            string msg = "OK"; int code = 0;
            try
            {
                dir = dir ?? Steam.FindGame();
                if (!Patcher.IsGame(dir)) throw new PatchError(T.Get("notfound"));
                var p = new Patcher(dir);
                if (a.Contains("/restore")) p.Restore(); else p.Install();
                msg += "\n" + string.Join("\n", p.Notes);
            }
            catch (Exception e) { msg = e is PatchError ? e.Message : e.ToString(); code = 1; }
            if (log != null) File.WriteAllText(log, msg, Encoding.UTF8);
            return code;
        }
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new MainForm(dir));
        return 0;
    }
}
