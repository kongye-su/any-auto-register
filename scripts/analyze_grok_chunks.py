"""分析 Grok consent 页面的 chunk 引用方式，验证如何缩小 action-id 搜索范围。

用法: PYTHONPATH=. python scripts/analyze_grok_chunks.py
"""
from __future__ import annotations

import re
import sqlite3
import sys

from curl_cffi import requests as cffi_requests

from platforms.grok.protocol_mailbox import (
    GROK_OAUTH_AUTHORIZE_URL,
    GROK_OAUTH_CLIENT_ID,
    GROK_OAUTH_REDIRECT_URI,
    GROK_OAUTH_REFERRER,
    GROK_OAUTH_SCOPE,
    GROK_BROWSER_UA,
    _browser_headers,
    _new_auth_code_flow,
)

ORIGIN = "https://accounts.x.ai"
TARGET_NAME = "submitOAuth2Consent"


def load_cookies(db="account_manager.db"):
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    cur.execute(
        "SELECT account_id, key, value FROM account_credentials "
        "WHERE provider_name='grok' AND credential_type='cookie' AND key IN ('sso','sso_rw') "
        "ORDER BY account_id"
    )
    by_acc: dict[str, dict[str, str]] = {}
    for row in cur.fetchall():
        by_acc.setdefault(row["account_id"], {})[row["key"]] = row["value"]
    con.close()
    for acc, kv in by_acc.items():
        if kv.get("sso") and kv.get("sso_rw"):
            return acc, kv["sso"], kv["sso_rw"]
    raise SystemExit("no grok account with both sso/sso_rw cookies")


def main():
    acc, sso, sso_rw = load_cookies()
    print(f"[*] using grok account_id={acc}")

    session = cffi_requests.Session(impersonate="chrome131")
    session.headers.update({"user-agent": GROK_BROWSER_UA})
    session.cookies.set("sso", sso, domain=".x.ai", path="/")
    session.cookies.set("sso-rw", sso_rw, domain=".x.ai", path="/")

    flow = _new_auth_code_flow()
    resp = session.get(
        GROK_OAUTH_AUTHORIZE_URL,
        params={
            "response_type": "code",
            "client_id": GROK_OAUTH_CLIENT_ID,
            "redirect_uri": GROK_OAUTH_REDIRECT_URI,
            "scope": GROK_OAUTH_SCOPE,
            "code_challenge": flow["code_challenge"],
            "code_challenge_method": "S256",
            "state": flow["state"],
            "nonce": flow["nonce"],
            "referrer": GROK_OAUTH_REFERRER,
        },
        headers=_browser_headers(),
        allow_redirects=True,
        timeout=20,
    )
    body = resp.text or ""
    print(f"[*] consent html len={len(body)}\n")

    all_chunks = set(re.findall(r'/_next/static/[^\s"\'<>]+\.js', body))

    # 1) 真正被执行的 <script src="...">
    script_src = set(re.findall(r'<script[^>]+src="(/_next/static/[^"]+\.js)"', body))
    # 2) 投机性的 preload / prefetch / modulepreload <link href="...">
    link_pre = set()
    for m in re.finditer(r'<link\b[^>]*>', body):
        tag = m.group(0)
        if re.search(r'rel="?(?:preload|prefetch|modulepreload)"?', tag):
            href = re.search(r'href="(/_next/static/[^"]+\.js)"', tag)
            if href:
                link_pre.add(href.group(1))
    # 3) 只在 flight 数据 / 其它字符串里出现的
    only_flight = all_chunks - script_src - link_pre

    print(f"[*] total chunks referenced in html : {len(all_chunks)}")
    print(f"    - <script src>       (executed) : {len(script_src)}")
    print(f"    - <link preload/prefetch>       : {len(link_pre)}")
    print(f"    - only in flight/other strings  : {len(only_flight)}")

    # 找出真正含 TARGET_NAME 的 chunk（下载全部，仅为验证；后面比对各筛选集合能否覆盖它）
    print(f"\n[*] locating chunk that actually contains {TARGET_NAME!r} ...")
    winner = None
    sizes: dict[str, int] = {}
    for c in sorted(all_chunks):
        try:
            r = session.get(ORIGIN + c, headers={"user-agent": GROK_BROWSER_UA}, timeout=20)
        except Exception as exc:  # noqa: BLE001
            print(f"    [!] fetch fail {c}: {exc}")
            continue
        t = r.text or ""
        sizes[c] = len(t)
        if TARGET_NAME in t:
            winner = c
            print(f"    >>> {c} contains {TARGET_NAME} (size={len(t)})")

    if not winner:
        print("    [!] target name not found in any chunk")
        return

    print(f"\n[*] winner chunk = {winner} (size={sizes.get(winner)})")
    print("[*] which filter sets would have KEPT the winner?")
    print(f"    in <script src>            : {winner in script_src}")
    print(f"    in <link preload/prefetch> : {winner in link_pre}")
    print(f"    in only-flight             : {winner in only_flight}")

    # size 分布，判断"按大小筛"是否可行
    ordered = sorted(sizes.items(), key=lambda kv: kv[1])
    print("\n[*] chunk size distribution (smallest -> largest):")
    for c, s in ordered:
        mark = "  <== WINNER" if c == winner else ""
        print(f"    {s:>8}  {c}{mark}")


if __name__ == "__main__":
    sys.exit(main())
