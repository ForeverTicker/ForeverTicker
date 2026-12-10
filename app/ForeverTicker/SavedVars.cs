// ForeverTicker Floor app: reads the addon's SavedVariables file
// (WTF\Account\<account>\SavedVariables\ForeverTicker.lua), which WoW writes as a
// Lua table literal on logout and /reload. A small real parser, not regexes:
// strings with escapes, numbers, true/false/nil, nested tables, [key] = value,
// name = value and positional values, and comments (WoW adds "-- [1]").
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace ForeverTickerFloor {
    // A Lua table: named keys (strings) and positional/numeric keys (doubles).
    public class LuaTable {
        public readonly Dictionary<string, object> Named = new Dictionary<string, object>();
        public readonly Dictionary<double, object> Indexed = new Dictionary<double, object>();

        public object this[string key] { get { object v; return Named.TryGetValue(key, out v) ? v : null; } }

        public LuaTable Table(string key) { return this[key] as LuaTable; }

        public bool Bool(string key) { object v = this[key]; return v is bool && (bool)v; }

        public double Num(string key) { object v = this[key]; return v is double ? (double)v : 0; }

        // Positional values 1..n in order (a Lua "array")
        public List<object> Array() {
            var list = new List<object>();
            for (int i = 1; ; i++) {
                object v;
                if (!Indexed.TryGetValue(i, out v)) break;
                list.Add(v);
            }
            return list;
        }
    }

    public class LuaParseException : Exception {
        public LuaParseException(string msg) : base(msg) { }
    }

    public static class SavedVars {
        // Reads the file without locking it (WoW may be writing it) and returns the
        // value assigned to `varName` (e.g. ForeverTickerDB), or null when it isn't there.
        public static LuaTable ReadFile(string path, string varName) {
            if (!File.Exists(path)) return null;
            string raw;
            using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var sr = new StreamReader(fs, Encoding.UTF8)) raw = sr.ReadToEnd();
            return Parse(raw, varName);
        }

        public static LuaTable Parse(string src, string varName) {
            var p = new Parser(src);
            while (true) {
                p.SkipSpace();
                if (p.AtEnd) return null;
                string name = p.ReadName();
                p.SkipSpace();
                p.Expect('=');
                object value = p.ReadValue();
                if (name == varName) return value as LuaTable;
            }
        }

        class Parser {
            readonly string s;
            int i;
            int depth;
            public Parser(string src) { s = src ?? ""; }
            public bool AtEnd { get { return i >= s.Length; } }

            public void SkipSpace() {
                while (i < s.Length) {
                    char c = s[i];
                    if (c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '﻿') { i++; continue; }
                    if (c == '-' && i + 1 < s.Length && s[i + 1] == '-') {
                        if (i + 3 < s.Length && s[i + 2] == '[' && s[i + 3] == '[') {
                            int end = s.IndexOf("]]", i + 4, StringComparison.Ordinal);
                            i = end < 0 ? s.Length : end + 2;
                        } else {
                            while (i < s.Length && s[i] != '\n') i++;
                        }
                        continue;
                    }
                    break;
                }
            }

            public void Expect(char c) {
                SkipSpace();
                if (i >= s.Length || s[i] != c) throw new LuaParseException("expected '" + c + "' at " + i);
                i++;
            }

            public string ReadName() {
                SkipSpace();
                int start = i;
                while (i < s.Length && (char.IsLetterOrDigit(s[i]) || s[i] == '_')) i++;
                if (i == start) throw new LuaParseException("expected a name at " + i);
                return s.Substring(start, i - start);
            }

            public object ReadValue() {
                SkipSpace();
                if (i >= s.Length) throw new LuaParseException("unexpected end");
                char c = s[i];
                if (c == '{') return ReadTable();
                if (c == '"' || c == '\'') return ReadString();
                if (c == '-' || c == '.' || char.IsDigit(c)) return ReadNumber();
                string word = ReadName();
                if (word == "true") return true;
                if (word == "false") return false;
                if (word == "nil") return null;
                throw new LuaParseException("unexpected '" + word + "' at " + i);
            }

            LuaTable ReadTable() {
                if (++depth > 64) throw new LuaParseException("tables nested too deep");
                Expect('{');
                var t = new LuaTable();
                double next = 1;
                while (true) {
                    SkipSpace();
                    if (i >= s.Length) throw new LuaParseException("unclosed table");
                    if (s[i] == '}') { i++; break; }
                    if (s[i] == '[') {
                        i++;
                        object key = ReadValue();
                        Expect(']');
                        Expect('=');
                        object v = ReadValue();
                        if (key is string) t.Named[(string)key] = v;
                        else if (key is double) t.Indexed[(double)key] = v;
                    } else if (char.IsLetter(s[i]) || s[i] == '_') {
                        int save = i;
                        string name = ReadName();
                        SkipSpace();
                        if (i < s.Length && s[i] == '=' && (i + 1 >= s.Length || s[i + 1] != '=')) {
                            i++;
                            t.Named[name] = ReadValue();
                        } else {
                            i = save;
                            t.Indexed[next++] = ReadValue();
                        }
                    } else {
                        t.Indexed[next++] = ReadValue();
                    }
                    SkipSpace();
                    if (i < s.Length && (s[i] == ',' || s[i] == ';')) i++;
                }
                depth--;
                return t;
            }

            string ReadString() {
                char q = s[i++];
                var sb = new StringBuilder();
                while (true) {
                    if (i >= s.Length) throw new LuaParseException("unclosed string");
                    char c = s[i++];
                    if (c == q) break;
                    if (c != '\\') { sb.Append(c); continue; }
                    if (i >= s.Length) throw new LuaParseException("bad escape");
                    char e = s[i++];
                    switch (e) {
                        case 'n': sb.Append('\n'); break;
                        case 't': sb.Append('\t'); break;
                        case 'r': sb.Append('\r'); break;
                        case '\\': sb.Append('\\'); break;
                        case '"': sb.Append('"'); break;
                        case '\'': sb.Append('\''); break;
                        case '\n': sb.Append('\n'); break;
                        default:
                            if (char.IsDigit(e)) {
                                int code = e - '0', n = 1;
                                while (n < 3 && i < s.Length && char.IsDigit(s[i])) { code = code * 10 + (s[i++] - '0'); n++; }
                                sb.Append((char)code);
                            } else sb.Append(e);
                            break;
                    }
                }
                return sb.ToString();
            }

            double ReadNumber() {
                int start = i;
                if (s[i] == '-') i++;
                if (i + 1 < s.Length && s[i] == '0' && (s[i + 1] == 'x' || s[i + 1] == 'X')) {
                    i += 2;
                    int hs = i;
                    while (i < s.Length && Uri.IsHexDigit(s[i])) i++;
                    double h = (double)long.Parse(s.Substring(hs, i - hs), NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                    return s[start] == '-' ? -h : h;
                }
                while (i < s.Length && (char.IsDigit(s[i]) || s[i] == '.' || s[i] == 'e' || s[i] == 'E'
                       || ((s[i] == '-' || s[i] == '+') && (s[i - 1] == 'e' || s[i - 1] == 'E')))) i++;
                string tok = s.Substring(start, i - start);
                if (tok == "-") throw new LuaParseException("bad number at " + start);
                return double.Parse(tok, NumberStyles.Float, CultureInfo.InvariantCulture);
            }
        }
    }
}
