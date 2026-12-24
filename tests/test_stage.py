"""The programs of the crash test call the official addresses, and get no further than here."""

from __future__ import annotations

import asyncio
import json
import ssl

import pytest
from conftest import request_body

pytest.importorskip("tomllib", reason="the crash test needs Python 3.11")
pytest.importorskip("trustme")

import trustme

from badweather.failures import CATALOGUE
from crashtest.stage import NAMES, Certificate, Stage


@pytest.fixture
def certificate(tmp_path) -> Certificate:
    """Like the one that the crash test makes with the help of uv."""
    authority = trustme.CA()
    issued = authority.issue_cert(*NAMES)
    authority.cert_pem.write_to_path(tmp_path / "client.pem")
    issued.private_key_pem.write_to_path(tmp_path / "server.key")
    issued.cert_chain_pems[0].write_to_path(tmp_path / "server.pem")
    return Certificate(tmp_path)


def call(stage: Stage, target: str = "api.openai.com:443", trust: object = None) -> bytes:
    """One request through the proxy: what comes back, or the error that a client sees."""
    context = ssl.create_default_context(cafile=trust or stage.certificate.authority)
    body = json.dumps(request_body("responses", stream=True)).encode()
    head = f"POST /v1/responses HTTP/1.1\r\ncontent-length: {len(body)}\r\n\r\n".encode()

    async def talk() -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", stage.port)
        writer.write(f"CONNECT {target} HTTP/1.1\r\n\r\n".encode())
        answer = await reader.readuntil(b"\r\n\r\n")
        if b" 200 " not in answer:
            return answer
        await writer.start_tls(context, server_hostname=target.partition(":")[0])
        writer.write(head + body)
        return await reader.readuntil(b"0\r\n\r\n")

    # asyncio can tell a RST from the end of the file. The sockets of `ssl` cannot, on Windows.
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(talk())


@pytest.mark.parametrize("name", NAMES)
def test_the_official_address_leads_to_the_local_server(certificate, name):
    with Stage(certificate) as stage:
        assert b"response.completed" in call(stage, f"{name}:443")
    assert [visit.request.path for visit in stage.visits] == ["/v1/responses"]


def test_a_reset_is_a_reset_under_tls_too(certificate):
    failure = CATALOGUE["reset-stream"]
    with Stage(certificate, failure) as stage, pytest.raises(ConnectionResetError):
        call(stage)


@pytest.mark.parametrize("target", ["example.com:443", "api.openai.com:80"])
def test_there_is_no_way_to_anybody_else(certificate, target):
    with Stage(certificate) as stage:
        assert call(stage, target).startswith(b"HTTP/1.1 403")
    assert stage.refused == [f"CONNECT {target}"]
    assert stage.visits == []


def test_it_survives_a_client_that_does_not_trust_it(certificate, tmp_path):
    trustme.CA().cert_pem.write_to_path(tmp_path / "other.pem")
    with Stage(certificate) as stage:
        with pytest.raises(ssl.SSLCertVerificationError):
            call(stage, trust=tmp_path / "other.pem")
        assert b"response.completed" in call(stage)
