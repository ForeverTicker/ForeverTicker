// ForeverTicker Floor app (Windows, .NET Framework 4.8 which every Windows 10/11 PC has).
//
// Every few minutes, while it runs (usually in the tray):
//  1. downloads your realm's prices (GET {Api}/api/addon/{house}.lua, Data.lua format 2)
//     and swaps them into Interface\AddOns\ForeverTicker\Data.lua (then /reload in game);
//  2. if you share in game (/ft) and here, uploads what the addon recorded since the last
//     upload (POST {Api}/api/floor/upload, format 1) with this install's random ID;
//  3. optionally keeps the addon itself up to date from the signed GitHub release.
// It only reads SavedVariables\ForeverTicker.lua and only writes inside the addon's folder.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ForeverTickerFloor {
    class HouseItem {
        public int Id; public string Name;
        public HouseItem(int id, string name) { Id = id; Name = name; }
        public override string ToString() { return Name; }
    }

    static class Net {
        public const string Api = "https://foreverticker.com";
        static readonly string[] AllowedHosts = {
            "v2.foreverticker.com", "foreverticker.com", "www.foreverticker.com",
            "github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"
        };

        public static void EnsureAllowed(string rawUrl) {
            var uri = new Uri(rawUrl);
            if (!string.Equals(uri.Scheme, "https", StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Blocked non-HTTPS URL: " + rawUrl);
            foreach (string h in AllowedHosts)
                if (string.Equals(uri.Host, h, StringComparison.OrdinalIgnoreCase)) return;
            throw new InvalidOperationException("Blocked untrusted host: " + uri.Host);
        }

        public static WebClient Client() {
            var wc = new WebClient { Encoding = Encoding.UTF8 };
            wc.Headers.Add("User-Agent", "ForeverTicker-Floor/" + MainForm.AppVersion);
            return wc;
        }

        // Only ever writes inside Interface\AddOns\ForeverTicker\ or ...\ForeverTicker_Data\
        public static void EnsureSafeAddonFile(string filePath) {
            string full = Path.GetFullPath(filePath).Replace('/', '\\');
            string dir = Path.GetFileName(Path.GetDirectoryName(full) ?? "") ?? "";
            string parent = Path.GetDirectoryName(Path.GetDirectoryName(full) ?? "") ?? "";
            bool ok = parent.EndsWith("\\Interface\\AddOns", StringComparison.OrdinalIgnoreCase)
                && (dir.Equals("ForeverTicker", StringComparison.OrdinalIgnoreCase) || dir.Equals("ForeverTicker_Data", StringComparison.OrdinalIgnoreCase));
            if (!ok) throw new InvalidOperationException("Blocked write outside the addon folders: " + full);
        }
    }

    // Official builds come only from GitHub Releases with a signed SHA256SUMS.txt.
    // The public key is stamped in by the release workflow; until then nothing is installed.
    static class ReleaseVerifier {
        public const string Repo = "ForeverTicker/ForeverTicker";
        public const string AppAsset = "ForeverTickerFloor.exe";
        public const string AddonAsset = "ForeverTickerFloor-Addon.zip";
        public const string PublicModulusHex = "__UPDATE_PUBLIC_MODULUS__";
        public const string PublicExponentHex = "010001";

        public class Release {
            public string Tag = "";
            public Dictionary<string, string> AssetUrls = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            public Dictionary<string, string> Sums = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        }

        public static bool KeyConfigured { get { return PublicModulusHex.Length > 64 && !PublicModulusHex.StartsWith("__"); } }

        static byte[] HexToBytes(string hex) {
            hex = (hex ?? "").Trim();
            if (hex.Length % 2 == 1) hex = "0" + hex;
            var b = new byte[hex.Length / 2];
            for (int i = 0; i < b.Length; i++) b[i] = Convert.ToByte(hex.Substring(i * 2, 2), 16);
            return b;
        }

        static bool VerifySignature(byte[] data, byte[] sig) {
            if (!KeyConfigured) return false;
            using (var rsa = new RSACng()) {
                rsa.ImportParameters(new RSAParameters { Modulus = HexToBytes(PublicModulusHex), Exponent = HexToBytes(PublicExponentHex) });
                return rsa.VerifyData(data, sig, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
            }
        }

        public static string Sha256Hex(byte[] data) {
            using (var sha = SHA256.Create()) {
                var sb = new StringBuilder(64);
                foreach (byte x in sha.ComputeHash(data)) sb.Append(x.ToString("x2"));
                return sb.ToString();
            }
        }

        public static Release FetchLatestVerified() {
            if (!KeyConfigured) throw new InvalidOperationException("this build has no release key; updates are off");
            var rel = new Release();
            string apiUrl = "https://api.github.com/repos/" + Repo + "/releases/latest";
            Net.EnsureAllowed(apiUrl);
            string json;
            using (var wc = Net.Client()) { wc.Headers.Add("Accept", "application/vnd.github+json"); json = wc.DownloadString(apiUrl); }
            var root = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
            object tag, assets;
            if (root.TryGetValue("tag_name", out tag) && tag != null) rel.Tag = tag.ToString();
            if (root.TryGetValue("assets", out assets) && assets is System.Collections.IEnumerable) {
                foreach (object a in (System.Collections.IEnumerable)assets) {
                    var asset = a as Dictionary<string, object>;
                    object n, u;
                    if (asset != null && asset.TryGetValue("name", out n) && asset.TryGetValue("browser_download_url", out u) && n != null && u != null)
                        rel.AssetUrls[n.ToString()] = u.ToString();
                }
            }
            byte[] sums = Download(rel, "SHA256SUMS.txt");
            byte[] sig = Convert.FromBase64String(Encoding.ASCII.GetString(Download(rel, "SHA256SUMS.txt.sig")).Trim());
            if (!VerifySignature(sums, sig)) throw new InvalidOperationException("SHA256SUMS.txt signature is invalid; refusing to update");
            foreach (string raw in Encoding.UTF8.GetString(sums).Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)) {
                var m = Regex.Match(raw.Trim().TrimStart('\uFEFF'), "^([0-9a-fA-F]{64})\\s+\\*?(.+)$");
                if (m.Success) rel.Sums[m.Groups[2].Value.Trim()] = m.Groups[1].Value.ToLowerInvariant();
            }
            return rel;
        }

        static byte[] Download(Release rel, string name) {
            string url;
            if (!rel.AssetUrls.TryGetValue(name, out url)) throw new InvalidOperationException("release " + rel.Tag + " has no " + name);
            Net.EnsureAllowed(url);
            using (var wc = Net.Client()) return wc.DownloadData(url);
        }

        public static byte[] DownloadVerified(Release rel, string name) {
            string expected;
            if (!rel.Sums.TryGetValue(name, out expected)) throw new InvalidOperationException(name + " is not in the signed SHA256SUMS.txt");
            byte[] data = Download(rel, name);
            if (!string.Equals(Sha256Hex(data), expected, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException(name + " failed SHA-256 verification");
            return data;
        }

        // The addon's files from the verified release zip (never Data.lua), checked at most every 6 hours.
        static Dictionary<string, byte[]> cached;
        static DateTime cachedAt = DateTime.MinValue, failedAt = DateTime.MinValue;
        static readonly object gate = new object();

        public static Dictionary<string, byte[]> AddonFiles(out string version) {
            lock (gate) {
                version = "";
                if (cached != null && (DateTime.UtcNow - cachedAt).TotalHours < 6) { version = VersionOf(cached); return cached; }
                if ((DateTime.UtcNow - failedAt).TotalMinutes < 30) throw new InvalidOperationException("waiting before retrying GitHub");
                try {
                    var rel = FetchLatestVerified();
                    byte[] zipBytes = DownloadVerified(rel, AddonAsset);
                    var files = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
                    using (var ms = new MemoryStream(zipBytes))
                    using (var zip = new ZipArchive(ms, ZipArchiveMode.Read)) {
                        foreach (var e in zip.Entries) {
                            if (!e.FullName.StartsWith("ForeverTicker/", StringComparison.Ordinal)) continue;
                            string name = e.FullName.Substring("ForeverTicker/".Length);
                            if (name.Length == 0 || name.Contains("/") || name.Contains("\\") || name.Equals("Data.lua", StringComparison.OrdinalIgnoreCase)) continue;
                            if (!(name.EndsWith(".lua") || name.EndsWith(".toc") || name.EndsWith(".tga"))) continue;
                            using (var es = e.Open()) using (var outMs = new MemoryStream()) { es.CopyTo(outMs); files[name] = outMs.ToArray(); }
                        }
                    }
                    byte[] toc;
                    if (!files.TryGetValue("ForeverTicker.toc", out toc)) throw new InvalidOperationException("release zip has no .toc");
                    string tocText = Encoding.UTF8.GetString(toc);
                    // Only ever install the v2 addon (a v1 release must never replace it)
                    if (!tocText.Contains("## Title: ForeverTicker Floor")) throw new InvalidOperationException("release is not ForeverTicker Floor");
                    foreach (string line in tocText.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)) {
                        string f = line.Trim();
                        if (f.EndsWith(".lua") && f != "Data.lua" && !files.ContainsKey(f)) throw new InvalidOperationException("release zip is missing " + f);
                    }
                    cached = files; cachedAt = DateTime.UtcNow;
                    version = VersionOf(files);
                    return files;
                } catch { failedAt = DateTime.UtcNow; throw; }
            }
        }

        static string VersionOf(Dictionary<string, byte[]> files) {
            byte[] toc;
            if (!files.TryGetValue("ForeverTicker.toc", out toc)) return "";
            var m = Regex.Match(Encoding.UTF8.GetString(toc), @"## Version:\s*(\S+)");
            return m.Success ? m.Groups[1].Value : "";
        }
    }

    // "Start with Windows": a per-user Run entry (no admin rights needed), started in the tray.
    static class Startup {
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        const string ValueName = "ForeverTicker Floor";

        public static bool IsOn() {
            try {
                using (var k = Registry.CurrentUser.OpenSubKey(RunKey, false)) {
                    var v = k == null ? null : k.GetValue(ValueName) as string;
                    return v != null && v.IndexOf(Application.ExecutablePath, StringComparison.OrdinalIgnoreCase) >= 0;
                }
            } catch { return false; }
        }

        public static void Set(bool on) {
            using (var k = Registry.CurrentUser.CreateSubKey(RunKey)) {
                if (on) k.SetValue(ValueName, "\"" + Application.ExecutablePath + "\" --tray");
                else if (k.GetValue(ValueName) != null) k.DeleteValue(ValueName, false);
            }
        }
    }

    class RoundedButton : Control {
        public Color FillColor { get; set; }
        public Color HoverColor { get; set; }
        public Color BorderColor { get; set; }
        public int CornerRadius { get; set; }
        bool hovering;
        public RoundedButton() {
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
            Cursor = Cursors.Hand;
            CornerRadius = 8;
        }
        protected override void OnMouseEnter(EventArgs e) { hovering = true; Invalidate(); base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { hovering = false; Invalidate(); base.OnMouseLeave(e); }
        protected override void OnPaint(PaintEventArgs e) {
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            e.Graphics.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            Color bg = !Enabled ? Color.FromArgb(40, 52, 74) : (hovering ? HoverColor : FillColor);
            Color fg = !Enabled ? Color.FromArgb(148, 163, 184) : ForeColor;
            var rect = new Rectangle(0, 0, Width - 1, Height - 1);
            using (var path = RoundPath(rect, CornerRadius))
            using (var brush = new SolidBrush(bg))
            using (var pen = new Pen(BorderColor, 1f)) { e.Graphics.FillPath(brush, path); e.Graphics.DrawPath(pen, path); }
            TextRenderer.DrawText(e.Graphics, Text, Font, rect, fg, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
        }
        public static GraphicsPath RoundPath(Rectangle r, int radius) {
            int d = radius * 2;
            var p = new GraphicsPath();
            p.AddArc(r.X, r.Y, d, d, 180, 90);
            p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            p.CloseFigure();
            return p;
        }
    }

    class MainForm : Form {
        public const string AppVersion = "2.3.0-beta.1";
        [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);

        static readonly Color BgDark = Color.FromArgb(11, 18, 32), CardBg = Color.FromArgb(18, 28, 48), InputBg = Color.FromArgb(13, 21, 37),
            BorderCol = Color.FromArgb(42, 60, 92), TextPrimary = Color.FromArgb(241, 245, 249), TextMuted = Color.FromArgb(148, 163, 184),
            AccentCyan = Color.FromArgb(56, 189, 248), CyanHover = Color.FromArgb(96, 205, 252), CardHover = Color.FromArgb(26, 40, 68),
            AccentGold = Color.FromArgb(245, 158, 11), AccentGreen = Color.FromArgb(74, 222, 128), AccentRed = Color.FromArgb(248, 113, 113);

        static readonly HouseItem[] Houses = {
            new HouseItem(113, "US PvP - Horde"), new HouseItem(110, "US PvP - Alliance"),
            new HouseItem(114, "US PvE - Horde"), new HouseItem(111, "US PvE - Alliance"),
            new HouseItem(124, "US RP-PvP - Horde"), new HouseItem(123, "US RP-PvP - Alliance"),
            new HouseItem(120, "US RP - Horde"), new HouseItem(119, "US RP - Alliance"),
            new HouseItem(10113, "EU PvP - Horde"), new HouseItem(10110, "EU PvP - Alliance"),
            new HouseItem(10114, "EU PvE - Horde"), new HouseItem(10111, "EU PvE - Alliance"),
            new HouseItem(10124, "EU RP-PvP - Horde"), new HouseItem(10123, "EU RP-PvP - Alliance"),
            new HouseItem(10120, "EU RP - Horde"), new HouseItem(10119, "EU RP - Alliance"),
            new HouseItem(20113, "KR PvP - Horde"), new HouseItem(20110, "KR PvP - Alliance"),
            new HouseItem(20114, "KR PvE - Horde"), new HouseItem(20111, "KR PvE - Alliance"),
            new HouseItem(30113, "TW PvP - Horde"), new HouseItem(30110, "TW PvP - Alliance"),
            new HouseItem(30114, "TW PvE - Horde"), new HouseItem(30111, "TW PvE - Alliance")
        };
        static readonly int[] IntervalMinutes = { 10, 30, 60, 0 };

        float dpi = 1f;
        readonly bool startInTray;
        ComboBox cmbHouse, cmbInterval;
        TextBox txtPath;
        CheckBox chkShare, chkAutoAddon, chkCloseToTray, chkStartup;
        RoundedButton btnSync;
        Label lblStatus, lblSub;
        NotifyIcon tray;
        System.Windows.Forms.Timer syncTimer, watcherDebounce, appUpdateTimer, liveTimer;
        volatile bool liveBusy;
        FileSystemWatcher svWatcher;
        volatile bool syncing;
        bool forceExit, loading;
        string installId = "";
        Watermarks marks = new Watermarks();
        readonly object configLock = new object();

        int S(int px) { return (int)Math.Round(px * dpi); }

        static string ConfigDir {
            get {
                string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "ForeverTicker");
                Directory.CreateDirectory(dir);
                return dir;
            }
        }
        static string ConfigPath { get { return Path.Combine(ConfigDir, "floor.ini"); } }

        public MainForm(bool tray) {
            startInTray = tray;
            using (var g = CreateGraphics()) dpi = g.DpiX / 96f;
            Text = "ForeverTicker Floor";
            AutoScaleMode = AutoScaleMode.None;
            ClientSize = new Size(S(520), S(660));
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = BgDark;
            ForeColor = TextPrimary;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular, GraphicsUnit.Point);
            Icon = MakeIcon();
            BuildUI();
            LoadConfig();
            SetupTrayAndTimers();
            SetupWatcher();
            if (startInTray) { ShowInTaskbar = false; WindowState = FormWindowState.Minimized; }
            Shown += (s, e) => {
                if (startInTray) Hide();
                if (Program.JustUpdated) {
                    SetStatus("Updated to v" + AppVersion + ".", AccentGreen);
                    try { this.tray.ShowBalloonTip(5000, "ForeverTicker Floor", "Updated to v" + AppVersion + ".", ToolTipIcon.Info); } catch { }
                }
                TriggerSync();
            };
        }

        protected override void OnHandleCreated(EventArgs e) {
            base.OnHandleCreated(e);
            try { int dark = 1; DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int)); } catch { }
        }

        Icon MakeIcon() {
            var bmp = new Bitmap(64, 64);
            using (var g = Graphics.FromImage(bmp)) {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);
                using (var path = RoundedButton.RoundPath(new Rectangle(2, 2, 60, 60), 14))
                using (var bg = new SolidBrush(CardBg)) using (var pen = new Pen(AccentCyan, 3f)) { g.FillPath(bg, path); g.DrawPath(pen, path); }
                using (var bar = new SolidBrush(AccentCyan)) {
                    g.FillRectangle(bar, 14, 40, 8, 12);
                    g.FillRectangle(bar, 28, 30, 8, 22);
                }
                using (var bar = new SolidBrush(AccentGold)) g.FillRectangle(bar, 42, 18, 8, 34);
            }
            return Icon.FromHandle(bmp.GetHicon());
        }

        Label Section(string text, int x, int y) {
            return new Label { Text = text, ForeColor = TextMuted, Font = new Font("Segoe UI", 8f, FontStyle.Bold), AutoSize = true, Location = new Point(x, y) };
        }

        ComboBox DarkCombo(int x, int y, int w) {
            var cb = new ComboBox {
                Location = new Point(x, y), Size = new Size(w, S(34)), DropDownStyle = ComboBoxStyle.DropDownList,
                DrawMode = DrawMode.OwnerDrawFixed, ItemHeight = S(26), BackColor = InputBg, ForeColor = TextPrimary, FlatStyle = FlatStyle.Flat
            };
            cb.DrawItem += (s, e) => {
                if (e.Index < 0) return;
                bool sel = (e.State & DrawItemState.Selected) != 0 && (e.State & DrawItemState.ComboBoxEdit) == 0;
                using (var b = new SolidBrush(sel ? Color.FromArgb(24, 52, 82) : InputBg)) e.Graphics.FillRectangle(b, e.Bounds);
                TextRenderer.DrawText(e.Graphics, cb.Items[e.Index].ToString(), cb.Font,
                    new Rectangle(e.Bounds.X + S(8), e.Bounds.Y, e.Bounds.Width - S(12), e.Bounds.Height),
                    sel ? AccentCyan : TextPrimary, TextFormatFlags.VerticalCenter | TextFormatFlags.Left | TextFormatFlags.EndEllipsis);
            };
            return cb;
        }

        CheckBox Check(string text, int x, int y, int w, Color fg, Color bg) {
            return new CheckBox { Text = text, Location = new Point(x, y), Size = new Size(w, S(24)), ForeColor = fg, BackColor = bg, Cursor = Cursors.Hand, Font = new Font("Segoe UI", 9f) };
        }

        void BuildUI() {
            int pad = S(24), w = ClientSize.Width - pad * 2;
            var header = new Panel { Dock = DockStyle.Top, Height = S(78), BackColor = CardBg };
            header.Paint += (s, e) => {
                e.Graphics.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
                using (var fBrand = new Font("Segoe UI", 17f, FontStyle.Bold))
                using (var fSub = new Font("Segoe UI", 8.5f))
                using (var pen = new Pen(BorderCol, 1f)) {
                    var a = TextRenderer.MeasureText(e.Graphics, "Forever", fBrand, Size.Empty, TextFormatFlags.NoPadding);
                    var b = TextRenderer.MeasureText(e.Graphics, "Ticker", fBrand, Size.Empty, TextFormatFlags.NoPadding);
                    TextRenderer.DrawText(e.Graphics, "Forever", fBrand, new Point(pad, S(14)), AccentGold, TextFormatFlags.NoPadding);
                    TextRenderer.DrawText(e.Graphics, "Ticker", fBrand, new Point(pad + a.Width, S(14)), AccentCyan, TextFormatFlags.NoPadding);
                    TextRenderer.DrawText(e.Graphics, " Floor", fBrand, new Point(pad + a.Width + b.Width, S(14)), TextPrimary, TextFormatFlags.NoPadding);
                    TextRenderer.DrawText(e.Graphics, "Prices from Blizzard. Proof from the Floor.  -  Free, no ads, no accounts  -  v" + AppVersion,
                        fSub, new Point(pad + S(1), S(50)), TextMuted, TextFormatFlags.NoPadding);
                    e.Graphics.DrawLine(pen, 0, header.Height - 1, header.Width, header.Height - 1);
                }
            };
            Controls.Add(header);

            int y = S(94);
            Controls.Add(Section("YOUR REALM'S AUCTION HOUSE", pad, y)); y += S(20);
            cmbHouse = DarkCombo(pad, y, w);
            cmbHouse.Items.AddRange(Houses);
            cmbHouse.SelectedIndex = 0;
            cmbHouse.SelectedIndexChanged += (s, e) => { if (!loading) { SaveConfig(); TriggerSync(); } };
            Controls.Add(cmbHouse);

            y += S(46);
            Controls.Add(Section("WOW: FOREVER ADDONS FOLDER (_forever_\\Interface\\AddOns)", pad, y)); y += S(20);
            int browseW = S(96), boxH = S(34);
            var pnlPath = new Panel { Location = new Point(pad, y), Size = new Size(w - browseW - S(10), boxH), BackColor = InputBg };
            pnlPath.Paint += (s, e) => { using (var pen = new Pen(BorderCol, 1f)) e.Graphics.DrawRectangle(pen, 0, 0, pnlPath.Width - 1, pnlPath.Height - 1); };
            txtPath = new TextBox { Location = new Point(S(10), S(7)), Size = new Size(pnlPath.Width - S(20), S(20)), BackColor = InputBg, ForeColor = TextPrimary, BorderStyle = BorderStyle.None };
            txtPath.Leave += (s, e) => { SaveConfig(); SetupWatcher(); };
            pnlPath.Controls.Add(txtPath);
            var btnBrowse = new RoundedButton { Text = "Browse...", Location = new Point(pad + w - browseW, y), Size = new Size(browseW, boxH),
                FillColor = CardBg, HoverColor = CardHover, BorderColor = BorderCol, ForeColor = TextPrimary, CornerRadius = S(6), Font = new Font("Segoe UI", 9f) };
            btnBrowse.Click += (s, e) => {
                using (var fbd = new FolderBrowserDialog { Description = "Select WoW: Forever's Interface\\AddOns folder (inside _forever_)" }) {
                    if (Directory.Exists(txtPath.Text)) fbd.SelectedPath = txtPath.Text;
                    if (fbd.ShowDialog() == DialogResult.OK) { txtPath.Text = fbd.SelectedPath; SaveConfig(); SetupWatcher(); TriggerSync(); }
                }
            };
            Controls.AddRange(new Control[] { pnlPath, btnBrowse });

            y += S(46);
            Controls.Add(Section("UPDATE PRICES", pad, y)); y += S(20);
            cmbInterval = DarkCombo(pad, y, S(260));
            cmbInterval.Items.AddRange(new object[] { "Every 10 minutes (live)", "Every 30 minutes", "Every 60 minutes", "Only when I press Sync" });
            cmbInterval.SelectedIndex = 0;
            cmbInterval.SelectedIndexChanged += (s, e) => { if (!loading) { SaveConfig(); UpdateTimer(); } };
            Controls.Add(cmbInterval);

            y += S(46);
            var pnlShare = new Panel { Location = new Point(pad, y), Size = new Size(w, S(90)), BackColor = CardBg };
            pnlShare.Paint += (s, e) => {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                using (var path = RoundedButton.RoundPath(new Rectangle(0, 0, pnlShare.Width - 1, pnlShare.Height - 1), S(8)))
                using (var pen = new Pen(chkShare != null && chkShare.Checked ? AccentGreen : BorderCol, 1f)) e.Graphics.DrawPath(pen, path);
            };
            chkShare = Check("Upload what I share in game (the Floor)", S(12), S(9), w - S(24), AccentGreen, CardBg);
            chkShare.Font = new Font("Segoe UI", 9.25f, FontStyle.Bold);
            chkShare.Checked = true;
            chkShare.CheckedChanged += (s, e) => { if (!loading) SaveConfig(); pnlShare.Invalidate(); };
            var lblShare = new Label {
                Text = "Only when sharing is on in game too (/ft). Sends item, price, quantity and time with a random ID made by this app: never your names, account, gold or IP. Every field: foreverticker.com/legal",
                Location = new Point(S(28), S(32)), Size = new Size(w - S(40), S(54)), ForeColor = TextMuted, BackColor = CardBg, Font = new Font("Segoe UI", 7.8f)
            };
            pnlShare.Controls.AddRange(new Control[] { chkShare, lblShare });
            Controls.Add(pnlShare);

            y += S(100);
            chkStartup = Check("Start with Windows (runs quietly in the tray)", pad, y, w, TextPrimary, BgDark);
            chkStartup.CheckedChanged += (s, e) => {
                if (loading) return;
                try { Startup.Set(chkStartup.Checked); }
                catch (Exception ex) { SetStatus("Couldn't change Start with Windows: " + ex.Message, AccentRed); }
            };
            Controls.Add(chkStartup);
            y += S(26);
            chkCloseToTray = Check("Closing the window keeps it running in the tray", pad, y, w, TextPrimary, BgDark);
            chkCloseToTray.Checked = true;
            chkCloseToTray.CheckedChanged += (s, e) => { if (!loading) SaveConfig(); };
            Controls.Add(chkCloseToTray);
            y += S(26);
            chkAutoAddon = Check("Keep the app and addon up to date (official signed releases only)", pad, y, w, TextPrimary, BgDark);
            chkAutoAddon.Checked = true;
            chkAutoAddon.CheckedChanged += (s, e) => { if (!loading) SaveConfig(); };
            Controls.Add(chkAutoAddon);

            y += S(36);
            int btnW = (w - S(12)) / 2, btnH = S(42);
            btnSync = new RoundedButton { Text = "Sync now", Location = new Point(pad, y), Size = new Size(btnW, btnH),
                FillColor = AccentCyan, HoverColor = CyanHover, BorderColor = AccentCyan, ForeColor = BgDark, CornerRadius = S(8), Font = new Font("Segoe UI", 10f, FontStyle.Bold) };
            btnSync.Click += (s, e) => TriggerSync();
            var btnWeb = new RoundedButton { Text = "Open ForeverTicker", Location = new Point(pad + btnW + S(12), y), Size = new Size(btnW, btnH),
                FillColor = CardBg, HoverColor = CardHover, BorderColor = AccentCyan, ForeColor = AccentCyan, CornerRadius = S(8), Font = new Font("Segoe UI", 9.5f, FontStyle.Bold) };
            btnWeb.Click += (s, e) => {
                var h = cmbHouse.SelectedItem as HouseItem;
                Process.Start(new ProcessStartInfo(Net.Api + "/?house=" + (h != null ? h.Id : 113)) { UseShellExecute = true });
            };
            Controls.AddRange(new Control[] { btnSync, btnWeb });

            y += S(52);
            var btnUpdate = new RoundedButton { Text = "Check for app updates", Location = new Point(pad, y), Size = new Size(w, S(36)),
                FillColor = CardBg, HoverColor = CardHover, BorderColor = BorderCol, ForeColor = TextPrimary, CornerRadius = S(8), Font = new Font("Segoe UI", 9f, FontStyle.Bold) };
            btnUpdate.Click += (s, e) => {
                btnUpdate.Enabled = false;
                string msg;
                bool restarting = TrySelfUpdate(out msg);
                SetStatus(msg, restarting ? AccentGreen : TextPrimary);
                if (restarting) { forceExit = true; tray.Visible = false; Application.Exit(); } else btnUpdate.Enabled = true;
            };
            Controls.Add(btnUpdate);

            y += S(50);
            var pnlStatus = new Panel { Location = new Point(pad, y), Size = new Size(w, S(66)), BackColor = CardBg };
            pnlStatus.Paint += (s, e) => {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                using (var path = RoundedButton.RoundPath(new Rectangle(0, 0, pnlStatus.Width - 1, pnlStatus.Height - 1), S(8)))
                using (var pen = new Pen(BorderCol, 1f)) e.Graphics.DrawPath(pen, path);
            };
            lblStatus = new Label { Text = "Ready.", ForeColor = TextPrimary, Font = new Font("Segoe UI", 9.25f, FontStyle.Bold),
                Location = new Point(S(14), S(10)), Size = new Size(w - S(28), S(22)), AutoEllipsis = true };
            lblSub = new Label { Text = "Last sync: never", ForeColor = TextMuted, Font = new Font("Segoe UI", 8.25f),
                Location = new Point(S(14), S(36)), Size = new Size(w - S(28), S(20)), AutoEllipsis = true };
            pnlStatus.Controls.AddRange(new Control[] { lblStatus, lblSub });
            Controls.Add(pnlStatus);
        }

        static void Log(string message) {
            try {
                File.AppendAllText(Path.Combine(ConfigDir, "floor.log"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " | " + message + Environment.NewLine, Encoding.UTF8);
                var fi = new FileInfo(Path.Combine(ConfigDir, "floor.log"));
                if (fi.Length > 512 * 1024) fi.Delete();
            } catch { }
        }

        static bool TrySelfUpdate(out string msg, bool restartInTray = false) {
            try {
                string exe = Application.ExecutablePath;
                string localHash;
                using (var fs = File.OpenRead(exe)) using (var sha = SHA256.Create()) {
                    var sb = new StringBuilder();
                    foreach (byte b in sha.ComputeHash(fs)) sb.Append(b.ToString("x2"));
                    localHash = sb.ToString();
                }
                var rel = ReleaseVerifier.FetchLatestVerified();
                string remoteHash;
                if (!rel.Sums.TryGetValue(ReleaseVerifier.AppAsset, out remoteHash)) { msg = "Release " + rel.Tag + " has no app build."; return false; }
                if (string.Equals(localHash, remoteHash, StringComparison.OrdinalIgnoreCase) || !Versions.IsNewer(rel.Tag, AppVersion)) {
                    msg = "You have the latest version (v" + AppVersion + ")."; return false;
                }
                string staged = exe + ".new";
                File.WriteAllBytes(staged, ReleaseVerifier.DownloadVerified(rel, ReleaseVerifier.AppAsset));
                string args = "/C ping 127.0.0.1 -n 3 > nul & move /Y \"" + staged + "\" \"" + exe + "\" & start \"\" \"" + exe + "\" --updated" + (restartInTray ? " --tray" : "");
                Process.Start(new ProcessStartInfo("cmd.exe", args) { CreateNoWindow = true, UseShellExecute = false, WindowStyle = ProcessWindowStyle.Hidden });
                Log("self-update to " + rel.Tag);
                msg = "Updating to " + rel.Tag + ": restarting...";
                return true;
            } catch (Exception ex) {
                msg = "Update check: " + ex.Message;
                Log(msg);
                return false;
            }
        }

        void SetupTrayAndTimers() {
            tray = new NotifyIcon { Icon = Icon, Text = "ForeverTicker Floor", Visible = true };
            var menu = new ContextMenuStrip();
            menu.Items.Add("Open ForeverTicker Floor", null, (s, e) => ShowWindow());
            menu.Items.Add("Sync now", null, (s, e) => TriggerSync());
            menu.Items.Add("-");
            menu.Items.Add("Exit", null, (s, e) => { forceExit = true; tray.Visible = false; Application.Exit(); });
            tray.ContextMenuStrip = menu;
            tray.DoubleClick += (s, e) => ShowWindow();
            Resize += (s, e) => { if (WindowState == FormWindowState.Minimized) Hide(); };
            FormClosing += (s, e) => {
                if (!forceExit && e.CloseReason == CloseReason.UserClosing && chkCloseToTray.Checked) { e.Cancel = true; Hide(); }
                else tray.Visible = false;
            };
            syncTimer = new System.Windows.Forms.Timer();
            syncTimer.Tick += (s, e) => TriggerSync();
            UpdateTimer();
            // WoW rewrites the saved data on logout and /reload: upload shortly after
            watcherDebounce = new System.Windows.Forms.Timer { Interval = 4000 };
            watcherDebounce.Tick += (s, e) => { watcherDebounce.Stop(); if (chkShare.Checked) TriggerSync(); };
            // The app keeps itself up to date too (same switch as the addon): a minute after it
            // starts, then twice a day. Only official releases whose signed checksums verify.
            appUpdateTimer = new System.Windows.Forms.Timer { Interval = 60 * 1000 };
            appUpdateTimer.Tick += (s, e) => {
                appUpdateTimer.Interval = 12 * 60 * 60 * 1000;
                if (!chkAutoAddon.Checked || syncing) return;
                ThreadPool.QueueUserWorkItem(_ => {
                    string msg;
                    bool hidden = true;
                    try { Invoke(new Action(() => hidden = !Visible || WindowState == FormWindowState.Minimized)); } catch { }
                    if (!TrySelfUpdate(out msg, hidden)) return;
                    try { BeginInvoke(new Action(() => { forceExit = true; tray.Visible = false; Application.Exit(); })); } catch { }
                });
            };
            appUpdateTimer.Start();
        }

        void ShowWindow() { ShowInTaskbar = true; Show(); WindowState = FormWindowState.Normal; Activate(); }

        void UpdateTimer() {
            if (syncTimer == null) return;
            syncTimer.Stop();
            int m = IntervalMinutes[Math.Max(0, cmbInterval.SelectedIndex)];
            if (m > 0) { syncTimer.Interval = m * 60 * 1000; syncTimer.Start(); }
            // "Every 10 minutes (live)" also fetches the Floor's live prices every 2 minutes
            if (liveTimer == null) {
                liveTimer = new System.Windows.Forms.Timer { Interval = 2 * 60 * 1000 };
                liveTimer.Tick += (s, e) => TriggerLive();
            }
            liveTimer.Stop();
            if (m > 0 && m <= 10) liveTimer.Start();
        }

        // ForeverTicker_Data\Live.lua: prices from players' scans newer than Blizzard's snapshot (small file).
        // Written only when it checks out; a failure leaves the last good one, which the addon ignores once old.
        void TriggerLive() {
            if (liveBusy || syncing) return;
            var h = cmbHouse.SelectedItem as HouseItem;
            string addonsRoot = txtPath.Text.Trim();
            if (h == null || addonsRoot.Length == 0 || !Directory.Exists(addonsRoot)) return;
            liveBusy = true;
            int house = h.Id;
            ThreadPool.QueueUserWorkItem(_ => {
                string tmp = null;
                try {
                    string dataDir = Path.Combine(addonsRoot, "ForeverTicker_Data");
                    if (!Directory.Exists(dataDir)) return;           // the first full sync makes it
                    string url = Net.Api + "/api/live/" + house + ".lua";
                    Net.EnsureAllowed(url);
                    string text;
                    using (var wc = Net.Client()) text = wc.DownloadString(url);
                    if (!LiveFileOk(text, house)) throw new InvalidDataException("live prices not in the expected format");
                    string file = Path.Combine(dataDir, "Live.lua");
                    tmp = file + ".tmp";
                    Net.EnsureSafeAddonFile(file);
                    Net.EnsureSafeAddonFile(tmp);
                    File.WriteAllText(tmp, text, new UTF8Encoding(false));
                    if (File.Exists(file)) File.Delete(file);
                    File.Move(tmp, file);
                } catch (Exception ex) {
                    try { if (tmp != null && File.Exists(tmp)) File.Delete(tmp); } catch { }
                    Log("live: " + ex.Message);
                } finally { liveBusy = false; }
            });
        }

        public static bool LiveFileOk(string text, int house) {
            if (string.IsNullOrEmpty(text) || text.Length > 4 * 1024 * 1024) return false;
            string head = text.Length > 600 ? text.Substring(0, 600) : text;
            return head.Contains("ForeverTickerLive = {") && head.Contains("format = 1, house = " + house + ",");
        }

        string WtfAccountRoot() {
            try {
                string root = txtPath.Text.Trim().TrimEnd('\\', '/');
                if (root.Length == 0 || !Directory.Exists(root)) return null;
                var iface = Directory.GetParent(root);
                var flavor = iface == null ? null : Directory.GetParent(iface.FullName);
                // WoW: Forever only, never a Classic Era or Anniversary install
                if (flavor == null || !string.Equals(flavor.Name, "_forever_", StringComparison.OrdinalIgnoreCase)) return null;
                string acct = Path.Combine(flavor.FullName, "WTF", "Account");
                return Directory.Exists(acct) ? acct : null;
            } catch { return null; }
        }

        // The most recently written SavedVariables file across your WoW accounts
        string LatestSavedVars() {
            string root = WtfAccountRoot(), best = null;
            if (root == null) return null;
            DateTime bestAt = DateTime.MinValue;
            try {
                foreach (var dir in Directory.GetDirectories(root)) {
                    string sv = Path.Combine(dir, "SavedVariables", "ForeverTicker.lua");
                    if (!File.Exists(sv)) continue;
                    var at = File.GetLastWriteTimeUtc(sv);
                    if (at > bestAt) { bestAt = at; best = sv; }
                }
            } catch { }
            return best;
        }

        void SetupWatcher() {
            try {
                if (svWatcher != null) { svWatcher.EnableRaisingEvents = false; svWatcher.Dispose(); svWatcher = null; }
                string root = WtfAccountRoot();
                if (root == null) return;
                svWatcher = new FileSystemWatcher(root, "ForeverTicker.lua") { IncludeSubdirectories = true,
                    NotifyFilter = NotifyFilters.LastWrite | NotifyFilters.Size | NotifyFilters.CreationTime };
                FileSystemEventHandler h = (s, e) => {
                    if (!chkShare.Checked) return;
                    try { BeginInvoke(new Action(() => { watcherDebounce.Stop(); watcherDebounce.Start(); })); } catch { }
                };
                svWatcher.Changed += h;
                svWatcher.Created += h;
                svWatcher.EnableRaisingEvents = true;
            } catch { }
        }

        static string DetectAddonsPath() {
            foreach (var r in new[] { @"C:\Program Files (x86)\World of Warcraft", @"C:\Program Files\World of Warcraft", @"D:\World of Warcraft", @"D:\Games\World of Warcraft", @"E:\World of Warcraft" }) {
                string p = Path.Combine(r, "_forever_", "Interface", "AddOns");
                if (Directory.Exists(p)) return p;
            }
            return @"C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns";
        }

        void LoadConfig() {
            loading = true;
            try {
                txtPath.Text = DetectAddonsPath();
                // v1's settings (config.ini): keep the realm and folder the player already chose
                string legacy = Path.Combine(ConfigDir, "config.ini");
                string path = File.Exists(ConfigPath) ? ConfigPath : (File.Exists(legacy) ? legacy : null);
                if (path != null) {
                    foreach (var line in File.ReadAllLines(path)) {
                        int i = line.IndexOf('=');
                        if (i <= 0) continue;
                        string k = line.Substring(0, i).Trim(), v = line.Substring(i + 1).Trim();
                        long n;
                        if (k == "house_id") { for (int j = 0; j < Houses.Length; j++) if (Houses[j].Id.ToString() == v) cmbHouse.SelectedIndex = j; }
                        else if (k == "addons_path" && v.Length > 0) txtPath.Text = v;
                        else if (k == "close_to_tray") chkCloseToTray.Checked = v != "0";
                        else if (path == ConfigPath) {
                            if (k == "interval") { int ii; if (int.TryParse(v, out ii) && ii >= 0 && ii < cmbInterval.Items.Count) cmbInterval.SelectedIndex = ii; }
                            else if (k == "share") chkShare.Checked = v == "1";
                            else if (k == "auto_addon") chkAutoAddon.Checked = v != "0";
                            else if (k == "install_id") installId = v;
                            else if (k.StartsWith("mark_") && long.TryParse(v, out n)) marks.At[k.Substring(5)] = n;
                        }
                    }
                }
                Guid g;
                // A random ID (version 4 GUID) made once per install: nothing about the PC or player
                if (!Guid.TryParse(installId, out g)) installId = Guid.NewGuid().ToString();
                chkStartup.Checked = Startup.IsOn();
            } catch (Exception ex) {
                Log("config: " + ex.Message);
            } finally { loading = false; }
            SaveConfig();
        }

        void SaveConfig() {
            lock (configLock) {
                try {
                    var h = cmbHouse.SelectedItem as HouseItem;
                    var lines = new List<string> {
                        "house_id=" + (h != null ? h.Id : 113),
                        "addons_path=" + txtPath.Text.Trim(),
                        "interval=" + cmbInterval.SelectedIndex,
                        "share=" + (chkShare.Checked ? "1" : "0"),
                        "auto_addon=" + (chkAutoAddon.Checked ? "1" : "0"),
                        "close_to_tray=" + (chkCloseToTray.Checked ? "1" : "0"),
                        "install_id=" + installId
                    };
                    foreach (var kv in marks.At) lines.Add("mark_" + kv.Key + "=" + kv.Value);
                    File.WriteAllLines(ConfigPath, lines);
                } catch (Exception ex) { Log("save config: " + ex.Message); }
            }
        }

        void SetStatus(string msg, Color col, string sub = null) {
            if (InvokeRequired) { try { BeginInvoke(new Action(() => SetStatus(msg, col, sub))); } catch { } return; }
            lblStatus.Text = msg;
            lblStatus.ForeColor = col;
            if (sub != null) lblSub.Text = sub;
            tray.Text = ("ForeverTicker Floor - " + msg).Length > 63 ? ("ForeverTicker Floor - " + msg).Substring(0, 63) : "ForeverTicker Floor - " + msg;
        }

        void TriggerSync() {
            if (syncing) return;
            var h = cmbHouse.SelectedItem as HouseItem;
            string addonsRoot = txtPath.Text.Trim();
            if (h == null) return;
            if (addonsRoot.Length == 0 || !Directory.Exists(addonsRoot)) { SetStatus("WoW: Forever AddOns folder not found. Press Browse.", AccentRed); return; }
            syncing = true;
            btnSync.Enabled = false; btnSync.Text = "Syncing..."; btnSync.Invalidate();
            SetStatus("Getting prices for " + h.Name + "...", AccentCyan);
            SaveConfig();
            int house = h.Id;
            string houseName = h.Name;
            bool share = chkShare.Checked, manageAddon = chkAutoAddon.Checked;
            string sv = share ? LatestSavedVars() : null;
            Watermarks before = marks.Copy();

            ThreadPool.QueueUserWorkItem(_ => {
                string tmp = null;
                try {
                    string addonDir = Path.Combine(addonsRoot, "ForeverTicker");
                    Directory.CreateDirectory(addonDir);
                    string shareNote = "";

                    // 1. the Floor: upload first, so a failed price download doesn't lose a share
                    if (share) {
                        try {
                            LuaTable db = sv == null ? null : SavedVars.ReadFile(sv, "ForeverTickerDB");
                            var up = FloorUpload.Build(db, house, installId, AppVersion, before);
                            if (up.Json == null) shareNote = up.Note == "nothing new to share" ? "  -  Floor: all shared" : "  -  Floor: " + up.Note;
                            else {
                                SetStatus("Sharing " + up.Total + " Floor entries...", AccentCyan);
                                Upload(up.Json);
                                marks = up.After;
                                SaveConfig();
                                shareNote = "  -  Shared " + up.Total + " with the Floor";
                            }
                        } catch (Exception fx) {
                            Log("floor: " + fx);
                            shareNote = "  -  Floor upload will retry (" + Short(fx.Message) + ")";
                        }
                    }

                    // 2. the addon itself, from the signed release only
                    string addonNote = "";
                    if (manageAddon) {
                        try {
                            string ver;
                            var files = ReleaseVerifier.AddonFiles(out ver);
                            bool changed = false;
                            foreach (var kv in files) {
                                string dest = Path.Combine(addonDir, kv.Key);
                                Net.EnsureSafeAddonFile(dest);
                                if (File.Exists(dest) && ReleaseVerifier.Sha256Hex(File.ReadAllBytes(dest)) == ReleaseVerifier.Sha256Hex(kv.Value)) continue;
                                File.WriteAllBytes(dest, kv.Value);
                                changed = true;
                            }
                            if (changed) addonNote = "  -  Addon updated to v" + ver;
                        } catch (Exception ax) { Log("addon update skipped: " + ax.Message); }
                    }

                    // 3. prices: into their own folder, ForeverTicker_Data, which addon updates (CurseForge,
                    // Wago, a new zip) never replace. Download beside the old file, check it, then swap.
                    string url = Net.Api + "/api/addon/" + house + ".lua";
                    string dataDir = Path.Combine(addonsRoot, "ForeverTicker_Data");
                    Directory.CreateDirectory(dataDir);
                    try {
                        string sentFile = Path.Combine(dataDir, "Sent.lua");
                        Net.EnsureSafeAddonFile(sentFile);
                        File.WriteAllText(sentFile, FloorUpload.SentLua(marks, DateTimeOffset.UtcNow.ToUnixTimeSeconds()));
                    } catch (Exception sx) { Log("sent marker: " + sx.Message); }
                    // Live.lua always exists, so WoW never warns about a listed file that isn't there;
                    // the live timer fills it every 2 minutes
                    try {
                        string liveFile = Path.Combine(dataDir, "Live.lua");
                        Net.EnsureSafeAddonFile(liveFile);
                        if (!File.Exists(liveFile))
                            File.WriteAllText(liveFile, "-- Live prices from the Floor appear here: the ForeverTicker app fetches them every 2 minutes.\r\n");
                    } catch (Exception lx) { Log("live placeholder: " + lx.Message); }
                    string dataFile = Path.Combine(dataDir, "Data.lua");
                    tmp = Path.Combine(dataDir, "Data.lua.tmp");
                    Net.EnsureAllowed(url);
                    Net.EnsureSafeAddonFile(tmp);
                    using (var wc = Net.Client()) wc.DownloadFile(url, tmp);
                    string head;
                    using (var sr = new StreamReader(tmp, Encoding.UTF8)) { var buf = new char[600]; int n = sr.ReadBlock(buf, 0, buf.Length); head = new string(buf, 0, n); }
                    if (!head.Contains("ForeverTickerData = {") || !head.Contains("format = 2"))
                        throw new InvalidDataException("the price file isn't in the expected format");
                    if (File.Exists(dataFile)) File.Delete(dataFile);
                    File.Move(tmp, dataFile);
                    WriteDataToc(addonDir, dataDir);       // after the files it lists exist
                    // Addon 2.0-2.2 still load ForeverTicker\Data.lua: keep it fresh for them
                    string oldToc = Path.Combine(addonDir, "ForeverTicker.toc");
                    if (File.Exists(oldToc) && Regex.IsMatch(File.ReadAllText(oldToc), @"^\s*Data\.lua\s*$", RegexOptions.Multiline)) {
                        string legacy = Path.Combine(addonDir, "Data.lua");
                        Net.EnsureSafeAddonFile(legacy);
                        File.Copy(dataFile, legacy, true);
                    }
                    long kb = new FileInfo(dataFile).Length / 1024;
                    SetStatus("Prices for " + houseName + " updated (" + kb + " KB)" + addonNote + shareNote, AccentGreen,
                        "Last sync " + DateTime.Now.ToString("h:mm tt") + "  -  type /reload in WoW to load new prices");
                } catch (Exception ex) {
                    try { if (tmp != null && File.Exists(tmp)) File.Delete(tmp); } catch { }
                    Log("sync: " + ex);
                    SetStatus("Sync failed: " + Short(ex.Message), AccentRed, "Will retry at the next sync  -  details: %APPDATA%\\ForeverTicker\\floor.log");
                } finally {
                    syncing = false;
                    try { BeginInvoke(new Action(() => { btnSync.Enabled = true; btnSync.Text = "Sync now"; btnSync.Invalidate(); })); } catch { }
                }
            });
        }

        // ForeverTicker_Data\ForeverTicker_Data.toc, with the same Interface number as the addon
        static void WriteDataToc(string addonDir, string dataDir) {
            string iface = "16001";
            try {
                var m = Regex.Match(File.ReadAllText(Path.Combine(addonDir, "ForeverTicker.toc")), @"## Interface:\s*([0-9, ]+)");
                if (m.Success) iface = m.Groups[1].Value.Trim();
            } catch { }
            string toc = "## Interface: " + iface + "\r\n## Title: ForeverTicker Data\r\n"
                + "## Notes: Prices for ForeverTicker, written by the ForeverTicker app. Don't delete: the app keeps it fresh.\r\n"
                + "## Author: ForeverTicker\r\n## Version: 1\r\n\r\nData.lua\r\n";
            // only list files that are there: WoW warns about a listed file it can't load
            foreach (string f in new[] { "Sent.lua", "Live.lua" })
                if (File.Exists(Path.Combine(dataDir, f))) toc += f + "\r\n";
            string path = Path.Combine(dataDir, "ForeverTicker_Data.toc");
            Net.EnsureSafeAddonFile(path);
            if (!File.Exists(path) || File.ReadAllText(path) != toc) File.WriteAllText(path, toc);
        }

        static string Short(string s) {
            s = (s ?? "").Replace("\r", " ").Replace("\n", " ");
            return s.Length > 70 ? s.Substring(0, 70) + "..." : s;
        }

        static void Upload(string json) {
            string url = Net.Api + "/api/floor/upload";
            Net.EnsureAllowed(url);
            byte[] body = Encoding.UTF8.GetBytes(json);
            var req = (HttpWebRequest)WebRequest.Create(url);
            req.Method = "POST";
            req.UserAgent = "ForeverTicker-Floor/" + AppVersion;
            req.ContentType = "application/json; charset=utf-8";
            req.ContentLength = body.Length;
            req.Timeout = 30000;
            using (var rs = req.GetRequestStream()) rs.Write(body, 0, body.Length);
            try {
                using (var resp = (HttpWebResponse)req.GetResponse()) { }
            } catch (WebException wex) {
                var r = wex.Response as HttpWebResponse;
                string detail = "";
                if (r != null) using (var sr = new StreamReader(r.GetResponseStream())) detail = sr.ReadToEnd();
                throw new InvalidOperationException((r != null ? ((int)r.StatusCode) + " " : "") + (detail.Length > 0 ? detail : wex.Message));
            }
        }
    }

    static class Program {
        [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr flag);

        public static bool JustUpdated;

        [STAThread]
        static void Main(string[] args) {
            bool tray = Array.IndexOf(args, "--tray") >= 0;
            JustUpdated = Array.IndexOf(args, "--updated") >= 0;
            using (var single = new Mutex(true, "ForeverTickerFloor-1", out bool first)) {
                // right after a self-update the old copy may still be closing: wait for it
                if (!first && JustUpdated) {
                    try { first = single.WaitOne(15000); } catch (AbandonedMutexException) { first = true; }
                }
                if (!first) {
                    if (!tray) MessageBox.Show("ForeverTicker Floor is already running. Look for its icon in the tray (by the clock).", "ForeverTicker Floor");
                    return;
                }
                try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch { }
                ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;   // TLS 1.2
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new MainForm(tray));
            }
        }
    }
}
