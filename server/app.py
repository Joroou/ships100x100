"""FastAPI-приложение: WebSocket /ws, мини-API и раздача статики фронта (папка web/)."""
import logging
import mimetypes
import os
import socket
import sys
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from game.constants import PORT
from server.manager import LobbyManager, Session

log = logging.getLogger("seabattle.app")

# На Windows реестр иногда отдаёт .js как text/plain — браузер тогда отказывается грузить ES-модули
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")


def web_dir() -> Path:
    """Папка web/: внутри exe (PyInstaller распаковывает в sys._MEIPASS) или рядом с проектом."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "web"


def get_lan_ips() -> list[str]:
    """IP-адреса компьютера в локальной сети. Адреса Wi-Fi/Ethernet (частные) идут первыми,
    VPN-адреса (Radmin, Hamachi и т.п.) — в конце."""
    import ipaddress
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))     # реальный пакет не отправляется
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass

    def rank(ip: str) -> int:
        return 0 if ipaddress.ip_address(ip).is_private else 1

    ips = [ip for ip in dict.fromkeys(found)
           if not ip.startswith("127.") and not ipaddress.ip_address(ip).is_link_local]
    return sorted(ips, key=rank)      # sorted стабильна: порядок внутри групп сохраняется


app = FastAPI(title="Морской бой 100×100")
manager = LobbyManager()

METRICS = {
    "started_at": time.time(),
    "http_requests_total": 0,
    "http_errors_total": 0,
    "total_response_time_ms": 0.0,
    "ws_connections_total": 0,
    "ws_errors_total": 0,
}


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    METRICS["http_requests_total"] += 1
    METRICS["total_response_time_ms"] += elapsed_ms
    if response.status_code >= 400:
        METRICS["http_errors_total"] += 1
    return response


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "version": os.getenv("APP_VERSION", "dev"),
        "env": os.getenv("APP_ENV", "local"),
    }


@app.get("/metrics")
async def metrics() -> dict:
    total = METRICS["http_requests_total"]
    errors = METRICS["http_errors_total"]
    return {
        "env": os.getenv("APP_ENV", "local"),
        "version": os.getenv("APP_VERSION", "dev"),
        "uptime_seconds": round(time.time() - METRICS["started_at"], 1),
        "http_requests_total": total,
        "http_errors_total": errors,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "avg_response_time_ms": round(METRICS["total_response_time_ms"] / total, 2) if total else 0.0,
        "active_lobbies": len(manager.lobbies),
        "ws_connections_total": METRICS["ws_connections_total"],
        "ws_errors_total": METRICS["ws_errors_total"],
    }


@app.get("/api/info")
async def info() -> dict:
    return {"port": PORT, "ips": get_lan_ips()}


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "version": os.getenv("APP_VERSION", "dev"),
        "env": os.getenv("APP_ENV", "local"),
    }

@app.post("/api/shutdown")
async def shutdown(request: Request) -> dict:
    """Остановить сервер. Разрешено только с самого компьютера."""
    if not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(status_code=403, detail="Только с локального компьютера")
    callback = getattr(app.state, "shutdown_callback", None)
    if callback:
        callback()
    return {"ok": True}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    METRICS["ws_connections_total"] += 1
    session = Session(ws)
    try:
        while True:
            raw = await ws.receive_text()
            await manager.handle_raw(session, raw)
    except WebSocketDisconnect:
        pass
    except Exception:
        METRICS["ws_errors_total"] += 1
        log.exception("Ошибка WebSocket")
    finally:
        await manager.disconnect(session)


# Статика монтируется ПОСЛЕДНЕЙ, иначе "/" перехватит остальные маршруты
app.mount("/", StaticFiles(directory=str(web_dir()), html=True), name="web")
