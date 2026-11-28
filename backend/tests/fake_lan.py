"""A fake home network for testing the LAN gateway: vendor cloud, UDP discovery and a Station.

Everything listens on 127.0.0.1 and runs on its own event loop in a background thread, so both
plain async tests and the app under a TestClient can talk to it over real sockets. The Station
speaks the real wire protocol (framing, handshake, AES), built from the vendored protocol
helpers and the upstream reference vectors (``oukitel_protocol/tests/test_protocol.py``): with
the reference key and nonce, its reply to the first read is the captured Telemetry ciphertext.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import struct
import threading
import time
from collections.abc import Callable, Coroutine
from typing import Any

from aiohttp import web

from oukitel_protocol.const import (
    CMD_HELLO,
    CMD_LOGIN,
    CMD_LOGIN_RESULT,
    CMD_NONCE,
    CMD_READ,
    CMD_REPORT,
    CMD_WRITE,
    CMD_WRITE_ACK,
    DISCOVERY_CMD,
    DISCOVERY_PROBE_CMD,
    TAG_HF_REPORTING,
)
from oukitel_protocol.protocol import (
    FrameAssembler,
    aes_decrypt,
    aes_encrypt,
    auth_key_to_key,
    build_frame,
    login_token,
    ttlv_decode,
    ttlv_encode,
)

# Upstream reference vectors (synthetic, not a real device key/session).
AUTH_KEY = "MDEyMzQ1Njc4OWFiY2RlZg=="  # base64 of b"0123456789abcdef"
NONCE = "EXAMPLENONCE0001"
TELEMETRY_CT = bytes.fromhex("586e62aac1aab8c7336a1daf71c4d618")  # AES(KEY, NONCE) of {1: 97, 43: False}
TELEMETRY = {1: 97, 43: False}

MAC = "a1b2c3d4e5f6"
PRODUCT_KEY = "p11uve"
STALE_KEY = "c3RhbGUta2V5LTEyMzQ1Ng=="  # what userDeviceList still lists on a shared account
TOKEN = "fake-cloud-token"


def encode_readings(readings: dict[int, object]) -> bytes:
    """TTLV for a report: bools, whole numbers and structs ({subtag: number})."""
    out = bytearray()
    for tag, value in readings.items():
        if isinstance(value, dict):
            out += struct.pack(">HH", (tag << 3) | 4, len(value))
            out += ttlv_encode([(sub, "num", v) for sub, v in value.items()])
        else:
            out += ttlv_encode([(tag, "bool" if isinstance(value, bool) else "num", value)])
    return bytes(out)


def _ttlv_strings(*values: str) -> bytes:
    return b"".join(
        struct.pack(">HH", ((i + 1) << 3) | 3, len(v)) + v.encode() for i, v in enumerate(values)
    )


class FakeHome:
    """The vendor cloud, the LAN and one Station, scriptable from tests (any thread)."""

    host = "127.0.0.1"

    def __init__(self) -> None:
        # the Station
        self.key = AUTH_KEY
        self.applies_writes = True  # echo applied writes in a report, like a real Station
        self.telemetry: dict[int, object] = dict(TELEMETRY)
        self.writes: list[dict[int, object]] = []  # decoded cmd19 writes (except the HF subscribe)
        self.discoverable = True
        # the Cloud Account
        self.email = "owner@example.com"
        self.password = "correct horse"
        self.listed_key = STALE_KEY
        self.regenerate_works = True
        self.shadow: dict[int, tuple[str, str]] = {14: ("INT", "27"), 28: ("ENUM", "230"), 1: ("INT", "80")}
        self.cloud_logins = 0

        self._sessions: set[_Session] = set()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="fake-home", daemon=True)
        self._cleanup: list[Callable[[], Coroutine[Any, Any, None]]] = []

    # ---- lifecycle -------------------------------------------------------
    def start(self) -> FakeHome:
        self._thread.start()
        self.call(self._start)
        return self

    def stop(self) -> None:
        async def stop() -> None:
            for cleanup in reversed(self._cleanup):
                await cleanup()

        self.call(stop)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)

    def call(self, fn: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
        return asyncio.run_coroutine_threadsafe(fn(), self._loop).result(10)

    def cloud_urls(self) -> dict[str, str]:
        return {"EU": self.cloud_url}

    # ---- scripting -------------------------------------------------------
    def push(self, readings: dict[int, object]) -> None:
        """The Station reports ``readings`` now (cmd20) on every open session."""

        async def push() -> None:
            for session in list(self._sessions):
                session.report(readings)

        self.call(push)

    def drop_links(self) -> None:
        """The Station closes every TCP session (e.g. it rebooted or left the Wi-Fi)."""

        async def drop() -> None:
            for session in list(self._sessions):
                session.writer.close()

        self.call(drop)

    def wait_for_writes(self, count: int, timeout: float = 5.0) -> list[dict[int, object]]:
        deadline = time.monotonic() + timeout
        while len(self.writes) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        return list(self.writes)

    @property
    def sessions(self) -> int:
        return len(self._sessions)

    # ---- servers ---------------------------------------------------------
    async def _start(self) -> None:
        server = await asyncio.start_server(self._serve_station, self.host, 0)
        self.control_port = server.sockets[0].getsockname()[1]

        async def close_server() -> None:
            server.close()
            for session in list(self._sessions):
                session.writer.close()

        self._cleanup.append(close_server)

        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _DiscoveryResponder(self), local_addr=(self.host, 0)
        )
        self.discovery_port = transport.get_extra_info("sockname")[1]

        async def close_udp() -> None:
            transport.close()

        self._cleanup.append(close_udp)

        runner = web.AppRunner(self._cloud_app())
        await runner.setup()
        site = web.TCPSite(runner, self.host, 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        self.cloud_url = f"http://{self.host}:{port}"
        self._cleanup.append(runner.cleanup)

    async def _serve_station(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        session = _Session(self, writer)
        self._sessions.add(session)
        assembler = FrameAssembler()
        try:
            while data := await reader.read(4096):
                for _pid, cmd, payload in assembler.feed(data):
                    session.handle(cmd, payload)
        except (ConnectionError, OSError):
            pass
        finally:
            self._sessions.discard(session)
            writer.close()

    def _cloud_app(self) -> web.Application:
        def ok(data: dict[str, Any]) -> web.Response:
            return web.json_response({"code": 200, "data": data})

        def authorized(request: web.Request) -> bool:
            return request.headers.get("Authorization") == TOKEN

        unauthorized = web.json_response({"code": 4001, "msg": "token invalid"})

        async def login(request: web.Request) -> web.Response:
            form = await request.post()
            md5 = hashlib.md5(str(form["random"]).encode()).hexdigest().upper()
            key = md5[8:24]
            iv = key[8:16] + key[0:8]
            password = aes_decrypt(key.encode(), iv.encode(), base64.b64decode(str(form["pwd"]))).decode()
            if form["email"] != self.email or password != self.password:
                return web.json_response({"code": 4001, "msg": "Incorrect email or password"})
            self.cloud_logins += 1
            return ok({"accessToken": {"token": TOKEN}})

        async def devices(request: web.Request) -> web.Response:
            if not authorized(request):
                return unauthorized
            device = {"deviceKey": MAC, "productKey": PRODUCT_KEY, "authKey": self.listed_key, "deviceName": "P1000E Plus"}
            ble_only = {"deviceKey": "ffeeddccbbaa", "productKey": "xyz", "authKey": "", "deviceName": "Lamp"}
            return ok({"list": [device, ble_only]})

        async def regenerate(request: web.Request) -> web.Response:
            if not authorized(request):
                return unauthorized
            form = await request.post()
            if not self.regenerate_works or (form["pk"], form["dk"]) != (PRODUCT_KEY, MAC):
                return web.json_response({"code": 5000, "msg": "server error"})
            return ok({"authKey": self.key})

        async def attributes(request: web.Request) -> web.Response:
            if not authorized(request) or (request.query["pk"], request.query["dk"]) != (PRODUCT_KEY, MAC):
                return unauthorized
            items = [{"abId": t, "dataType": d, "resourceValce": v} for t, (d, v) in self.shadow.items()]
            items.append({"abId": 6, "dataType": "STRUCT", "resourceValce": "[]"})
            return ok({"customizeTslInfo": items})

        app = web.Application()
        app.router.add_post("/v2/enduser/enduserapi/emailPwdLogin", login)
        app.router.add_get("/v2/binding/enduserapi/userDeviceList", devices)
        app.router.add_post("/v2/binding/enduserapi/regenerateAuthKey", regenerate)
        app.router.add_get("/v2/binding/enduserapi/getDeviceBusinessAttributes", attributes)
        return app


class _Session:
    """One TCP session of the fake Station."""

    def __init__(self, home: FakeHome, writer: asyncio.StreamWriter) -> None:
        self.home = home
        self.writer = writer
        self.key = auth_key_to_key(home.key)
        self.logged_in = False
        self.answered_first_read = False
        self._pid = 1

    def send(self, cmd: int, payload: bytes = b"", *, encrypt: bool = False) -> None:
        if encrypt:
            payload = aes_encrypt(self.key, NONCE.encode(), payload)
        self._pid += 1
        self.writer.write(build_frame(self._pid, cmd, payload))

    def report(self, readings: dict[int, object]) -> None:
        if self.logged_in:
            self.send(CMD_REPORT, encode_readings(readings), encrypt=True)

    def handle(self, cmd: int, payload: bytes) -> None:
        if cmd == CMD_HELLO:
            self.send(CMD_NONCE, _ttlv_strings(NONCE))
        elif cmd == CMD_LOGIN:
            token = ttlv_decode(payload).get(2)
            self.logged_in = token == login_token(self.key, NONCE)
            self.send(CMD_LOGIN_RESULT, ttlv_encode([(1, "num", 0 if self.logged_in else -1)]))
        elif not self.logged_in:
            return
        elif cmd == CMD_READ:
            if not self.answered_first_read and self.home.key == AUTH_KEY:
                self.send(CMD_READ, TELEMETRY_CT)  # the captured reference reply
            else:
                self.send(CMD_READ, encode_readings(self.home.telemetry), encrypt=True)
            self.answered_first_read = True
        elif cmd == CMD_WRITE:
            fields = ttlv_decode(aes_decrypt(self.key, NONCE.encode(), payload))
            self.send(CMD_WRITE_ACK)
            if TAG_HF_REPORTING in fields:
                return
            self.home.writes.append(fields)
            if self.home.applies_writes:
                self.home.telemetry.update(fields)
                for session in list(self.home._sessions):
                    session.report(fields)


class _DiscoveryResponder(asyncio.DatagramProtocol):
    def __init__(self, home: FakeHome) -> None:
        self.home = home

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        for _pid, cmd, _payload in FrameAssembler().feed(data):
            if cmd == DISCOVERY_PROBE_CMD and self.home.discoverable:
                reply = build_frame(1, DISCOVERY_CMD, _ttlv_strings(self.home.host, MAC.upper()))
                self.transport.sendto(reply, addr)  # type: ignore[attr-defined]
