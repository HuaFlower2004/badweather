"""The libraries under test. Each one is a folder in `clients/` with its own environment."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENVIRONMENTS = HERE / ".envs"
PYTHON = "3.12"


@dataclass(frozen=True)
class Client:
    id: str
    title: str
    language: str
    package: str
    docs: str
    modes: tuple[str, ...]
    note: str = ""
    prepare: str = ""  # code to run once after the installation, while there is a network

    @property
    def folder(self) -> Path:
        return HERE / "clients" / self.id

    @property
    def _environment(self) -> Path:
        return ENVIRONMENTS / self.id

    @property
    def _python(self) -> Path:
        windows = sys.platform == "win32"
        return self._environment / ("Scripts/python.exe" if windows else "bin/python")

    @property
    def interpreter(self) -> Path | None:
        """The Python that the environment was made from, whose files appear in tracebacks."""
        if self.language != "Python":
            return None
        lines = (self._environment / "pyvenv.cfg").read_text("utf-8").splitlines()
        home = Path(next(line.partition("=")[2].strip() for line in lines if "home" in line))
        return home if sys.platform == "win32" else home.parent

    def command(self, mode: str, program: str = "app") -> list[str]:
        if self.language == "Python":
            return [str(self._python), f"{program}.py", mode]
        return [_which("node"), f"{program}.ts", mode]

    @cached_property
    def version(self) -> str:
        """The version that is installed, which is what the cells are about."""
        if self.language != "Python":
            manifest = self.folder / "node_modules" / self.package / "package.json"
            return str(json.loads(manifest.read_text("utf-8"))["version"])
        code = f"import importlib.metadata as m; print(m.version({self.package!r}))"
        command = [str(self._python), "-c", code]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()

    @property
    def installed(self) -> bool:
        if self.language == "Python":
            return self._python.exists()
        return (self.folder / "node_modules" / self.package).exists()

    def install(self, newest: bool = False) -> None:
        """Install the pinned versions, or the newest ones, which then become the pinned ones."""
        if self.language != "Python":
            action = ["ci"]
            if newest:
                manifest = json.loads((self.folder / "package.json").read_text("utf-8"))
                packages = [f"{name}@latest" for name in manifest["dependencies"]]
                action = ["install", "--save-exact", *packages]
            quiet = ["--no-audit", "--no-fund", "--ignore-scripts"]
            _call(_which("npm"), *action, *quiet, cwd=self.folder)
            return
        uv = _which("uv")
        if newest:
            options = ["--universal", "--python-version", PYTHON, "--no-header", "--no-annotate"]
            files = ["requirements.in", "-o", "requirements.txt"]
            _call(uv, "pip", "compile", "--quiet", "--upgrade", *options, *files, cwd=self.folder)
        _call(uv, "venv", "--quiet", "--clear", "--python", PYTHON, str(self._environment))
        target = ["--python", str(self._python), "-r", "requirements.txt"]
        _call(uv, "pip", "install", "--quiet", "--compile-bytecode", *target, cwd=self.folder)
        if self.prepare:
            _call(str(self._python), "-c", self.prepare)


def _which(program: str) -> str:
    path = shutil.which(program)
    if path is None:
        raise SystemExit(f"The crash test needs {program} on the PATH.")
    return path


def _call(*command: str, cwd: Path | None = None) -> None:
    subprocess.run(command, cwd=cwd, check=True, env=os.environ)


def load() -> dict[str, Client]:
    clients = {}
    for file in sorted((HERE / "clients").glob("*/client.toml")):
        fields = tomllib.loads(file.read_text("utf-8"))
        fields["modes"] = tuple(fields["modes"])
        clients[file.parent.name] = Client(id=file.parent.name, **fields)
    return clients
