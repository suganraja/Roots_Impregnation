import asyncio
import json

from app.websocket.hub import Hub


class FakeWebSocket:
    def __init__(self):
        self.accepted = False
        self.closed = False
        self.messages = []

    async def accept(self):
        self.accepted = True

    async def close(self, code=None, reason=None):
        self.closed = True

    async def send_text(self, text):
        self.messages.append(text)


def test_session_broadcast_only_reaches_admin_roles():
    async def scenario():
        hub = Hub()
        user = FakeWebSocket()
        admin = FakeWebSocket()
        super_admin = FakeWebSocket()

        await hub.connect(user, "USER")
        await hub.connect(admin, "ADMIN")
        await hub.connect(super_admin, "SUPER_ADMIN")

        payload = {
            "type": "session",
            "session": {
                "id": "test-session",
                "detections": [{"class": "loaded_basket"}],
                "batches": [{"id": "test-batch"}],
            },
        }

        await hub._broadcast(payload)

        assert user.accepted is True
        assert user.messages == []

        assert len(admin.messages) == 1
        assert len(super_admin.messages) == 1
        assert json.loads(admin.messages[0]) == payload
        assert json.loads(super_admin.messages[0]) == payload

        assert len(hub.clients) == 3

        hub.disconnect(user)
        hub.disconnect(admin)
        hub.disconnect(super_admin)

        assert len(hub.clients) == 0
        assert len(hub.client_roles) == 0

    asyncio.run(scenario())


def test_unknown_role_is_rejected_and_not_registered():
    async def scenario():
        hub = Hub()
        client = FakeWebSocket()

        await hub.connect(client, "UNKNOWN")

        assert client.closed is True
        assert client.accepted is False
        assert client not in hub.clients
        assert client not in hub.client_roles

    asyncio.run(scenario())


def test_failed_privileged_client_is_removed_from_role_mapping():
    async def scenario():
        hub = Hub()
        client = FakeWebSocket()

        async def fail_send(text):
            raise RuntimeError("simulated disconnected client")

        client.send_text = fail_send

        await hub.connect(client, "ADMIN")
        await hub._broadcast({"type": "session", "session": {}})

        assert client not in hub.clients
        assert client not in hub.client_roles

    asyncio.run(scenario())
