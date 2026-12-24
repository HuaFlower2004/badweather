"""The local server behind the official addresses of the APIs.

Some libraries look at the address: LangChain asks for a finish reason at the end of a stream from
api.openai.com, but not from other servers, because one that imitates the API may not send any. So
the programs of the crash test have no address set, and call https://api.openai.com. They only have
a proxy, as programs in a company network do. This proxy is the server itself, with a certificate
that nobody but these programs trusts. It refuses all other addresses, so that a library can
neither phone home nor reach a real API by accident.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import ssl
from pathlib import Path

from badweather.failures import Failure
from badweather.server import Server
from badweather.wire import read_request
from crashtest.clients import call, which

NAMES = ("api.openai.com", "api.anthropic.com")


class Certificate:
    """A certificate for the names of the APIs, and the authority that vouches for it."""

    def __init__(self, folder: Path) -> None:
        self.authority = folder / "client.pem"
        if not self.authority.exists():
            self._make(folder)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(folder / "server.pem", folder / "server.key")

    @staticmethod
    def _make(folder: Path) -> None:
        # In a folder of its own first: a second crash test may be doing the same at this moment.
        draft = folder.with_name(f"{folder.name}-{os.getpid()}")
        draft.mkdir(parents=True)
        tool = ["run", "--no-project", "--with", "trustme", "python", "-m", "trustme"]
        call(which("uv"), *tool, "--quiet", "--dir", str(draft), "--identities", *NAMES)
        try:
            draft.rename(folder)
        except OSError:  # the other one was faster
            shutil.rmtree(draft)


class Stage(Server):
    """A server that is reached through itself, as a proxy, under the names of the real APIs."""

    def __init__(
        self, certificate: Certificate, failure: Failure | None = None, at: int | None = None
    ) -> None:
        super().__init__(failure, at=at)
        self.certificate = certificate
        self.refused: list[str] = []

    @property
    def way(self) -> dict[str, str]:
        """The variables that lead a program here."""
        authority = str(self.certificate.authority)
        return {
            **dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"), self.anthropic_url),
            "NODE_USE_ENV_PROXY": "1",  # or Node would not care about the proxy
            **dict.fromkeys(("SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS"), authority),
        }

    async def welcome(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bool:
        request = await read_request(reader)
        if request is None:
            return False
        if request.method != "CONNECT" or request.path not in [f"{name}:443" for name in NAMES]:
            self.refused.append(f"{request.method} {request.path}")
            writer.write(b"HTTP/1.1 403 Forbidden\r\ncontent-length: 0\r\n\r\n")
            return False
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        try:
            await writer.start_tls(self.certificate.tls)
        except OSError:  # the client does not trust the certificate, or is gone
            return False
        return True
