using System.Security.Cryptography;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.IO.Compression;

namespace ForeverTickerSync {
    class HouseItem {
        public int Id;
        public string Name;
        public HouseItem(int id, string name) { Id = id; Name = name; }
        public override string ToString() { return Name; }
    }

    class ScanRow {
        public int ItemId;
        public long MinC;
        public long P5C;
        public int Qty;
    }

    class TradeRow {
        public long Ts;
        public string EventType;
        public int ItemId;
        public int Qty;
        public long UnitC;
        public long GrossC;
        public long CutC;
        public long NetC;
    }

    // One disenchant: [cast_ts, source item, mat, qty, (mat, qty)...] — item IDs and counts only
    class DisenchantRow {
        public long Ts;
        public int SrcItemId;
        public List<int> MatQty = new List<int>();
    }

    // WoW Forever game facts (opt-in shareGameData): profession, recipe/item and numbers only
    class GameDataRow {
        public string Kind;   // "skill", "trainer" or "vendor"
        public long Ts;
        public List<string> Fields = new List<string>();
    }

    class ParsedCrowdData {
        public bool ShareScans;
        public bool ShareTrades;
        public bool ShareDisenchants;
        public bool ShareGameData;
        public List<GameDataRow> GameData = new List<GameDataRow>();
        public long ScanTs;
        public List<ScanRow> Scans = new List<ScanRow>();
        public List<TradeRow> Trades = new List<TradeRow>();
        public List<DisenchantRow> Disenchants = new List<DisenchantRow>();
    }

    static class LuaSavedVarsParser {
        static string StripComments(string s) {
            return Regex.Replace(s, @"--[^\r\n]*", "", RegexOptions.Multiline);
        }

        static string ExtractTableBlock(string src, string keyName) {
            var m = Regex.Match(src, @"\[\""" + Regex.Escape(keyName) + @"\""\]\s*=\s*\{");
            if (!m.Success) return null;
            int start = m.Index + m.Length - 1;
            int depth = 0;
            for (int i = start; i < src.Length; i++) {
                char c = src[i];
                if (c == '{') depth++;
                else if (c == '}') {
                    depth--;
                    if (depth == 0) {
                        return src.Substring(start + 1, i - start - 1);
                    }
                }
            }
            return null;
        }

        static bool ReadBool(string src, string keyName) {
            var m = Regex.Match(src, @"\[\""" + Regex.Escape(keyName) + @"\""\]\s*=\s*(true|false)");
            return m.Success && m.Groups[1].Value == "true";
        }

        static long ReadLong(string src, string keyName) {
            var m = Regex.Match(src, @"\[\""" + Regex.Escape(keyName) + @"\""\]\s*=\s*(\d+)");
            long v;
            return (m.Success && long.TryParse(m.Groups[1].Value, out v)) ? v : 0;
        }

        static void ParseGameData(string exportBlock, string key, string kind, int nFields, long lastTs, List<GameDataRow> outList) {
            string block = ExtractTableBlock(exportBlock, key);
            if (block == null) return;
            foreach (Match m in Regex.Matches(block, @"\{([^{}]*)\}")) {
                var parts = new List<string>();
                foreach (string piece in m.Groups[1].Value.Split(new char[] { ',' })) {
                    string t = piece.Trim();
                    if (t.Length > 0) parts.Add(t.Trim(new char[] { '"' }));
                }
                if (parts.Count != nFields) continue;
                long ts;
                if (!long.TryParse(parts[0], out ts) || ts <= lastTs) continue;
                var row = new GameDataRow { Kind = kind, Ts = ts };
                for (int i = 1; i < parts.Count; i++) {
                    string f = parts[i];
                    row.Fields.Add(f.Length > 80 ? f.Substring(0, 80) : f);
                }
                outList.Add(row);
            }
        }

        static string JsonStr(string s) {
            var sb = new StringBuilder("\"");
            foreach (char c in s ?? "") {
                if (c == '"' || c == '\\') sb.Append('\\').Append(c);
                else if (c < ' ') sb.Append(' ');
                else sb.Append(c);
            }
            return sb.Append('"').ToString();
        }

        public static ParsedCrowdData ParseFile(string path, long lastScanTs, long lastTradeTs, long lastDeTs, long lastGdTs) {
            var res = new ParsedCrowdData();
            if (!File.Exists(path)) return res;

            string raw;
            using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            using (var sr = new StreamReader(fs, Encoding.UTF8)) {
                raw = sr.ReadToEnd();
            }

            string clean = StripComments(raw);
            // alpha.63+: one switch (shareData). Older addons wrote four separate flags.
            bool shareAll = ReadBool(clean, "shareData");
            res.ShareScans = shareAll || ReadBool(clean, "shareScans");
            res.ShareTrades = shareAll || ReadBool(clean, "shareTrades");
            res.ShareDisenchants = shareAll || ReadBool(clean, "shareDisenchants");
            res.ShareGameData = shareAll || ReadBool(clean, "shareGameData");
            if (!res.ShareScans && !res.ShareTrades && !res.ShareDisenchants && !res.ShareGameData) return res;

            string exportBlock = ExtractTableBlock(clean, "crowdExport");

            if (res.ShareScans) {
                long expScanTs = exportBlock != null ? ReadLong(exportBlock, "scanTs") : 0;
                string localBlock = ExtractTableBlock(clean, "localScan");
                if (localBlock != null) {
                    long locTs = ReadLong(localBlock, "ts");
                    long effTs = expScanTs > 0 ? expScanTs : locTs;
                    if (effTs > 0 && effTs > lastScanTs) {
                        res.ScanTs = effTs;
                        string itemsBlock = ExtractTableBlock(localBlock, "items");
                        if (itemsBlock != null) {
                            var itemMatches = Regex.Matches(itemsBlock, @"\[(\d+)\]\s*=\s*\{([^{}]*)\}", RegexOptions.Singleline);
                            foreach (Match im in itemMatches) {
                                int itemId;
                                if (!int.TryParse(im.Groups[1].Value, out itemId) || itemId <= 0) continue;
                                string body = im.Groups[2].Value;
                                long mn = ReadLong(body, "min");
                                long p5 = ReadLong(body, "p5");
                                int qty = (int)ReadLong(body, "qty");
                                if (p5 <= 0) p5 = mn;
                                if (mn <= 0) mn = p5;
                                if (mn > 0 && p5 > 0 && qty > 0) {
                                    res.Scans.Add(new ScanRow { ItemId = itemId, MinC = mn, P5C = p5, Qty = qty });
                                }
                            }
                        }
                    }
                }
            }

            if (res.ShareTrades && exportBlock != null) {
                string tradesBlock = ExtractTableBlock(exportBlock, "trades");
                if (tradesBlock != null) {
                    var rowMatches = Regex.Matches(tradesBlock, @"\{([^{}]*)\}");
                    foreach (Match rm in rowMatches) {
                        string[] parts = rm.Groups[1].Value.Split(new char[] { ',' });
                        if (parts.Length < 8) continue;
                        long ts, unitC, grossC, cutC, netC;
                        int itemId, qty;
                        string etype = parts[1].Trim().Trim(new char[] { '"' }).ToLowerInvariant();
                        if (etype != "buy" && etype != "sell" && etype != "post") continue;
                        if (!long.TryParse(parts[0].Trim(), out ts) || ts <= lastTradeTs) continue;
                        if (!int.TryParse(parts[2].Trim(), out itemId) || itemId <= 0) continue;
                        if (!int.TryParse(parts[3].Trim(), out qty) || qty <= 0) continue;
                        if (!long.TryParse(parts[4].Trim(), out unitC) || unitC <= 0) continue;
                        if (!long.TryParse(parts[5].Trim(), out grossC) || grossC <= 0) continue;
                        if (!long.TryParse(parts[6].Trim(), out cutC) || cutC < 0) cutC = 0;
                        if (!long.TryParse(parts[7].Trim(), out netC) || netC < 0) netC = Math.Max(0, grossC - cutC);

                        res.Trades.Add(new TradeRow {
                            Ts = ts, EventType = etype, ItemId = itemId, Qty = qty,
                            UnitC = unitC, GrossC = grossC, CutC = cutC, NetC = netC
                        });
                    }
                }
            }

            if (res.ShareDisenchants && exportBlock != null) {
                string deBlock = ExtractTableBlock(exportBlock, "disenchants");
                if (deBlock != null) {
                    var deMatches = Regex.Matches(deBlock, @"\{([^{}]*)\}");
                    foreach (Match dm in deMatches) {
                        // WoW writes a trailing ",\n" after the last value: drop blank pieces before counting fields
                        var partList = new List<string>();
                        foreach (string piece in dm.Groups[1].Value.Split(new char[] { ',' })) {
                            string t = piece.Trim();
                            if (t.Length > 0) partList.Add(t);
                        }
                        string[] parts = partList.ToArray();
                        // ts, src, then 1-3 (mat, qty) pairs
                        if (parts.Length < 4 || parts.Length > 8 || parts.Length % 2 != 0) continue;
                        long ts;
                        int src;
                        if (!long.TryParse(parts[0].Trim(), out ts) || ts <= lastDeTs) continue;
                        if (!int.TryParse(parts[1].Trim(), out src) || src <= 0) continue;
                        var row = new DisenchantRow { Ts = ts, SrcItemId = src };
                        bool ok = true;
                        for (int i = 2; i < parts.Length; i++) {
                            int v;
                            if (!int.TryParse(parts[i].Trim(), out v) || v <= 0) { ok = false; break; }
                            row.MatQty.Add(v);
                        }
                        if (ok) res.Disenchants.Add(row);
                    }
                }
            }

            if (res.ShareGameData && exportBlock != null) {
                // {ts, profession, skill, outItemId, color, recipe} / {ts, profession, reqSkill, cost, recipe} / {ts, itemId, price, stack, limited} / {ts, itemId, qty, unitSell}
                ParseGameData(exportBlock, "skillObs", "skill", 6, lastGdTs, res.GameData);
                ParseGameData(exportBlock, "trainerObs", "trainer", 5, lastGdTs, res.GameData);
                ParseGameData(exportBlock, "vendorObs", "vendor", 5, lastGdTs, res.GameData);
                // {ts, itemId, qty, unitSellCopper}: items sold to a vendor ("vendor rate")
                ParseGameData(exportBlock, "vendorSales", "vsale", 4, lastGdTs, res.GameData);
            }

            return res;
        }

        public static string BuildUploadJson(int houseId, ParsedCrowdData data) {
            var sb = new StringBuilder(Math.Max(256, data.Scans.Count * 28 + data.Trades.Count * 48));
            sb.Append("{\"house_id\":").Append(houseId);
            sb.Append(",\"scan_ts\":").Append(data.ScanTs);
            sb.Append(",\"scans\":[");
            for (int i = 0; i < data.Scans.Count; i++) {
                if (i > 0) sb.Append(',');
                var r = data.Scans[i];
                sb.Append('[').Append(r.ItemId).Append(',').Append(r.MinC).Append(',').Append(r.P5C).Append(',').Append(r.Qty).Append(']');
            }
            sb.Append("],\"trades\":[");
            for (int i = 0; i < data.Trades.Count; i++) {
                if (i > 0) sb.Append(',');
                var t = data.Trades[i];
                sb.Append('[').Append(t.Ts).Append(",\"").Append(t.EventType).Append("\",")
                  .Append(t.ItemId).Append(',').Append(t.Qty).Append(',')
                  .Append(t.UnitC).Append(',').Append(t.GrossC).Append(',')
                  .Append(t.CutC).Append(',').Append(t.NetC).Append(']');
            }
            sb.Append("],\"disenchants\":[");
            for (int i = 0; i < data.Disenchants.Count; i++) {
                if (i > 0) sb.Append(',');
                var d = data.Disenchants[i];
                sb.Append('[').Append(d.Ts).Append(',').Append(d.SrcItemId);
                foreach (int v in d.MatQty) sb.Append(',').Append(v);
                sb.Append(']');
            }
            sb.Append("],\"game_data\":[");
            for (int i = 0; i < data.GameData.Count; i++) {
                if (i > 0) sb.Append(',');
                var g = data.GameData[i];
                sb.Append('[').Append(JsonStr(g.Kind)).Append(',').Append(g.Ts);
                foreach (string f in g.Fields) sb.Append(',').Append(JsonStr(f));
                sb.Append(']');
            }
            sb.Append("]}");
            return sb.ToString();
        }
    }

