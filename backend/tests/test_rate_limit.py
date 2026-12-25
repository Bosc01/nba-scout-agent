"""The limiter must count the real caller, not an address the caller wrote."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

import main


def request(headers: dict, peer: str = "10.0.0.1") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": (peer, 1)})


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch):
    async def no_redis(*_args):
        return None

    monkeypatch.setattr(main.redis_cache, "incr_with_window", no_redis)
    monkeypatch.setattr(main, "request_log_by_ip", {})


def test_render_uses_the_address_cloudflare_sets(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    # uvicorn has already copied the forged X-Forwarded-For into client here.
    r = request({"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "1.2.3.4"}, peer="1.2.3.4")
    assert main._client_ip(r) == "203.0.113.7"


def test_elsewhere_the_cloudflare_header_is_ignored(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    assert main._client_ip(request({"CF-Connecting-IP": "203.0.113.7"})) == "10.0.0.1"


@pytest.mark.parametrize(
    "address, bucket",
    [
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::9", "2001:db8:1:2::/64"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("not-an-address", "not-an-address"),
    ],
)
def test_address_buckets(monkeypatch, address, bucket):
    monkeypatch.setenv("RENDER", "true")
    assert main._client_ip(request({"CF-Connecting-IP": address})) == bucket


@pytest.mark.parametrize(
    "path, body",
    [
        ("/scout", {"player_name": "A Player"}),
        ("/scout/stream", {"player_name": "A Player"}),
        ("/compare", {"player_one": "A Player", "player_two": "B Player"}),
    ],
)
def test_a_forged_forwarded_address_does_not_reset_the_limit(monkeypatch, path, body):
    monkeypatch.setenv("RENDER", "true")
    main.request_log_by_ip["203.0.113.7"] = [main.time.time()] * main.RATE_LIMIT_MAX_REQUESTS
    client = TestClient(main.app)
    for forged in ("1.1.1.1", "2.2.2.2"):
        res = client.post(
            path,
            json=body,
            headers={"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": forged},
        )
        assert res.status_code == 429


def test_a_visitor_hash_cannot_be_rebuilt_from_the_public_code():
    hashes = []
    for _ in range(2):
        out = subprocess.run(
            [sys.executable, "-c", "import main; print(main._hashed_distinct_id('203.0.113.9'))"],
            capture_output=True, text=True, check=True, cwd=Path(main.__file__).parent,
            env={k: v for k, v in os.environ.items() if k != "POSTHOG_IP_SALT"},
        )
        hashes.append(out.stdout.strip().splitlines()[-1])
    assert hashes[0] != hashes[1]
