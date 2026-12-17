// Release version order for the app's self-update.
using System.Text.RegularExpressions;

namespace ForeverTickerFloor {
    public static class Versions {
        // "v2.3.1" vs "2.3.0-beta.1": true only when the release is newer, so a tester's
        // build is never swapped for an older one. A plain version beats its own betas.
        public static bool IsNewer(string tag, string current) {
            return CompareVersions(tag, current) > 0;
        }
        public static int CompareVersions(string a, string b) {
            var pa = ParseVersion(a); var pb = ParseVersion(b);
            if (pa == null || pb == null) return 0;
            for (int i = 0; i < 4; i++) if (pa[i] != pb[i]) return pa[i].CompareTo(pb[i]);
            return 0;
        }
        // [major, minor, patch, pre]: pre is the beta number, or int.MaxValue for a final release
        static int[] ParseVersion(string v) {
            var m = Regex.Match((v ?? "").Trim(), @"^v?(\d+)\.(\d+)\.(\d+)(?:-[A-Za-z]+\.?(\d+)?)?$");
            if (!m.Success) return null;
            int pre = int.MaxValue;
            if (m.Value.Contains("-")) pre = m.Groups[4].Success ? int.Parse(m.Groups[4].Value) : 0;
            return new[] { int.Parse(m.Groups[1].Value), int.Parse(m.Groups[2].Value), int.Parse(m.Groups[3].Value), pre };
        }
    }
}
