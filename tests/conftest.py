"""Offline acceptance must not call providers or spawn processes."""

import socket
import subprocess

import pytest


@pytest.fixture(autouse=True)
def no_external_execution(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("Network/process call in an offline test")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(subprocess, "Popen", deny)