    // Downloads official builds from GitHub Releases and verifies them.
    // SHA256SUMS.txt is signed in CI with a private key that only GitHub Actions
    // holds; the matching public key is compiled in below (stamped by release.yml).
    // A file is trusted only if its hash is listed in a correctly signed SHA256SUMS.txt.
    static class ReleaseVerifier {
        public const string Repo = "ForeverTicker/ForeverTicker";
        public const string PublicModulusHex = "__UPDATE_PUBLIC_MODULUS__";
        public const string PublicExponentHex = "010001";

        public class Release {
            public string Tag = "";
            public Dictionary<string, string> AssetUrls = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            public Dictionary<string, string> Sums = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        }

        public static bool KeyConfigured {
            get { return PublicModulusHex.Length > 64 && !PublicModulusHex.StartsWith("__"); }
        }

        static WebClient NewClient() {
            var wc = new WebClient();
            wc.Headers.Add("User-Agent", "ForeverTicker-Companion/" + MainForm.CompanionVersion);
            return wc;
        }

        public static byte[] HexToBytes(string hex) {
            hex = (hex ?? "").Trim();
            if (hex.Length % 2 == 1) hex = "0" + hex;
            var bytes = new byte[hex.Length / 2];
            for (int i = 0; i < bytes.Length; i++)
                bytes[i] = Convert.ToByte(hex.Substring(i * 2, 2), 16);
            return bytes;
        }

