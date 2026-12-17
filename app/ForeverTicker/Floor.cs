// ForeverTicker Floor app: builds an upload (format 1, web/floor.py on the server)
// from the addon's saved data. Only what the player shares in game is sent, only
// rows newer than the last successful upload, and nothing that identifies them:
// the app's random install ID is the only tag. PRIVACY.md section 3 lists every field.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace ForeverTickerFloor {
    // The newest row time already uploaded, per list (kept in the app's config.ini)
    public class Watermarks {
        public static readonly string[] Lists = { "scan", "trades", "disenchants", "skills", "trainers", "vendors", "vendorSales", "recipes" };
        public readonly Dictionary<string, long> At = new Dictionary<string, long>();
        public long Get(string k) { long v; return At.TryGetValue(k, out v) ? v : 0; }
        public Watermarks Copy() { var w = new Watermarks(); foreach (var kv in At) w.At[kv.Key] = kv.Value; return w; }
    }

    public class FloorUpload {
        public string Json;              // null when there's nothing new to send
        public Watermarks After;         // the watermarks to keep once the server accepted it
        public readonly Dictionary<string, int> Counts = new Dictionary<string, int>();
        public string Note = "";         // why nothing was sent, for the status line

        public int Total { get { int n = 0; foreach (var v in Counts.Values) n += v; return n; } }

        public const int MaxScanItems = 40000;
        public const int MaxRowsPerList = 20000;

        // JSON names on the server for the addon's list names
        static readonly Dictionary<string, string> ServerName = new Dictionary<string, string> {
            { "trades", "trades" }, { "disenchants", "disenchants" }, { "skills", "skills" },
            { "trainers", "trainers" }, { "vendors", "vendors" }, { "vendorSales", "vendor_sales" },
            { "recipes", "recipes" }
        };

        public static FloorUpload Build(LuaTable db, int houseId, string installId, string appVersion, Watermarks w) {
            var up = new FloorUpload { After = w.Copy() };
            if (db == null) { up.Note = "no addon data yet (log in once with the addon on)"; return up; }
            if (!db.Bool("shareData")) { up.Note = "sharing is off in game (/ft)"; return up; }
            LuaTable floor = db.Table("floor");
            if (floor == null) { up.Note = "nothing recorded yet"; return up; }

            var sb = new StringBuilder();
            sb.Append("{\"v\":1,\"install\":").Append(Str(installId)).Append(",\"house\":").Append(houseId);
            sb.Append(",\"app\":").Append(Str(appVersion));
            string addonV = db["addonVersion"] as string;
            if (!string.IsNullOrEmpty(addonV) && addonV.Length <= 32) sb.Append(",\"addon\":").Append(Str(Safe(addonV)));

            // Your AH scan: sent once per scan, only when the addon marked it for sharing
            long scanAt = (long)floor.Num("scanAt");
            LuaTable local = db.Table("localScan");
            if (scanAt > w.Get("scan") && local != null && (long)local.Num("ts") == scanAt && local.Table("items") != null) {
                var items = new StringBuilder();
                int n = 0;
                foreach (var kv in local.Table("items").Indexed) {
                    var it = kv.Value as LuaTable;
                    if (it == null || n >= MaxScanItems) continue;
                    long mn = (long)it.Num("min"), p5 = (long)it.Num("p5"), qty = (long)it.Num("qty");
                    if (kv.Key <= 0 || mn <= 0 || p5 < mn || qty <= 0) continue;
                    if (n > 0) items.Append(',');
                    items.Append('[').Append((long)kv.Key).Append(',').Append(mn).Append(',').Append(p5).Append(',').Append(qty).Append(']');
                    n++;
                }
                if (n > 0) {
                    sb.Append(",\"scans\":[{\"at\":").Append(scanAt).Append(",\"items\":[").Append(items).Append("]}]");
                    up.Counts["scan"] = n;
                }
                up.After.At["scan"] = scanAt;
            }

            foreach (var kv in ServerName) {
                LuaTable list = floor.Table(kv.Key);
                if (list == null) continue;
                long mark = w.Get(kv.Key), newest = mark;
                var rows = new StringBuilder();
                int n = 0;
                foreach (object o in list.Array()) {
                    var row = o as LuaTable;
                    if (row == null || n >= MaxRowsPerList) continue;
                    List<object> cells = row.Array();
                    if (cells.Count == 0 || !(cells[0] is double)) continue;
                    long at = (long)(double)cells[0];
                    if (at <= mark) continue;
                    if (n > 0) rows.Append(',');
                    rows.Append(Value(cells));
                    if (at > newest) newest = at;
                    n++;
                }
                if (n > 0) {
                    sb.Append(",\"").Append(kv.Value).Append("\":[").Append(rows).Append(']');
                    up.Counts[kv.Key] = n;
                    up.After.At[kv.Key] = newest;
                }
            }
            sb.Append('}');
            if (up.Total == 0) { up.Note = "nothing new to share"; return up; }
            up.Json = sb.ToString();
            return up;
        }

        // ForeverTicker_Data\Sent.lua: the newest row time already uploaded, per list, so the
        // addon can say what's still waiting and drop what the server already has. Only
        // timestamps: nothing about the player.
        public static string SentLua(Watermarks w, long now) {
            var sb = new StringBuilder("-- Written by the ForeverTicker app: the newest entry already shared, per list.\r\n");
            sb.Append("ForeverTickerSent = { at = ").Append(now);
            foreach (string k in Watermarks.Lists) sb.Append(", ").Append(k).Append(" = ").Append(w.Get(k));
            return sb.Append(" }\r\n").ToString();
        }

        // A row (and nested lists, for disenchant materials) as JSON
        static string Value(object v) {
            if (v == null) return "null";
            if (v is bool) return (bool)v ? "true" : "false";
            if (v is double) {
                double d = (double)v;
                if (Math.Abs(d - Math.Round(d)) < 1e-9 && Math.Abs(d) < 9e15) return ((long)Math.Round(d)).ToString(CultureInfo.InvariantCulture);
                return d.ToString("R", CultureInfo.InvariantCulture);
            }
            if (v is string) return Str((string)v);
            if (v is List<object>) {
                var sb = new StringBuilder("[");
                var l = (List<object>)v;
                for (int i = 0; i < l.Count; i++) { if (i > 0) sb.Append(','); sb.Append(Value(l[i])); }
                return sb.Append(']').ToString();
            }
            var t = v as LuaTable;
            if (t != null) return Value(t.Array());
            return "null";
        }

        static string Safe(string s) {
            var sb = new StringBuilder();
            foreach (char c in s) if (char.IsLetterOrDigit(c) || c == '.' || c == '-' || c == '+' || c == '_') sb.Append(c);
            return sb.ToString();
        }

        public static string Str(string s) {
            var sb = new StringBuilder("\"");
            foreach (char c in s ?? "") {
                if (c == '"' || c == '\\') sb.Append('\\').Append(c);
                else if (c < ' ') sb.Append(' ');
                else if (c > 126) sb.Append("\\u").Append(((int)c).ToString("x4"));
                else sb.Append(c);
            }
            return sb.Append('"').ToString();
        }
    }
}
