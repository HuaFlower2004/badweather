"""python -m crashtest [client] [row]    run cells of the table, and show what happened"""

from __future__ import annotations

import argparse
import sys

from badweather.verdict import Outcome
from badweather.wire import HangUp, Send, Wait
from crashtest.cells import Bench, Cell, Sink
from crashtest.clients import Client, load
from crashtest.rows import ROWS

SYMBOLS = {
    Outcome.RIGHT: "ok",
    Outcome.CLEAR: "error",
    Outcome.CONFUSING: "confusing",
    Outcome.FLAGGED: "flagged",
    Outcome.SILENT: "SILENT",
    Outcome.WAITING: "waiting",
    Outcome.WRONG_ACTION: "WRONG ACTION",
}


def main() -> None:
    clients = load()
    parser = argparse.ArgumentParser(prog="python -m crashtest", description=__doc__)
    parser.add_argument("client", nargs="?", choices=[*clients, "all"], default="all")
    parser.add_argument("row", nargs="?", choices=[row.id for row in ROWS])
    parser.add_argument("--bytes", action="store_true", help="show the bytes that were sent")
    parser.add_argument("--program", default="app", help="app or fixed")
    parser.add_argument("--calm", action="store_true", help="only see what works in good weather")
    options = parser.parse_args()
    chosen = clients.values() if options.client == "all" else [clients[options.client]]
    rows = [row for row in ROWS if options.row in (None, row.id)]
    cells = []
    with Sink() as sink:
        bench = Bench(sink)
        for client in chosen:
            if not client.installed:
                client.install()
            if options.calm:
                for mode in client.modes:
                    calm(bench, client, mode)
                continue
            for row in rows:
                if row.mode in client.modes:
                    cells.append(bench.cell(client, row, options.program))
                    show(cells[-1], client.version, options.bytes)
        for knock in sorted(set(sink.knocks)):
            print("refused:", knock)
    if len(cells) > 1:
        table(cells)


def calm(bench: Bench, client: Client, mode: str) -> None:
    run = bench.run(client, mode)
    print(f"{client.id} {client.version}  {mode}: exit code {run.exit_code}, {run.seconds:.1f} s")
    for name, lines in (("stdout", run.stdout), ("stderr", run.stderr)):
        for line in lines.splitlines()[-6:]:
            print(f"  {name} | {line}")
    for visit in run.visits:
        how = "stream" if visit.request.json and visit.request.json.get("stream") else "document"
        print(f"  {visit.at:5.2f} s  {visit.request.path}  answer {visit.turn}  {how}  {visit.end}")


def table(cells: list[Cell]) -> None:
    clients = list(dict.fromkeys(cell.client for cell in cells))
    words = {(cell.row, cell.client): SYMBOLS[cell.verdict.outcome] for cell in cells}
    print("\n" + " " * 18 + "".join(f"{client:16}" for client in clients))
    for row in dict.fromkeys(cell.row for cell in cells):
        print(f"{row:18}" + "".join(f"{words.get((row, c), '-'):16}" for c in clients))


def show(cell: Cell, version: str, with_bytes: bool) -> None:
    run, verdict = cell.run, cell.verdict
    print(f"{cell.client} {version}  {cell.row}: {verdict.outcome.value} ({verdict.level.value})")
    print(f"  {run.requests} requests, {run.seconds:.1f} s, exit code {run.exit_code}")
    for name, text in (("stdout", run.stdout), ("stderr", run.stderr[-600:])):
        for line in text.splitlines():
            print(f"  {name} | {line}")
    for visit in run.visits:
        print(f"  {visit.at:5.2f} s  {visit.request.path}  answer {visit.turn}  {visit.end}")
        for at, step in visit.sent if with_bytes and visit.spoiled else ():
            if isinstance(step, Send):
                print(f"    {at:5.2f} s  {step.data.decode('utf-8', 'backslashreplace')!r}")
            elif isinstance(step, Wait):
                print(f"    {at:5.2f} s  nothing for {step.seconds:g} s")
            elif isinstance(step, HangUp):
                print(f"    {at:5.2f} s  {'RST' if step.reset else 'FIN'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