        public static bool VerifySignature(byte[] data, byte[] signature) {
            if (!KeyConfigured) return false;
            var p = new RSAParameters {
                Modulus = HexToBytes(PublicModulusHex),
                Exponent = HexToBytes(PublicExponentHex)
            };
            using (var rsa = new RSACng()) {
                rsa.ImportParameters(p);
                return rsa.VerifyData(data, signature, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
            }
        }

        public static string Sha256Hex(byte[] data) {
            using (var sha = SHA256.Create()) {
                var sb = new StringBuilder(64);
                foreach (byte b in sha.ComputeHash(data)) sb.Append(b.ToString("x2"));
                return sb.ToString();
            }
        }

        // Fetches the latest release and its verified checksum list. Throws on any failure.
        public static Release FetchLatestVerified() {
            if (!KeyConfigured)
                throw new InvalidOperationException("this build has no update signing key; download updates manually from GitHub Releases");
            var rel = new Release();
            string apiUrl = "https://api.github.com/repos/" + Repo + "/releases/latest";
            string json;
            using (var wc = NewClient()) {
                wc.Headers.Add("Accept", "application/vnd.github+json");
                MainForm.EnsureAllowedHttpsUrl(apiUrl);
                json = wc.DownloadString(apiUrl);
            }
            var root = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
            object tagObj;
            if (root.TryGetValue("tag_name", out tagObj) && tagObj != null) rel.Tag = tagObj.ToString();
            object assetsObj;
            if (root.TryGetValue("assets", out assetsObj) && assetsObj is System.Collections.IEnumerable) {
                foreach (object a in (System.Collections.IEnumerable)assetsObj) {
                    var asset = a as Dictionary<string, object>;
                    if (asset == null) continue;
                    object n, u;
                    if (asset.TryGetValue("name", out n) && asset.TryGetValue("browser_download_url", out u) && n != null && u != null)
                        rel.AssetUrls[n.ToString()] = u.ToString();
                }
            }

            byte[] sumsBytes = Download(rel, "SHA256SUMS.txt");
            byte[] sigBytes = Convert.FromBase64String(Encoding.ASCII.GetString(Download(rel, "SHA256SUMS.txt.sig")).Trim());
            if (!VerifySignature(sumsBytes, sigBytes))
                throw new InvalidOperationException("SHA256SUMS.txt signature is invalid; refusing to update");

            foreach (string raw in Encoding.UTF8.GetString(sumsBytes).Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)) {
                string line = raw.Trim().TrimStart('﻿');
                var m = Regex.Match(line, "^([0-9a-fA-F]{64})\\s+\\*?(.+)$");
                if (m.Success) rel.Sums[m.Groups[2].Value.Trim()] = m.Groups[1].Value.ToLowerInvariant();
            }
            return rel;
        }

        static byte[] Download(Release rel, string assetName) {
            string url;
            if (!rel.AssetUrls.TryGetValue(assetName, out url))
                throw new InvalidOperationException("release " + rel.Tag + " has no " + assetName);
            MainForm.EnsureAllowedHttpsUrl(url);
            using (var wc = NewClient()) return wc.DownloadData(url);
        }

        // Downloads an asset and returns it only if its hash matches the signed list.
        public static byte[] DownloadVerified(Release rel, string assetName) {
            string expected;
            if (!rel.Sums.TryGetValue(assetName, out expected))
                throw new InvalidOperationException(assetName + " is not listed in the signed SHA256SUMS.txt");
            byte[] data = Download(rel, assetName);
            if (!string.Equals(Sha256Hex(data), expected, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException(assetName + " failed SHA-256 verification");
            return data;
        }

        // Addon files (Core.lua, ForeverTicker.toc, icon.tga) from the verified release zip,
        // re-checked at most every 6 hours to stay well under GitHub's API rate limit.
        static Dictionary<string, byte[]> cachedAddonFiles;
        static DateTime cachedAddonAt = DateTime.MinValue;
        static DateTime lastAddonFailureAt = DateTime.MinValue;
        static readonly object addonLock = new object();

        public static Dictionary<string, byte[]> GetVerifiedAddonFiles() {
            lock (addonLock) {
                if (cachedAddonFiles != null && (DateTime.UtcNow - cachedAddonAt).TotalHours < 6)
                    return cachedAddonFiles;
                if ((DateTime.UtcNow - lastAddonFailureAt).TotalMinutes < 30)
                    throw new InvalidOperationException("waiting before retrying GitHub");
                try {
                    var rel = FetchLatestVerified();
                    byte[] zipBytes = DownloadVerified(rel, "ForeverTicker-Addon.zip");
                    var files = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
                    using (var ms = new MemoryStream(zipBytes))
                    using (var zip = new ZipArchive(ms, ZipArchiveMode.Read)) {
                        foreach (string name in new[] { "ForeverTicker.toc", "Core.lua", "icon.tga" }) {
                            var entry = zip.GetEntry("ForeverTicker/" + name);
                            if (entry == null) continue;
                            using (var es = entry.Open())
                            using (var outMs = new MemoryStream()) {
                                es.CopyTo(outMs);
                                files[name] = outMs.ToArray();
                            }
                        }
                    }
                    if (!files.ContainsKey("Core.lua") || !files.ContainsKey("ForeverTicker.toc"))
                        throw new InvalidOperationException("release zip is missing addon files");
                    cachedAddonFiles = files;
                    cachedAddonAt = DateTime.UtcNow;
                    return files;
                } catch {
                    lastAddonFailureAt = DateTime.UtcNow;
                    throw;
                }
            }
        }
    }

    class RoundedButton : Control {
        public Color FillColor { get; set; }
        public Color HoverColor { get; set; }
        public Color BorderColor { get; set; }
        public int CornerRadius { get; set; }
        private bool hovering = false;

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
            using (var path = GetRoundPath(rect, CornerRadius))
            using (var brush = new SolidBrush(bg))
            using (var pen = new Pen(BorderColor, 1f)) {
                e.Graphics.FillPath(brush, path);
                e.Graphics.DrawPath(pen, path);
            }
            TextRenderer.DrawText(e.Graphics, Text, Font, rect, fg, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
        }

        public static GraphicsPath GetRoundPath(Rectangle r, int radius) {
            int d = radius * 2;
            var path = new GraphicsPath();
            path.AddArc(r.X, r.Y, d, d, 180, 90);
            path.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            path.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }
    }

    class MainForm : Form {
        private static readonly string[] AllowedHosts = new string[] {
            "foreverticker.com",
            "www.foreverticker.com",
            "github.com",
            "api.github.com",
            "objects.githubusercontent.com",
            "release-assets.githubusercontent.com"
        };

        internal static void EnsureAllowedHttpsUrl(string rawUrl) {
            Uri uri = new Uri(rawUrl);
            if (!string.Equals(uri.Scheme, "https", StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Blocked non-HTTPS URL: " + rawUrl);
            foreach (string h in AllowedHosts) {
                if (string.Equals(uri.Host, h, StringComparison.OrdinalIgnoreCase))
                    return;
            }
            throw new InvalidOperationException("Blocked untrusted download host: " + uri.Host);
        }

        private static void EnsureSafeAddonFile(string filePath) {
            string full = Path.GetFullPath(filePath).Replace('/', '\\');
            if (full.IndexOf("\\Interface\\AddOns\\ForeverTicker\\", StringComparison.OrdinalIgnoreCase) < 0)
                throw new InvalidOperationException("Blocked write outside AddOn folder: " + full);
        }

        public const string CompanionVersion = "0.1.0-alpha.60";
        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        static readonly Color BgDark      = Color.FromArgb(11, 18, 32);
        static readonly Color CardBg      = Color.FromArgb(18, 28, 48);
        static readonly Color InputBg     = Color.FromArgb(13, 21, 37);
        static readonly Color BorderCol   = Color.FromArgb(42, 60, 92);
        static readonly Color TextPrimary = Color.FromArgb(241, 245, 249);
        static readonly Color TextMuted   = Color.FromArgb(148, 163, 184);
        static readonly Color AccentCyan  = Color.FromArgb(56, 189, 248);
        static readonly Color CyanHover   = Color.FromArgb(96, 205, 252);
        static readonly Color CardHover   = Color.FromArgb(26, 40, 68);
        static readonly Color AccentGold  = Color.FromArgb(245, 158, 11);
        static readonly Color AccentGreen = Color.FromArgb(74, 222, 128);
        static readonly Color AccentRed   = Color.FromArgb(248, 113, 113);

        static readonly HouseItem[] Houses = new HouseItem[] {
            new HouseItem(113, "US PvP - Horde"),
            new HouseItem(110, "US PvP - Alliance"),
            new HouseItem(114, "US PvE - Horde"),
            new HouseItem(111, "US PvE - Alliance"),
            new HouseItem(124, "US RP-PvP - Horde"),
            new HouseItem(123, "US RP-PvP - Alliance"),
            new HouseItem(120, "US RP - Horde"),
            new HouseItem(119, "US RP - Alliance"),
            new HouseItem(10113, "EU PvP - Horde"),
            new HouseItem(10110, "EU PvP - Alliance"),
            new HouseItem(10114, "EU PvE - Horde"),
            new HouseItem(10111, "EU PvE - Alliance"),
            new HouseItem(10124, "EU RP-PvP - Horde"),
            new HouseItem(10123, "EU RP-PvP - Alliance"),
            new HouseItem(10120, "EU RP - Horde"),
            new HouseItem(10119, "EU RP - Alliance"),
            new HouseItem(20113, "KR PvP - Horde"),
            new HouseItem(20110, "KR PvP - Alliance"),
            new HouseItem(20114, "KR PvE - Horde"),
            new HouseItem(20111, "KR PvE - Alliance"),
            new HouseItem(30113, "TW PvP - Horde"),
            new HouseItem(30110, "TW PvP - Alliance"),
            new HouseItem(30114, "TW PvE - Horde"),
            new HouseItem(30111, "TW PvE - Alliance")
        };

        float dpiScale = 1.0f;
        ComboBox cmbHouse;
        TextBox txtPath;
        ComboBox cmbInterval;
        CheckBox chkAutoAddon;
        CheckBox chkShareCrowd;
        CheckBox chkCloseToTray;
        bool forceExit = false;
        RoundedButton btnSync;
        RoundedButton btnWeb;
        Label lblStatus;
        Label lblLastSync;
        NotifyIcon trayIcon;
        System.Windows.Forms.Timer syncTimer;
        System.Windows.Forms.Timer watcherDebounce;
        FileSystemWatcher svWatcher;
        bool isSyncing = false;
        long lastUploadedScanTs = 0;
        long lastUploadedTradeTs = 0;
        long lastUploadedDeTs = 0;
        long lastUploadedGdTs = 0;

        int S(int px) { return (int)Math.Round(px * dpiScale); }

        string ConfigPath {
            get {
                string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "ForeverTicker");
                Directory.CreateDirectory(dir);
                return Path.Combine(dir, "config.ini");
            }
        }

        public MainForm() {
            using (var g = CreateGraphics()) { dpiScale = g.DpiX / 96f; }
            Text = "ForeverTicker";
            AutoScaleMode = AutoScaleMode.None;
            ClientSize = new Size(S(520), S(622));
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = BgDark;
            ForeColor = TextPrimary;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular, GraphicsUnit.Point);
            Icon = CreateAppIcon();

            BuildUI();
            LoadConfig();
            SetupTrayAndTimer();
            SetupSavedVarsWatcher();
        }

        protected override void OnHandleCreated(EventArgs e) {
            base.OnHandleCreated(e);
            try {
                int dark = 1;
                DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int));
            } catch { }
        }

