"""
SSRF guard tests for the snapshot endpoint's URL validator (_is_safe_fetch_url).

DNS resolution is monkeypatched so these run offline and deterministically.
"""

import pytest

from app.web import main as web


def _fake_getaddrinfo(ip):
    """Return a getaddrinfo-shaped result that always resolves to `ip`."""
    def _inner(host, port, *args, **kwargs):
        return [(2, 1, 6, "", (ip, port))]
    return _inner


def test_rejects_non_https(monkeypatch):
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("1.2.3.4"))
    assert web._is_safe_fetch_url("http://duunitori.fi/job/1") is False


def test_rejects_non_allowlisted_host(monkeypatch):
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("1.2.3.4"))
    assert web._is_safe_fetch_url("https://evil.example.com/x") is False


def test_rejects_internal_hostname(monkeypatch):
    # Docker-internal service name is not on the allowlist → rejected outright
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("172.18.0.5"))
    assert web._is_safe_fetch_url("https://airflow-webserver:8080/") is False


def test_rejects_allowlisted_host_resolving_to_private_ip(monkeypatch):
    # DNS-rebinding style: allowlisted host, but resolves to a private range
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("10.0.0.5"))
    assert web._is_safe_fetch_url("https://duunitori.fi/job/1") is False


def test_rejects_loopback(monkeypatch):
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("127.0.0.1"))
    assert web._is_safe_fetch_url("https://valtiolle.fi/job/1") is False


def test_rejects_link_local_metadata_ip(monkeypatch):
    # 169.254.169.254 — cloud metadata endpoint
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("169.254.169.254"))
    assert web._is_safe_fetch_url("https://op.fi/careers/1") is False


def test_allows_allowlisted_host_with_public_ip(monkeypatch):
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("93.184.216.34"))
    assert web._is_safe_fetch_url("https://duunitori.fi/job/1") is True


def test_allows_subdomain_of_allowlisted_host(monkeypatch):
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("93.184.216.34"))
    assert web._is_safe_fetch_url("https://www.s-ryhma.fi/careers/1") is True


def test_rejects_lookalike_suffix(monkeypatch):
    # "duunitori.fi.evil.com" must not match the "duunitori.fi" suffix
    monkeypatch.setattr(web.socket, "getaddrinfo", _fake_getaddrinfo("93.184.216.34"))
    assert web._is_safe_fetch_url("https://duunitori.fi.evil.com/x") is False


def test_rejects_unresolvable_host(monkeypatch):
    def _boom(*a, **k):
        raise web.socket.gaierror("nope")
    monkeypatch.setattr(web.socket, "getaddrinfo", _boom)
    assert web._is_safe_fetch_url("https://duunitori.fi/job/1") is False
