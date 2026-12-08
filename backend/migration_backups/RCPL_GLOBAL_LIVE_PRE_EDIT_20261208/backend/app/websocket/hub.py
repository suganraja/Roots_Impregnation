"""WebSocket broadcast hub. Analysis threads call `publish()`; messages are fanned out on the event loop."""
from __future__ import annotations

import asyncio
import json

from fastapi import WebSocket


PRIVILEGED_ROLES = {"ADMIN", "SUPER_ADMIN"}
ALLOWED_ROLES = {"USER", "ADMIN", "SUPER_ADMIN"}


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.client_roles: dict[WebSocket, str] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, ws: WebSocket, role: str):
        if role not in ALLOWED_ROLES:
            await ws.close(code=1008, reason="WebSocket role not permitted")
            return

        await ws.accept()
        self.loop = asyncio.get_running_loop()
        self.clients.add(ws)
        self.client_roles[ws] = role

    def disconnect(self, ws: WebSocket):
        self.clients.discard(ws)
        self.client_roles.pop(ws, None)

    async def _broadcast(self, msg: dict):
        # Session payloads contain analysis, detection and basket information.
        # USER connections remain open for connection status, but receive no
        # broadcast payloads. Unknown/unmapped roles are denied by default.
        text = json.dumps(msg, default=str)
        dead = []

        for client in list(self.clients):
            role = self.client_roles.get(client)

            if role not in PRIVILEGED_ROLES:
                continue

            try:
                await client.send_text(text)
            except Exception:
                dead.append(client)

        for client in dead:
            self.disconnect(client)

    def publish(self, msg: dict):
        """Thread-safe publication; only privileged roles receive broadcasts."""
        if not self.clients or self.loop is None:
            return

        try:
            asyncio.run_coroutine_threadsafe(self._broadcast(msg), self.loop)
        except Exception:
            pass


hub = Hub()
