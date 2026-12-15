import asyncio
import json
import os

import httpx
import websockets

BASE_URL = os.getenv("STAGING_URL", "http://localhost:8081").rstrip("/")
WS_URL = BASE_URL.replace("http://", "ws://").replace("https://", "wss://") + "/ws"


def test_health_and_frontend():
    health = httpx.get(f"{BASE_URL}/health", timeout=5)
    assert health.status_code == 200
    data = health.json()
    assert data["status"] == "broken"
    assert data["env"] == "staging"

    index = httpx.get(f"{BASE_URL}/", timeout=5)
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]


def test_websocket_create_and_join_lobby():
    async def scenario():
        async with websockets.connect(WS_URL) as ws1:
            await ws1.send(json.dumps({"type": "create_lobby", "name": "Alice"}))
            msg1 = json.loads(await ws1.recv())
            assert msg1["type"] == "lobby_created"
            code = msg1["code"]

            async with websockets.connect(WS_URL) as ws2:
                await ws2.send(json.dumps({"type": "join_lobby", "name": "Bob", "code": code}))
                msg2 = json.loads(await ws2.recv())
                assert msg2["type"] == "lobby_joined"
                assert msg2["code"] == code

    asyncio.run(scenario())

def test_metrics_endpoint():
    resp = httpx.get(f"{BASE_URL}/metrics", timeout=5)
    assert resp.status_code == 200
    data = resp.json()
    assert data["http_requests_total"] >= 1
    assert "avg_response_time_ms" in data
    assert "active_lobbies" in data

