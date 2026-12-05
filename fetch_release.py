#!/usr/bin/env python3
"""Mirror the latest signed GitHub release of ForeverTicker.exe onto this server.

Companions up to v0.1.0-alpha.58 self-update from /api/companion/exe, so the
server must serve the official GitHub build, not a local compile. This script
downloads SHA256SUMS.txt + its signature from the latest release, verifies the
signature with UPDATE_PUBLIC_MODULUS (from .env), checks the exe's hash, and
only then replaces addon/ForeverTicker.exe.

Run after each release, or hourly from cron:
    15 * * * * cd /path/to/foreverticker && venv/bin/python fetch_release.py
"""
from __future__ import annotations

import hashlib
import hmac
import os
import sys

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.join(BASE_DIR, "addon")
REPO = "ForeverTicker/ForeverTicker"
UA = {"User-Agent": "ForeverTicker-Server", "Accept": "application/vnd.github+json"}
SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def load_env() -> None:
    path = os.path.join(BASE_DIR, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8", errors="ignore"):
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def rsa_pkcs1_sha256_verify(modulus_hex: str, message: bytes, signature: bytes, exponent: int = 65537) -> bool:
    """RSASSA-PKCS1-v1_5 / SHA-256 verification (RFC 8017), no third-party deps."""
    n = int(modulus_hex, 16)
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    em = pow(int.from_bytes(signature, "big"), exponent, n).to_bytes(k, "big")
    t = SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def main() -> int:
    load_env()
    modulus = os.environ.get("UPDATE_PUBLIC_MODULUS", "").strip().removeprefix("Modulus=")
    verify_sig = len(modulus) >= 512

    rel = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", headers=UA, timeout=20)
    rel.raise_for_status()
    rel = rel.json()
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    needed_assets = ("ForeverTicker.exe", "SHA256SUMS.txt", "SHA256SUMS.txt.sig") if verify_sig else ("ForeverTicker.exe", "SHA256SUMS.txt")
    for needed in needed_assets:
        if needed not in assets:
            print(f"Release {rel.get('tag_name')} has no {needed}; nothing to do")
            return 1

    def get(name: str) -> bytes:
        r = requests.get(assets[name], headers={"User-Agent": UA["User-Agent"]}, timeout=60)
        r.raise_for_status()
        return r.content

    sums = get("SHA256SUMS.txt")
    if verify_sig:
        import base64
        sig = base64.b64decode(get("SHA256SUMS.txt.sig").strip())
        if not rsa_pkcs1_sha256_verify(modulus, sums, sig):
            print("SIGNATURE INVALID: refusing to install this release")
            return 3

    expected = {}
    for line in sums.decode("utf-8-sig").splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and len(parts[0]) == 64:
            expected[parts[1].lstrip("*")] = parts[0].lower()

    exe_path = os.path.join(ADDON_DIR, "ForeverTicker.exe")
    if os.path.isfile(exe_path):
        with open(exe_path, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() == expected.get("ForeverTicker.exe"):
                print(f"Already serving {rel['tag_name']}")
                return 0

    exe = get("ForeverTicker.exe")
    if hashlib.sha256(exe).hexdigest() != expected.get("ForeverTicker.exe"):
        print("ForeverTicker.exe hash does not match the signed SHA256SUMS.txt")
        return 3

    tmp = exe_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(exe)
    os.replace(tmp, exe_path)
    with open(exe_path + ".version", "w", encoding="utf-8") as f:
        f.write(str(rel["tag_name"]).lstrip("v"))
    print(f"Now serving ForeverTicker.exe {rel['tag_name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