        Icon CreateAppIcon() {
            var bmp = new Bitmap(64, 64);
            using (var g = Graphics.FromImage(bmp)) {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);

                using (var path = RoundedButton.GetRoundPath(new Rectangle(2, 2, 60, 60), 14))
                using (var bg = new SolidBrush(CardBg))
                using (var pen = new Pen(AccentCyan, 3f)) {
                    g.FillPath(bg, path);
                    g.DrawPath(pen, path);
                }

                using (var blockPath = RoundedButton.GetRoundPath(new Rectangle(12, 47, 26, 7), 3))
                using (var bBlock = new SolidBrush(AccentCyan)) {
                    g.FillPath(bBlock, blockPath);
                }

                g.TranslateTransform(32, 31);
                g.RotateTransform(-40f);

                using (var handlePath = RoundedButton.GetRoundPath(new Rectangle(-3, 2, 6, 23), 2))
                using (var bHandle = new SolidBrush(Color.FromArgb(217, 119, 6))) {
                    g.FillPath(bHandle, handlePath);
                }
                using (var headPath = RoundedButton.GetRoundPath(new Rectangle(-14, -10, 28, 13), 3))
                using (var bHead = new SolidBrush(AccentGold)) {
                    g.FillPath(bHead, headPath);
                }
                using (var bLight = new SolidBrush(Color.FromArgb(253, 224, 71))) {
                    g.FillRectangle(bLight, -13, -10, 4, 13);
                    g.FillRectangle(bLight, 9, -10, 4, 13);
                }
                g.ResetTransform();
            }
            return Icon.FromHandle(bmp.GetHicon());
        }

