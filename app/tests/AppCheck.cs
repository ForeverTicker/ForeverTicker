// Test harness for the app's SavedVariables parser and upload builder (run by
// tests/test_app.py under mono). Usage: AppCheck.exe <SavedVariables file> <out dir>
// Writes first.json (the upload) and reports whether a second build sends nothing new.
using System;
using System.IO;
using ForeverTickerFloor;

static class AppCheck {
    static int Main(string[] args) {
        var db = SavedVars.ReadFile(args[0], "ForeverTickerDB");
        if (db == null) { Console.Error.WriteLine("no ForeverTickerDB"); return 2; }
        var first = FloorUpload.Build(db, 110, "8d1f5a2e-4c3b-4f8a-9e2d-1b7c6a5f4e3d", "2.0.0-test", new Watermarks());
        if (first.Json == null) { Console.Error.WriteLine("nothing built: " + first.Note); return 3; }
        File.WriteAllText(Path.Combine(args[1], "first.json"), first.Json);
        var second = FloorUpload.Build(db, 110, "8d1f5a2e-4c3b-4f8a-9e2d-1b7c6a5f4e3d", "2.0.0-test", first.After);
        Console.WriteLine("second=" + (second.Json == null ? "none" : "sent") + " note=" + second.Note);
        File.WriteAllText(Path.Combine(args[1], "Sent.lua"), FloorUpload.SentLua(first.After, 1800000000));
        // parser edge cases
        var t = SavedVars.Parse("-- c\nX = { 1, \"a\\\"b\\n\", -2.5, 1e3, 0x10, true, nil, { [\"k\"] = false }, n = 7, [5.5] = 1 }", "X");
        var arr = t.Array();
        bool ok = arr.Count == 8 && arr[6] == null && arr[7] is LuaTable && (double)arr[0] == 1 && (string)arr[1] == "a\"b\n" && (double)arr[2] == -2.5
                  && (double)arr[3] == 1000 && (double)arr[4] == 16 && (bool)arr[5] && t.Num("n") == 7;
        Console.WriteLine("edges=" + (ok ? "ok" : "bad"));
        var off = SavedVars.Parse("ForeverTickerDB = { shareData = false, floor = { trades = { { 1, \"sell\", 2, 3, 4 } } } }", "ForeverTickerDB");
        Console.WriteLine("off=" + (FloorUpload.Build(off, 110, "x", "y", new Watermarks()).Json == null ? "none" : "sent"));
        bool vok = Versions.IsNewer("v2.3.0", "2.3.0-beta.1") && Versions.IsNewer("v2.3.0-beta.2", "2.3.0-beta.1")
                   && !Versions.IsNewer("v2.3.0-beta.1", "2.3.0-beta.1") && !Versions.IsNewer("v2.2.9", "2.3.0-beta.1")
                   && Versions.IsNewer("v2.10.0", "2.9.5") && !Versions.IsNewer("v0.1.0-alpha.65", "2.3.0-beta.1")
                   && !Versions.IsNewer("garbage", "2.3.0-beta.1");
        Console.WriteLine("versions=" + (vok ? "ok" : "bad"));
        return 0;
    }
}
