import pytest

from domain.errors import InstanceUrlInvalid, InstanceUrlNotAllowed
from domain.network import OutboundPolicy


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://localhost:8069",
        "http://odoo.localhost",
        "http://10.1.2.3",
        "http://192.168.0.1",
        "http://169.254.169.254",
        "http://[::1]",
        "http://[fe80::1]",
        "http://[::ffff:10.0.0.1]",
        "http://0.0.0.0",
        "http://224.0.0.1",
        "http://[64:ff9b::a00:1]",
        "http://[64:ff9b::7f00:1]",
        "http://[64:ff9b::a9fe:a9fe]",
        "http://[::7f00:1]",
        "http://[::a00:1]",
        "http://[::ffff:0:a00:1]",
        "http://[fec0::1]",
        "http://[64:ff9b:1::1]",
        "http://[2002:a00:1::1]",
        "http://[2001::1]",
    ],
)
def test_check_url_refuses(url):
    with pytest.raises(InstanceUrlNotAllowed):
        OutboundPolicy().check_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://odoo.example.com",
        "https://",
        "https:///path",
        "https://odoo.example.com:8o69",  # urlsplit(...).port raises
        "https://odoo.example.com:99999",
        "https://odoo\x00.example.com/",  # httpx.URL refuses it
        "https://xn--a.com/",  # invalid IDNA
    ],
)
def test_check_url_invalid(url):
    with pytest.raises(InstanceUrlInvalid):
        OutboundPolicy().check_url(url)


@pytest.mark.parametrize(
    "url",
    ["https://odoo.example.com", "https://8.8.8.8", "http://odoo.example.com:8069/odoo"],
)
def test_check_url_accepts(url):
    OutboundPolicy().check_url(url)


def test_allowlist():
    policy = OutboundPolicy.parse(" localhost , 10.0.0.0/8 ,")
    policy.check_url("http://localhost:8069")
    policy.check_url("http://10.1.2.3")
    with pytest.raises(InstanceUrlNotAllowed):
        policy.check_url("http://192.168.0.1")