        void BuildUI() {
            int pad = S(24);
            int w = ClientSize.Width - (pad * 2);

            var pnlHeader = new Panel { Dock = DockStyle.Top, Height = S(78), BackColor = CardBg };
            pnlHeader.Paint += (s, e) => {
                e.Graphics.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
                using (var fBrand = new Font("Segoe UI", 17f, FontStyle.Bold, GraphicsUnit.Point))
                using (var fSub = new Font("Segoe UI", 8.5f, FontStyle.Regular, GraphicsUnit.Point))
                using (var pen = new Pen(BorderCol, 1f)) {
                    var sz1 = TextRenderer.MeasureText(e.Graphics, "Forever", fBrand, Size.Empty, TextFormatFlags.NoPadding);
                    TextRenderer.DrawText(e.Graphics, "Forever", fBrand, new Point(pad, S(14)), AccentGold, TextFormatFlags.NoPadding);
                    TextRenderer.DrawText(e.Graphics, "Ticker", fBrand, new Point(pad + sz1.Width, S(14)), AccentCyan, TextFormatFlags.NoPadding);
                    TextRenderer.DrawText(e.Graphics, "Math Done For You • Crowdsourced AH • No Ads or Sign-Up • v" + CompanionVersion, fSub, new Point(pad + S(1), S(48)), TextMuted, TextFormatFlags.NoPadding);
                    e.Graphics.DrawLine(pen, 0, pnlHeader.Height - 1, pnlHeader.Width, pnlHeader.Height - 1);
                }
            };
            Controls.Add(pnlHeader);

            int y = S(94);

            Controls.Add(MakeSectionLabel("AUCTION HOUSE", pad, y));
            y += S(20);
            cmbHouse = MakeDarkCombo(pad, y, w);
            cmbHouse.Items.AddRange(Houses);
            cmbHouse.SelectedIndex = 0;
            cmbHouse.SelectedIndexChanged += (s, e) => SaveConfig();
            Controls.Add(cmbHouse);

            y += S(46);
            Controls.Add(MakeSectionLabel("WOW ADDONS FOLDER (Interface\\AddOns)", pad, y));
            y += S(20);
            int browseW = S(96);
            int gap = S(10);
            int boxH = S(34);

            var pnlPath = new Panel { Location = new Point(pad, y), Size = new Size(w - browseW - gap, boxH), BackColor = InputBg };
            pnlPath.Paint += (s, e) => {
                using (var pen = new Pen(BorderCol, 1f))
                    e.Graphics.DrawRectangle(pen, 0, 0, pnlPath.Width - 1, pnlPath.Height - 1);
            };
            txtPath = new TextBox {
                Location = new Point(S(10), S(7)),
                Size = new Size(pnlPath.Width - S(20), S(20)),
                BackColor = InputBg,
                ForeColor = TextPrimary,
                BorderStyle = BorderStyle.None
            };
            pnlPath.Controls.Add(txtPath);

            var btnBrowse = new RoundedButton {
                Text = "Browse...",
                Location = new Point(pad + w - browseW, y),
                Size = new Size(browseW, boxH),
                FillColor = CardBg,
                HoverColor = CardHover,
                BorderColor = BorderCol,
                ForeColor = TextPrimary,
                CornerRadius = S(6),
                Font = new Font("Segoe UI", 9f, FontStyle.Regular)
            };
            btnBrowse.Click += (s, e) => {
                using (var fbd = new FolderBrowserDialog { Description = "Select your WoW Interface\\AddOns folder" }) {
                    if (Directory.Exists(txtPath.Text)) fbd.SelectedPath = txtPath.Text;
                    if (fbd.ShowDialog() == DialogResult.OK) {
                        txtPath.Text = fbd.SelectedPath;
                        SaveConfig();
                        SetupSavedVarsWatcher();
                    }
                }
            };
            Controls.AddRange(new Control[] { pnlPath, btnBrowse });

            y += S(46);
            Controls.Add(MakeSectionLabel("AUTO-SYNC INTERVAL", pad, y));
            y += S(20);
            cmbInterval = MakeDarkCombo(pad, y, S(240));
            cmbInterval.Items.AddRange(new object[] { "Every 15 minutes (Live)", "Every 30 minutes", "Every 60 minutes", "Manual only" });
            cmbInterval.SelectedIndex = 0;
            cmbInterval.SelectedIndexChanged += (s, e) => { SaveConfig(); UpdateTimerInterval(); };
            Controls.Add(cmbInterval);

            y += S(46);
            var pnlCrowd = new Panel { Location = new Point(pad, y), Size = new Size(w, S(64)), BackColor = CardBg };
            pnlCrowd.Paint += (s, e) => {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                using (var path = RoundedButton.GetRoundPath(new Rectangle(0, 0, pnlCrowd.Width - 1, pnlCrowd.Height - 1), S(8)))
                using (var pen = new Pen(chkShareCrowd != null && chkShareCrowd.Checked ? AccentGreen : BorderCol, 1f))
                    e.Graphics.DrawPath(pen, path);
            };
            chkShareCrowd = new CheckBox {
                Text = "Share anonymous AH scans && trades (100% opt-in)",
                Location = new Point(S(12), S(9)),
                Size = new Size(w - S(24), S(22)),
                ForeColor = AccentGreen,
                BackColor = CardBg,
                Checked = false,
                Cursor = Cursors.Hand,
                Font = new Font("Segoe UI", 9.25f, FontStyle.Bold)
            };
            chkShareCrowd.CheckedChanged += (s, e) => {
                SaveConfig();
                pnlCrowd.Invalidate();
            };
            var lblCrowdSub = new Label {
                Text = "Open-source community data — no accounts, ads, cookies, or tracking. Requires /ft opt-in; sends only item ID, price, quantity, and 5% AH cut.",
                Location = new Point(S(28), S(32)),
                Size = new Size(w - S(40), S(28)),
                ForeColor = TextMuted,
                BackColor = CardBg,
                Font = new Font("Segoe UI", 7.8f)
            };
            pnlCrowd.Controls.AddRange(new Control[] { chkShareCrowd, lblCrowdSub });
            Controls.Add(pnlCrowd);

            y += S(74);
            chkAutoAddon = new CheckBox {
                Text = "Just download & run — auto-installs AddOn and keeps data fresh",
                Location = new Point(pad, y),
                Size = new Size(w, S(24)),
                ForeColor = TextPrimary,
                BackColor = BgDark,
                Checked = true,
                Cursor = Cursors.Hand,
                Font = new Font("Segoe UI", 9f, FontStyle.Regular)
            };
            chkAutoAddon.CheckedChanged += (s, e) => SaveConfig();
            Controls.Add(chkAutoAddon);

            y += S(26);
            chkCloseToTray = new CheckBox {
                Text = "Minimize to system tray when closing",
                Location = new Point(pad, y),
                Size = new Size(w, S(24)),
                ForeColor = TextPrimary,
                BackColor = BgDark,
                Checked = true,
                Cursor = Cursors.Hand,
                Font = new Font("Segoe UI", 9f, FontStyle.Regular)
            };
            chkCloseToTray.CheckedChanged += (s, e) => SaveConfig();
            Controls.Add(chkCloseToTray);

            y += S(34);
            int btnW = (w - S(12)) / 2;
            int btnH = S(42);
            btnSync = new RoundedButton {
                Text = "Sync Now",
                Location = new Point(pad, y),
                Size = new Size(btnW, btnH),
                FillColor = AccentCyan,
                HoverColor = CyanHover,
                BorderColor = AccentCyan,
                ForeColor = BgDark,
                CornerRadius = S(8),
                Font = new Font("Segoe UI", 10f, FontStyle.Bold)
            };
            btnSync.Click += (s, e) => TriggerSync();

            btnWeb = new RoundedButton {
                Text = "Open ForeverTicker.com",
                Location = new Point(pad + btnW + S(12), y),
                Size = new Size(btnW, btnH),
                FillColor = CardBg,
                HoverColor = CardHover,
                BorderColor = AccentCyan,
                ForeColor = AccentCyan,
                CornerRadius = S(8),
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold)
            };
            btnWeb.Click += (s, e) => {
                var h = cmbHouse.SelectedItem as HouseItem;
                Process.Start(new ProcessStartInfo("https://foreverticker.com/?house=" + (h != null ? h.Id : 110)) { UseShellExecute = true });
            };
            Controls.AddRange(new Control[] { btnSync, btnWeb });

        y += S(50);
        var btnCheckUpdate = new RoundedButton {
            Text = "Check for Updates",
            Location = new Point(pad, y),
            Size = new Size(w, S(38)),
            FillColor = CardBg,
            HoverColor = CardHover,
            BorderColor = BorderCol,
            ForeColor = TextPrimary,
            CornerRadius = S(8),
            Font = new Font("Segoe UI", 9f, FontStyle.Bold)
        };
        btnCheckUpdate.Click += (s, e) => {
            btnCheckUpdate.Enabled = false;
            string statusMsg;
            bool swapping = TrySelfUpdate(out statusMsg);
            if (lblStatus != null) lblStatus.Text = statusMsg;
            if (lblLastSync != null) lblLastSync.Text = "Update check: " + DateTime.Now.ToString("HH:mm:ss") + "  •  Log: %TEMP%\\ForeverTicker-update.log";
            if (swapping) {
                Application.ExitThread();
            } else {
                btnCheckUpdate.Enabled = true;
                MessageBox.Show(
                    statusMsg + "\n\nLog file: %TEMP%\\ForeverTicker-update.log",
                    "ForeverTicker — Update Check",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
            }
        };
        Controls.Add(btnCheckUpdate);

            y += S(54);
            var pnlStatus = new Panel { Location = new Point(pad, y), Size = new Size(w, S(64)), BackColor = CardBg };
            pnlStatus.Paint += (s, e) => {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                using (var path = RoundedButton.GetRoundPath(new Rectangle(0, 0, pnlStatus.Width - 1, pnlStatus.Height - 1), S(8)))
                using (var pen = new Pen(BorderCol, 1f))
                    e.Graphics.DrawPath(pen, path);
            };
            lblStatus = new Label {
                Text = "Ready to sync live WoW: Forever AH data.",
                ForeColor = TextPrimary,
                Font = new Font("Segoe UI", 9.25f, FontStyle.Bold),
                Location = new Point(S(14), S(11)),
                Size = new Size(w - S(28), S(20))
            };
            lblLastSync = new Label {
                Text = "Last sync: Never  •  Runs quietly in system tray",
                ForeColor = TextMuted,
                Font = new Font("Segoe UI", 8.25f),
                Location = new Point(S(14), S(35)),
                Size = new Size(w - S(28), S(18))
            };
            pnlStatus.Controls.AddRange(new Control[] { lblStatus, lblLastSync });
            Controls.Add(pnlStatus);
        }

