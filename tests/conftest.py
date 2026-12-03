import sqlite3

import httpx
import pytest


@pytest.fixture(autouse=True)
def close_connections(monkeypatch):
    """Close every SQLite connection a test opened, so none is left to the garbage collector."""
    opened = []
    real_connect = sqlite3.connect

    def tracking(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", tracking)
    yield
    for conn in opened:
        conn.close()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test reaches the network: a real request fails loudly instead of fetching."""

    def refuse(self, request, **kwargs):
        if isinstance(getattr(self, "_transport", None), httpx.MockTransport):
            return real_send(self, request, **kwargs)
        raise RuntimeError(f"test tried to reach the network: {request.url}")

    real_send = httpx.Client.send
    monkeypatch.setattr(httpx.Client, "send", refuse)
