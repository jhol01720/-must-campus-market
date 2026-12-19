"""Authenticated meeting reader. Hints request a fresh GET; they carry no order state."""

import asyncio
import socket


class MeetingWatch:
    def __init__(self, client, trade, host, subscription):
        self.client = client
        self.path = "/api" + trade + "/meeting"
        self.host = host
        self.port = subscription["port"]
        self.token = bytes.fromhex(subscription["token"])
        self.read_lock = asyncio.Lock()
        self.current = None
        self.challenge = None

    async def __aenter__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        loop = asyncio.get_running_loop()
        try:
            await loop.sock_connect(self.sock, (self.host, self.port))
            self.address = self.sock.getsockname()
            packet = b"M7S" + self.token
            for _ in range(6):
                await loop.sock_sendall(self.sock, packet)
                try:
                    reply = await asyncio.wait_for(loop.sock_recv(self.sock, 64), 1)
                except TimeoutError:
                    continue
                if len(reply) == 27 and reply[:3] == b"M7C":
                    self.challenge = reply[3:]
                    packet = b"M7A" + self.token + self.challenge
                elif self.challenge and reply == b"M7K" + self.challenge:
                    return self
            raise TimeoutError("定向 UDP 握手超时，仍可刷新订单")
        except BaseException:
            self.sock.close()
            raise

    async def __aexit__(self, *_):
        self.sock.close()

    async def receive(self, timeout=5):
        async with asyncio.timeout(timeout):
            while True:
                packet = await asyncio.get_running_loop().sock_recv(self.sock, 128)
                if self.valid_hint(packet):
                    return packet

    def valid_hint(self, packet):
        return len(packet) == 35 and packet[:27] == b"M7H" + self.challenge

    async def refresh(self):
        async with self.read_lock:
            response = await self.client.get(self.path)
            response.raise_for_status()
            self.current = response.json()
            return self.current

    async def handle(self, packet):
        if self.valid_hint(packet):
            return await self.refresh()
        return self.current