            static void AppendUpdateLog(string message) {
            try {
                string logPath = Path.Combine(Path.GetTempPath(), "ForeverTicker-update.log");
                string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " | " + message + Environment.NewLine;
                File.AppendAllText(logPath, line, Encoding.UTF8);
            } catch { }
        }

        static string ComputeFileSha256(string path) {
            using (var fs = File.OpenRead(path))
            using (var sha = SHA256.Create()) {
                byte[] hash = sha.ComputeHash(fs);
                var sb = new StringBuilder(hash.Length * 2);
                foreach (byte b in hash) sb.Append(b.ToString("x2"));
                return sb.ToString();
            }
        }

        static bool TrySelfUpdate(out string statusMsg) {
            statusMsg = "";
            try {
                string exePath = Application.ExecutablePath;
                AppendUpdateLog("Update check started. exePath=" + (exePath ?? "<null>"));
                if (string.IsNullOrEmpty(exePath) || !File.Exists(exePath)) {
                    statusMsg = "Self-update skipped: executable path not found";
                    AppendUpdateLog(statusMsg);
                    return false;
                }
                string localHash = ComputeFileSha256(exePath);
                AppendUpdateLog("Local SHA-256: " + localHash);

                // Official builds only: GitHub Releases + signed SHA256SUMS.txt
                var rel = ReleaseVerifier.FetchLatestVerified();
                string remoteHash;
                if (!rel.Sums.TryGetValue("ForeverTicker.exe", out remoteHash)) {
                    statusMsg = "Update check failed: release " + rel.Tag + " lists no ForeverTicker.exe";
                    AppendUpdateLog(statusMsg);
                    return false;
                }
                AppendUpdateLog("Release " + rel.Tag + " signed SHA-256: " + remoteHash);

                if (string.Equals(localHash, remoteHash, StringComparison.OrdinalIgnoreCase)) {
                    statusMsg = "You're on the latest ForeverTicker build (" + rel.Tag + ")";
                    AppendUpdateLog(statusMsg);
                    return false;
                }

                string stagedPath = exePath + ".new";
                AppendUpdateLog("Downloading " + rel.Tag + " to " + stagedPath);
                byte[] newExe = ReleaseVerifier.DownloadVerified(rel, "ForeverTicker.exe");
                File.WriteAllBytes(stagedPath, newExe);
                string stagedHash = ComputeFileSha256(stagedPath);
                AppendUpdateLog("Staged SHA-256: " + stagedHash);
                if (!string.Equals(stagedHash, remoteHash, StringComparison.OrdinalIgnoreCase)) {
                    try { File.Delete(stagedPath); } catch { }
                    statusMsg = "Update aborted: SHA-256 hash mismatch";
                    AppendUpdateLog(statusMsg);
                    return false;
                }

                string cmdArgs = "/C ping 127.0.0.1 -n 3 > nul & move /Y \"" + stagedPath + "\" \"" + exePath + "\" & start \"\" \"" + exePath + "\"";
                var psi = new ProcessStartInfo("cmd.exe", cmdArgs) {
                    CreateNoWindow = true,
                    UseShellExecute = false,
                    WindowStyle = ProcessWindowStyle.Hidden
                };
                AppendUpdateLog("Spawning updater swap helper: cmd.exe " + cmdArgs);
                Process.Start(psi);
                statusMsg = "Update verified; restarting ForeverTicker.exe...";
                AppendUpdateLog(statusMsg);
                return true;
            } catch (Exception ex) {
                statusMsg = "Update error: " + ex.Message;
                AppendUpdateLog(statusMsg + " | " + ex);
                return false;
            }
        }

        Label MakeSectionLabel(string text, int x, int y) {
            return new Label {
                Text = text,
                ForeColor = TextMuted,
                Font = new Font("Segoe UI", 8f, FontStyle.Bold),
                AutoSize = true,
                Location = new Point(x, y)
            };
        }

        ComboBox MakeDarkCombo(int x, int y, int w) {
            var cb = new ComboBox {
                Location = new Point(x, y),
                Size = new Size(w, S(34)),
                DropDownStyle = ComboBoxStyle.DropDownList,
                DrawMode = DrawMode.OwnerDrawFixed,
                ItemHeight = S(26),
                BackColor = InputBg,
                ForeColor = TextPrimary,
                FlatStyle = FlatStyle.Flat
            };
            cb.DrawItem += (s, e) => {
                if (e.Index < 0) return;
                bool sel = (e.State & DrawItemState.Selected) == DrawItemState.Selected;
                bool edit = (e.State & DrawItemState.ComboBoxEdit) == DrawItemState.ComboBoxEdit;
                Color bg = (sel && !edit) ? Color.FromArgb(24, 52, 82) : InputBg;
                Color fg = (sel && !edit) ? AccentCyan : TextPrimary;
                using (var b = new SolidBrush(bg)) e.Graphics.FillRectangle(b, e.Bounds);
                TextRenderer.DrawText(e.Graphics, cb.Items[e.Index].ToString(), cb.Font,
                    new Rectangle(e.Bounds.X + S(8), e.Bounds.Y, e.Bounds.Width - S(12), e.Bounds.Height),
                    fg, TextFormatFlags.VerticalCenter | TextFormatFlags.Left | TextFormatFlags.EndEllipsis);
            };
            return cb;
        }

        void SetupTrayAndTimer() {
            trayIcon = new NotifyIcon {
                Icon = this.Icon,
                Text = "ForeverTicker",
                Visible = true
            };
            var menu = new ContextMenuStrip();
            menu.Items.Add("Open ForeverTicker", null, (s, e) => { Show(); WindowState = FormWindowState.Normal; Activate(); });
            menu.Items.Add("Sync Now", null, (s, e) => TriggerSync());
            menu.Items.Add("-");
            menu.Items.Add("Exit", null, (s, e) => { forceExit = true; trayIcon.Visible = false; Application.Exit(); });
            trayIcon.ContextMenuStrip = menu;
            trayIcon.DoubleClick += (s, e) => { Show(); WindowState = FormWindowState.Normal; Activate(); };

            Resize += (s, e) => { if (WindowState == FormWindowState.Minimized) Hide(); };
            FormClosing += (s, e) => {
                if (!forceExit && e.CloseReason == CloseReason.UserClosing && chkCloseToTray.Checked) {
                    e.Cancel = true;
                    Hide();
                }
            };

            syncTimer = new System.Windows.Forms.Timer();
            syncTimer.Tick += (s, e) => TriggerSync();
            UpdateTimerInterval();

            watcherDebounce = new System.Windows.Forms.Timer { Interval = 3500 };
            watcherDebounce.Tick += (s, e) => {
                watcherDebounce.Stop();
                if (chkShareCrowd.Checked && !isSyncing) TriggerSync();
            };
        }

        void UpdateTimerInterval() {
            if (syncTimer == null) return;
            syncTimer.Stop();
            if (cmbInterval.SelectedIndex == 0) { syncTimer.Interval = 15 * 60 * 1000; syncTimer.Start(); }
            else if (cmbInterval.SelectedIndex == 1) { syncTimer.Interval = 30 * 60 * 1000; syncTimer.Start(); }
            else if (cmbInterval.SelectedIndex == 2) { syncTimer.Interval = 60 * 60 * 1000; syncTimer.Start(); }
        }

