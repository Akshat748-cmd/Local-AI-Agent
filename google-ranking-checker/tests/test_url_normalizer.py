"""Deterministic unit tests for pure URL normalization and hostname matching."""

import pytest

from app.core.url_normalizer import (
    UrlNormalizationError,
    is_hostname_match,
    normalize_hostname,
    normalize_url,
)


def test_valid_http_and_https_urls_and_defaults() -> None:
    res_http = normalize_url("HTTP://Example.COM:80/Jaipur/#top")
    assert res_http.scheme == "http"
    assert res_http.hostname == "example.com"
    assert res_http.port is None
    assert res_http.canonical_url == "http://example.com/Jaipur"

    res_https = normalize_url("https://www.Example.COM:443/services/?b=2&a=1#frag")
    assert res_https.scheme == "https"
    assert res_https.hostname == "www.example.com"
    assert res_https.base_host == "example.com"
    assert res_https.port is None
    assert res_https.canonical_url == "https://www.example.com/services?b=2&a=1"

    # Non-default port preserved
    res_port = normalize_url("https://example.com:8443/docs/")
    assert res_port.port == 8443
    assert res_port.canonical_url == "https://example.com:8443/docs"


def test_idna_hostname_normalization() -> None:
    assert normalize_hostname("MÜNCHEN.example.com.") == "xn--mnchen-3ya.example.com"
    res = normalize_url("https://münchen.example.com/about")
    assert res.hostname == "xn--mnchen-3ya.example.com"
    assert is_hostname_match(normalize_hostname("MÜNCHEN.example.com"), res.hostname) is True


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "not-a-url",
        "singleword",
        "javascript:alert(1)",
        "data:text/html,<h1>x</h1>",
        "file:///C:/Windows/win.ini",
        "ftp://example.com/file",
        "https://user:pass@example.com/path",
        "https://example.com:99999/",
        "https://example.com/with space",
        "https://example.com/\nheader",
    ],
)
def test_invalid_urls_credentials_and_unsupported_schemes_rejected(bad_url: str) -> None:
    with pytest.raises(UrlNormalizationError):
        normalize_url(bad_url, allow_bare_host=True)


def test_www_alias_subdomain_matching_and_lookalike_rejection() -> None:
    # Target www.acme.in -> base_host acme.in
    assert is_hostname_match("www.acme.in", "acme.in") is True
    assert is_hostname_match("acme.in", "www.acme.in") is True
    assert is_hostname_match("acme.in", "shop.acme.in") is True
    assert is_hostname_match("acme.in", "jaipur.shop.acme.in") is True

    # Lookalike domains must be rejected strictly at DNS label boundaries
    assert is_hostname_match("acme.in", "acme.in.attacker.com") is False
    assert is_hostname_match("acme.in", "notacme.in") is False
    assert is_hostname_match("acme.in", "myacme.in") is False
    assert is_hostname_match("acme.in", "acme-in.com") is False


def test_google_copy_redirect_unwrapping() -> None:
    pasted = "https://www.google.co.in/url?sa=t&q=https://blog.acme.in/jaipur-guide&usg=AOvVaw0"
    res = normalize_url(pasted, unwrap_google_redirect=True)
    assert res.hostname == "blog.acme.in"
    assert is_hostname_match("acme.in", res.hostname) is True


def test_bare_host_with_port_and_ip_literals() -> None:
    bare_with_port = normalize_url("example.com:8080/path", allow_bare_host=True)
    assert bare_with_port.scheme == "https"
    assert bare_with_port.hostname == "example.com"
    assert bare_with_port.port == 8080
    assert bare_with_port.canonical_url == "https://example.com:8080/path"

    ipv4 = normalize_url("http://192.0.2.10/status")
    assert ipv4.hostname == "192.0.2.10"
    assert is_hostname_match("192.0.2.10", "192.0.2.10") is True
    assert is_hostname_match("192.0.2.10", "192.0.2.11") is False
    assert is_hostname_match("example.com", "192.0.2.10") is False
