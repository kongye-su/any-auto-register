from __future__ import annotations

import threading
import time
from urllib.parse import unquote

from platforms.grok.protocol_signup.models import SignupMetadata
from platforms.grok.protocol_signup.signup_metadata import (
    SignupMetadataCache,
    parse_signup_metadata,
)


SIGNUP_HASH = "7f" + "a" * 40
ROUTER_TREE = '["",{"children":["(app)",{"children":["(auth)",{"children":["sign-up",{}]}]}]},"$undefined","$undefined",16]'


def test_parse_signup_metadata_uses_signup_chunk_and_live_sitekey():
    html = f'''
    <html>
      <script src="/_next/static/chunks/signup.js"></script>
      <div data-sitekey="0x4AAAAATESTKEY12345"></div>
      <script>window.__metadata={{"next-router-state-tree":"{ROUTER_TREE}"}}</script>
    </html>
    '''

    metadata = parse_signup_metadata(
        html,
        signup_url="https://accounts.x.ai/sign-up?redirect=grok-com",
        load_chunk=lambda path: (
            f'const action="{SIGNUP_HASH}";createUserAndSessionRequest;emailValidationCode;'
        ),
        fetched_at=10.0,
    )

    assert metadata.next_action == SIGNUP_HASH
    assert unquote(metadata.router_state_tree) == ROUTER_TREE
    assert metadata.turnstile_sitekey == "0x4AAAAATESTKEY12345"
    assert metadata.fetched_at == 10.0


def test_metadata_cache_refreshes_once_for_concurrent_callers():
    cache = SignupMetadataCache(ttl_sec=300, clock=lambda: 100.0)
    calls = 0
    calls_lock = threading.Lock()
    release = threading.Event()
    results = []

    def loader():
        nonlocal calls
        with calls_lock:
            calls += 1
        release.wait(timeout=2)
        return SignupMetadata(
            signup_url="https://accounts.x.ai/sign-up",
            next_action=SIGNUP_HASH,
            router_state_tree="tree",
            turnstile_sitekey="sitekey",
            fetched_at=100.0,
        )

    threads = [threading.Thread(target=lambda: results.append(cache.get(loader))) for _ in range(3)]
    for thread in threads:
        thread.start()
    time.sleep(0.05)
    release.set()
    for thread in threads:
        thread.join(timeout=2)

    assert calls == 1
    assert len(results) == 3
    assert {result.generation for result in results} == {1}


def test_invalidate_generation_does_not_discard_newer_metadata():
    cache = SignupMetadataCache(ttl_sec=300, clock=lambda: 100.0)
    first = cache.get(
        lambda: SignupMetadata("url", "action-1", "tree", "key", fetched_at=100.0)
    )
    assert cache.invalidate(first.generation) is True
    second = cache.get(
        lambda: SignupMetadata("url", "action-2", "tree", "key", fetched_at=100.0)
    )

    assert second.generation == 2
    assert cache.invalidate(first.generation) is False
    assert cache.get(lambda: (_ for _ in ()).throw(AssertionError("must use cache"))) is second