        string GetWtfAccountRoot() {
            try {
                string addonsRoot = txtPath.Text.Trim().TrimEnd(new char[] { '\\', '/' });
                if (string.IsNullOrEmpty(addonsRoot) || !Directory.Exists(addonsRoot)) return null;
                var ifaceDir = Directory.GetParent(addonsRoot);
                if (ifaceDir == null) return null;
                var flavorDir = Directory.GetParent(ifaceDir.FullName);
                if (flavorDir == null) return null;
                // Crowd data must come from the WoW Forever client only (never _classic_era_, _anniversary_, ...)
                if (!string.Equals(flavorDir.Name, "_forever_", StringComparison.OrdinalIgnoreCase)) return null;
                string acct = Path.Combine(flavorDir.FullName, "WTF", "Account");
                return Directory.Exists(acct) ? acct : null;
            } catch {
                return null;
            }
        }

        string FindLatestSavedVarsFile() {
            string acctRoot = GetWtfAccountRoot();
            if (string.IsNullOrEmpty(acctRoot)) return null;
            string best = null;
            DateTime bestTime = DateTime.MinValue;
            try {
                foreach (var dir in Directory.GetDirectories(acctRoot)) {
                    string sv = Path.Combine(dir, "SavedVariables", "ForeverTicker.lua");
                    if (File.Exists(sv)) {
                        DateTime wt = File.GetLastWriteTimeUtc(sv);
                        if (wt > bestTime) { bestTime = wt; best = sv; }
                    }
                }
            } catch { }
            return best;
        }

        void SetupSavedVarsWatcher() {
            try {
                if (svWatcher != null) { svWatcher.EnableRaisingEvents = false; svWatcher.Dispose(); svWatcher = null; }
                string acctRoot = GetWtfAccountRoot();
                if (string.IsNullOrEmpty(acctRoot)) return;
                svWatcher = new FileSystemWatcher(acctRoot, "ForeverTicker.lua") {
                    IncludeSubdirectories = true,
                    NotifyFilter = NotifyFilters.LastWrite | NotifyFilters.Size | NotifyFilters.CreationTime
                };
                FileSystemEventHandler onChange = (s, e) => {
                    if (!chkShareCrowd.Checked) return;
                    try {
                        BeginInvoke(new Action(() => {
                            watcherDebounce.Stop();
                            watcherDebounce.Start();
                        }));
                    } catch { }
                };
                svWatcher.Changed += onChange;
                svWatcher.Created += onChange;
                svWatcher.EnableRaisingEvents = true;
            } catch { }
        }

        string DetectWowAddonsPath() {
            string[] roots = {
                @"C:\Program Files (x86)\World of Warcraft",
                @"C:\Program Files\World of Warcraft",
                @"D:\World of Warcraft",
                @"D:\Games\World of Warcraft"
            };
            // WoW Forever only: never auto-pick a Classic Era / Anniversary / Classic install, or their
            // SavedVariables would be uploaded as Forever crowd data and Data.lua written into the wrong client.
            foreach (var r in roots) {
                string p = Path.Combine(r, "_forever_", "Interface", "AddOns");
                if (Directory.Exists(p)) return p;
            }
            return @"C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns";
        }

        void LoadConfig() {
            txtPath.Text = DetectWowAddonsPath();
            if (!File.Exists(ConfigPath)) return;
            foreach (var line in File.ReadAllLines(ConfigPath)) {
                int idx = line.IndexOf('=');
                if (idx <= 0) continue;
                string k = line.Substring(0, idx).Trim();
                string v = line.Substring(idx + 1).Trim();
                if (k == "house_id") {
                    for (int i = 0; i < Houses.Length; i++)
                        if (Houses[i].Id.ToString() == v) { cmbHouse.SelectedIndex = i; break; }
                } else if (k == "addons_path" && v.Length > 0) {
                    txtPath.Text = v;
                } else if (k == "interval_idx") {
                    int ii; if (int.TryParse(v, out ii) && ii >= 0 && ii < cmbInterval.Items.Count) cmbInterval.SelectedIndex = ii;
                } else if (k == "auto_addon") {
                    chkAutoAddon.Checked = (v != "0");
                } else if (k == "share_crowd") {
                    chkShareCrowd.Checked = (v == "1");
                } else if (k == "close_to_tray") {
                    chkCloseToTray.Checked = (v != "0");
                } else if (k == "last_scan_ts") {
                    long.TryParse(v, out lastUploadedScanTs);
                } else if (k == "last_trade_ts") {
                    long.TryParse(v, out lastUploadedTradeTs);
                } else if (k == "last_de_ts") {
                    long.TryParse(v, out lastUploadedDeTs);
                } else if (k == "last_gd_ts") {
                    long.TryParse(v, out lastUploadedGdTs);
                }
            }
        }

        void SaveConfig() {
            try {
                var h = cmbHouse.SelectedItem as HouseItem;
                File.WriteAllLines(ConfigPath, new[] {
                    "house_id=" + (h != null ? h.Id : 110),
                    "addons_path=" + txtPath.Text.Trim(),
                    "interval_idx=" + cmbInterval.SelectedIndex,
                    "auto_addon=" + (chkAutoAddon.Checked ? "1" : "0"),
                    "share_crowd=" + (chkShareCrowd.Checked ? "1" : "0"),
                    "close_to_tray=" + (chkCloseToTray.Checked ? "1" : "0"),
                    "last_scan_ts=" + lastUploadedScanTs,
                    "last_trade_ts=" + lastUploadedTradeTs,
                    "last_de_ts=" + lastUploadedDeTs,
                    "last_gd_ts=" + lastUploadedGdTs
                });
            } catch { }
        }

        void SetStatus(string msg, Color col, string sub = null) {
            if (InvokeRequired) { Invoke(new Action(() => SetStatus(msg, col, sub))); return; }
            lblStatus.Text = msg;
            lblStatus.ForeColor = col;
            if (sub != null) lblLastSync.Text = sub;
        }

