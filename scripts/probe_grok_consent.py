"""临时探测：验证 Grok consent 页面的 Next-Action ID 是否与硬编码常量一致。

用法: python scripts/probe_grok_consent.py
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys

from curl_cffi import requests as cffi_requests

from platforms.grok.protocol_mailbox import (
    GROK_OAUTH_AUTHORIZE_URL,
    GROK_OAUTH_CLIENT_ID,
    GROK_OAUTH_NEXT_ACTION,
    GROK_OAUTH_REDIRECT_URI,
    GROK_OAUTH_REFERRER,
    GROK_OAUTH_SCOPE,
    GROK_BROWSER_UA,
    _browser_headers,
    _consent_headers,
    _consent_payload,
    _new_auth_code_flow,
)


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
    print("[*] GET authorize ...")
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
    print(f"    status={resp.status_code}")
    print(f"    final url={resp.url}")

    body = resp.text or ""
    print(f"    body len={len(body)}")

    # Next.js server action ids 一般是 40 位 hex，出现在 chunk 引用或内联脚本里
    found = sorted(set(re.findall(r'[0-9a-f]{40}', body)))
    print(f"[*] hardcoded Next-Action = {GROK_OAUTH_NEXT_ACTION}")
    print(f"[*] found {len(found)} 40-hex tokens in consent HTML")
    if GROK_OAUTH_NEXT_ACTION in found:
        print("    >>> hardcoded action ID STILL PRESENT in page")
    else:
        print("    >>> hardcoded action ID NOT FOUND (likely stale) <<<")
    for tok in found[:40]:
        print("      ", tok)

    consent_url = str(resp.url or "")
    if "/oauth2/consent" not in consent_url:
        print(f"[!] not on consent page: {consent_url}")
        return

    # 真正的 server action id 藏在 JS chunk 里，HTML 里那两个 40-hex 是 build/script hash。
    # 下载引用的 chunk，扫描 40-hex，并优先记录 createServerReference("<id>" 注册点。
    chunks = sorted(set(re.findall(r'/_next/static/[^\s"\'<>]+\.js', body)))
    print(f"\n[*] scanning {len(chunks)} js chunks for server action ids ...")
    origin = "https://accounts.x.ai"
    # createServerReference("<id>", callServer, void 0, findSourceMapURL, "<actionName>")
    # id 是 40~64 位 hex（实测 consent 是 42 位），此前 40-hex 正则会截断尾部。
    csr_re = re.compile(
        r'createServerReference\)?\(\s*["\']([0-9a-f]{40,64})["\']'
        r'(?:[^)]*?["\']([A-Za-z0-9_]+)["\'])?'
    )
    by_name: dict[str, str] = {}   # actionName -> id
    all_ids: list[str] = []
    for c in chunks:
        try:
            js = session.get(origin + c, headers={"user-agent": GROK_BROWSER_UA}, timeout=20)
        except Exception as exc:  # noqa: BLE001
            print(f"    [!] fetch fail {c}: {exc}")
            continue
        jt = js.text or ""
        if int(js.status_code) != 200:
            continue
        for m in csr_re.finditer(jt):
            action_id, name = m.group(1), m.group(2) or "?"
            all_ids.append(action_id)
            if name != "?":
                by_name.setdefault(name, action_id)
            print(f"    [{c}] {name} -> {action_id}")

    print(f"\n[*] server actions discovered by name:")
    for name, action_id in sorted(by_name.items()):
        print(f"      {name} = {action_id}")

    consent_id = by_name.get("submitOAuth2Consent")
    if consent_id:
        print(f"\n[*] consent action id resolved: submitOAuth2Consent = {consent_id}")
        candidates = [consent_id]
    else:
        print("\n[!] submitOAuth2Consent not found by name; trying all discovered ids")
        candidates = list(dict.fromkeys(all_ids))
    print(f"\n[*] trying {len(candidates)} candidate action id(s) via consent POST")
    for action_id in candidates:
        headers = _consent_headers(consent_url)
        headers["Next-Action"] = action_id
        post = session.post(
            consent_url,
            data=json.dumps([_consent_payload(flow)], separators=(",", ":")),
            headers=headers,
            timeout=20,
        )
        text = post.text or ""
        code = None
        for line in text.splitlines():
            js = line.find("{")
            if js < 0:
                continue
            try:
                payload = json.loads(line[js:])
            except (TypeError, ValueError):
                continue
            if isinstance(payload, dict) and payload.get("code"):
                code = str(payload["code"])
                break
        print(f"\n  action_id={action_id}")
        print(f"    status={post.status_code}")
        print(f"    body[:300]={text[:300]!r}")
        if code:
            print(f"    >>> GOT CODE: {code[:24]}... <<<")
            break


if __name__ == "__main__":
    sys.exit(main())