        void TriggerSync() {
            if (isSyncing) return;
            var h = cmbHouse.SelectedItem as HouseItem;
            if (h == null) return;
            string addonsRoot = txtPath.Text.Trim();
            if (string.IsNullOrEmpty(addonsRoot) || !Directory.Exists(addonsRoot)) {
                SetStatus("AddOns folder not found. Click Browse to select it.", AccentRed);
                return;
            }

            isSyncing = true;
            btnSync.Enabled = false;
            btnSync.Text = "Syncing...";
            btnSync.Invalidate();
            SetStatus("Syncing live prices for " + h.Name + "...", AccentCyan);
            SaveConfig();

            int houseId = h.Id;
            string houseName = h.Name;
            bool manageAddon = chkAutoAddon.Checked;
            bool allowCrowdShare = chkShareCrowd.Checked;
            string svPath = allowCrowdShare ? FindLatestSavedVarsFile() : null;
            long prevScanTs = lastUploadedScanTs;
            long prevTradeTs = lastUploadedTradeTs;
            long prevDeTs = lastUploadedDeTs;
            long prevGdTs = lastUploadedGdTs;

            ThreadPool.QueueUserWorkItem(_ => {
                string tmpFile = null;
                try {
                    string addonDir = Path.Combine(addonsRoot, "ForeverTicker");
                    Directory.CreateDirectory(addonDir);
                    string dataFile = Path.Combine(addonDir, "Data.lua");
                    string url = string.Format("https://foreverticker.com/api/addon/{0}.lua", houseId);

                    bool addonChanged = false;
                    bool wasMissing = false;
                    string addonVer = "";
                    string crowdSummary = "";

                    using (var wc = new WebClient()) {
                        wc.Encoding = Encoding.UTF8;
                        wc.Headers.Add("User-Agent", "ForeverTicker/" + CompanionVersion);

                        if (allowCrowdShare) {
                            if (string.IsNullOrEmpty(svPath)) {
                                crowdSummary = "  •  Crowd: ForeverTicker.lua not found in WTF";
                            } else {
                                try {
                                    var parsed = LuaSavedVarsParser.ParseFile(svPath, prevScanTs, prevTradeTs, prevDeTs, prevGdTs);
                                    if (!parsed.ShareScans && !parsed.ShareTrades && !parsed.ShareDisenchants && !parsed.ShareGameData) {
                                        crowdSummary = "  •  Sharing is OFF in WoW (/ft)";
                                    } else if (parsed.Scans.Count > 0 || parsed.Trades.Count > 0 || parsed.Disenchants.Count > 0 || parsed.GameData.Count > 0) {
                                        SetStatus("Sharing anonymous data (" + parsed.Scans.Count + " scans, " + parsed.Trades.Count + " trades, " + parsed.Disenchants.Count + " DEs, " + parsed.GameData.Count + " game facts)...", AccentCyan);
                                        string json = LuaSavedVarsParser.BuildUploadJson(houseId, parsed);
                                        byte[] bodyBytes = Encoding.UTF8.GetBytes(json);
                                        var req = (HttpWebRequest)WebRequest.Create("https://foreverticker.com/api/crowd/upload");
                                        req.Method = "POST";
                                        req.UserAgent = "ForeverTicker/" + CompanionVersion;
                                        req.ContentType = "application/json; charset=utf-8";
                                        req.ContentLength = bodyBytes.Length;
                                        req.Timeout = 15000;
                                        using (var reqStream = req.GetRequestStream()) {
                                            reqStream.Write(bodyBytes, 0, bodyBytes.Length);
                                        }
                                        using (var resp = (HttpWebResponse)req.GetResponse()) {
                                            using (var reader = new StreamReader(resp.GetResponseStream(), Encoding.UTF8)) {
                                                reader.ReadToEnd();
                                            }
                                        }
                                        if (parsed.ScanTs > lastUploadedScanTs) lastUploadedScanTs = parsed.ScanTs;
                                        foreach (var tr in parsed.Trades) {
                                            if (tr.Ts > lastUploadedTradeTs) lastUploadedTradeTs = tr.Ts;
                                        }
                                        foreach (var dr in parsed.Disenchants) {
                                            if (dr.Ts > lastUploadedDeTs) lastUploadedDeTs = dr.Ts;
                                        }
                                        foreach (var gr in parsed.GameData) {
                                            if (gr.Ts > lastUploadedGdTs) lastUploadedGdTs = gr.Ts;
                                        }
                                        SaveConfig();
                                        crowdSummary = "  •  Shared " + parsed.Scans.Count + " scans / " + parsed.Trades.Count + " trades / " + parsed.Disenchants.Count + " DEs" + (parsed.GameData.Count > 0 ? " / " + parsed.GameData.Count + " game facts" : "");
                                    } else {
                                        crowdSummary = "  •  Crowd: 0 parsed (lastScanTs=" + prevScanTs + ", fileTs=" + parsed.ScanTs + ")";
                                    }
                                } catch (Exception cex) {
                                    try {
                                        string logPath = Path.Combine(Path.GetTempPath(), "ForeverTicker-update.log");
                                        File.AppendAllText(logPath, DateTime.Now.ToString("s") + " CROWD ERROR:\n" + cex.ToString() + "\n---\n");
                                    } catch { }
                                    string shortErr = cex.GetType().Name + ": " + (cex.Message ?? "").Replace("\r", " ").Replace("\n", " ");
                                    if (shortErr.Length > 55) shortErr = shortErr.Substring(0, 55) + "...";
                                    crowdSummary = "  •  Crowd err (" + shortErr + " — see log)";
                                }
                            }
                        }

                        if (manageAddon) {
                            // AddOn code comes only from the signed GitHub release, never from the data server.
                            try {
                                var files = ReleaseVerifier.GetVerifiedAddonFiles();
                                string tocFile = Path.Combine(addonDir, "ForeverTicker.toc");
                                string coreFile = Path.Combine(addonDir, "Core.lua");
                                string iconFile = Path.Combine(addonDir, "icon.tga");
                                byte[] remoteToc = files["ForeverTicker.toc"];
                                byte[] localToc = File.Exists(tocFile) ? File.ReadAllBytes(tocFile) : new byte[0];
                                wasMissing = !File.Exists(coreFile) || !File.Exists(tocFile);
                                addonChanged = wasMissing || ReleaseVerifier.Sha256Hex(localToc) != ReleaseVerifier.Sha256Hex(remoteToc);
                                foreach (var ln in Encoding.UTF8.GetString(remoteToc).Split(new[] { (char)13, (char)10 }, StringSplitOptions.RemoveEmptyEntries)) {
                                    if (ln.StartsWith("## Version:")) { addonVer = ln.Substring(11).Trim(); break; }
                                }
                                if (addonChanged) {
                                    EnsureSafeAddonFile(coreFile); File.WriteAllBytes(coreFile, files["Core.lua"]);
                                    EnsureSafeAddonFile(tocFile); File.WriteAllBytes(tocFile, remoteToc);
                                }
                                byte[] iconBytes;
                                if (!File.Exists(iconFile) && files.TryGetValue("icon.tga", out iconBytes)) {
                                    EnsureSafeAddonFile(iconFile); File.WriteAllBytes(iconFile, iconBytes);
                                }
                            } catch (Exception aex) {
                                addonChanged = false;
                                AppendUpdateLog("AddOn file update skipped: " + aex.Message);
                            }
                        }

                        tmpFile = Path.Combine(addonDir, "Data.lua.tmp");
                        EnsureAllowedHttpsUrl(url); EnsureSafeAddonFile(tmpFile); wc.DownloadFile(url, tmpFile);
                        FileInfo tmpInfo = new FileInfo(tmpFile);
                        if (!tmpInfo.Exists || tmpInfo.Length < 64) {
                            throw new InvalidDataException("Downloaded Data.lua is unexpectedly small or missing.");
                        }
                        string headSample;
                        using (var sr = new StreamReader(tmpFile, Encoding.UTF8)) {
                            char[] buf = new char[256];
                            int nRead = sr.ReadBlock(buf, 0, buf.Length);
                            headSample = new string(buf, 0, Math.Max(0, nRead));
                        }
                        if (!headSample.Contains("ForeverTickerData")) {
                            throw new InvalidDataException("Downloaded Data.lua missing ForeverTickerData table.");
                        }
                    }

                    if (File.Exists(dataFile)) File.Delete(dataFile);
                    File.Move(tmpFile, dataFile);

                    long kb = new FileInfo(dataFile).Length / 1024;
                    string verTag = string.IsNullOrEmpty(addonVer) ? "" : (" v" + addonVer);
                    string statusTop = addonChanged
                        ? ("Synced " + houseName + " (" + kb + " KB)  •  AddOn" + verTag + (wasMissing ? " installed!" : " updated!") + crowdSummary)
                        : ("Synced " + houseName + " (" + kb + " KB)" + crowdSummary);
                    SetStatus(statusTop, AccentGreen,
                        "Last sync: " + DateTime.Now.ToString("h:mm:ss tt") + "  •  Type /reload in WoW");
                } catch (Exception ex) {
                    try { if (!string.IsNullOrEmpty(tmpFile) && File.Exists(tmpFile)) File.Delete(tmpFile); } catch { }
                    SetStatus("Sync failed: " + ex.Message, AccentRed);
                } finally {
                    isSyncing = false;
                    Invoke(new Action(() => { btnSync.Enabled = true; btnSync.Text = "Sync Now"; btnSync.Invalidate(); }));
                }
            });
        }
    }

    static class Program {
        [DllImport("user32.dll")]
        private static extern bool SetProcessDpiAwarenessContext(IntPtr dpiFlag);

        [STAThread]
        static void Main() {

            try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch { }
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
        }
    }
}
