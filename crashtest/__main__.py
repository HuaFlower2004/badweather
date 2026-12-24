"""python -m crashtest [client] [row]    run cells of the table, and show what happened"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed

from badweather.process import PATIENCE
from badweather.report import full
from badweather.verdict import Level, Outcome
from crashtest.cells import Bench, Cell, FailsInGoodWeather, Sink
from crashtest.clients import Client, load
from crashtest.results import Results
from crashtest.rows import ROWS, Row

WORDS = {
    Outcome.RIGHT: "ok",
    Outcome.CLEAR: "error",
    Outcome.CONFUSING: "confusing",
    Outcome.FLAGGED: "flagged",
    Outcome.NOTHING: "nothing",
    Outcome.SILENT: "SILENT",
    Outcome.WAITING: "waiting",
    Outcome.WRONG_ACTION: "WRONG ACT",
}


def main() -> int:
    clients = load()
    options = _options(clients)
    results = Results()
    if options.judge:
        print("\n".join(results.judge_again()) or "Every verdict stays as it is.")
        results.save()
        return 0
    chosen = list(clients.values()) if options.client == "all" else [clients[options.client]]
    for client in chosen:
        if options.newest or not client.installed:
            print("installing", client.id, flush=True)
            client.install(options.newest)
    with Sink() as sink:
        bench = Bench(sink, options.patience)
        if options.calm:
            for client in chosen:
                for mode in client.modes:
                    calm(bench, client, mode)
        else:
            cells = []
            for client, row, cell in run(bench, plan(chosen, options, results), options):
                cells.append(cell)
                show(cell, client.version, options.bytes, brief=options.save or options.check)
                if options.save:
                    calm_run = bench.calm(client, row.mode)
                    results.add(client, row, cell, calm_run, options.program == "fixed")
            if options.check:
                return check(cells, results)
            if len(cells) > 1 and not options.save:
                table(cells)
        for knock in sorted(set(sink.knocks)):
            print("refused:", knock)
    return 0


def _options(clients: dict[str, Client]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m crashtest", description=__doc__)
    parser.add_argument("client", nargs="?", choices=[*clients, "all"], default="all")
    parser.add_argument("row", nargs="?", choices=[row.id for row in ROWS])
    parser.add_argument("--bytes", action="store_true", help="show the bytes that were sent")
    parser.add_argument(
        "--program",
        default="app",
        choices=["app", "fixed"],
        help="`fixed` has the few more lines that help. Without a row it runs the bad cells",
    )
    parser.add_argument("--calm", action="store_true", help="only see what works in good weather")
    parser.add_argument("--save", action="store_true", help="write the cells to results.json")
    parser.add_argument("--missing", action="store_true", help="skip cells that are in there")
    parser.add_argument(
        "--check", action="store_true", help="compare the cells with the saved ones"
    )
    parser.add_argument("--judge", action="store_true", help="apply the rules to the saved cells")
    parser.add_argument("--newest", action="store_true", help="install the newest versions first")
    parser.add_argument("--jobs", type=int, default=1, help="clients to run at the same time")
    parser.add_argument("--patience", type=float, default=PATIENCE, metavar="SECONDS")
    return parser.parse_args()


def plan(
    clients: Sequence[Client], options: argparse.Namespace, results: Results
) -> list[tuple[Client, Row]]:
    """The cells to run: row by row, so that no library runs several times at once."""
    fixed = options.program == "fixed"
    todo = []
    for row in ROWS:
        for client in clients:
            if row.mode not in client.modes or options.row not in (None, row.id):
                continue
            if fixed and not options.row:
                cell = results.cell(client.id, row)
                if not cell or cell["level"] != Level.BAD.value:
                    continue
            if options.missing and results.cell(client.id, row, fixed):
                continue
            todo.append((client, row))
    return todo


def run(
    bench: Bench, todo: Sequence[tuple[Client, Row]], options: argparse.Namespace
) -> Iterator[tuple[Client, Row, Cell]]:
    with ThreadPoolExecutor(options.jobs) as pool:
        jobs = {
            pool.submit(bench.cell, client, row, options.program): (client, row)
            for client, row in todo
        }
        broken = set()
        for job in as_completed(jobs):
            problem = job.exception()
            if isinstance(problem, FailsInGoodWeather):
                broken.add(str(problem))
            else:
                yield *jobs[job], job.result()
        print(*sorted(broken), sep="\n", file=sys.stderr)


def check(cells: Sequence[Cell], results: Results) -> int:
    """Say which cells came out differently than those in the file. 1 if there are any, or none."""
    rows = {row.id: row for row in ROWS}
    different = 0
    for cell in cells:
        saved = results.cell(cell.client, rows[cell.row]) or {}
        now = cell.verdict.outcome.value if cell.verdict else None
        if now != saved.get("outcome"):
            different += 1
            print(f"{cell.client} {cell.row} is {now}, and was {saved.get('outcome')}")
    print(f"{len(cells) - different} of {len(cells)} cells came out as they are in the file")
    return int(different > 0 or not cells)


def calm(bench: Bench, client: Client, mode: str) -> None:
    run = bench.run(client, mode)
    print(f"{client.id} {client.version}  {mode}: exit code {run.exit_code}, {run.seconds:.1f} s")
    print("\n".join(full(run)))


def show(cell: Cell, version: str, with_bytes: bool, brief: bool) -> None:
    run, verdict = cell.run, cell.verdict
    what = f"{verdict.outcome.value} ({verdict.level.value})" if verdict else "cannot happen here"
    print(f"{cell.client} {version}  {cell.row}: {what}, {run.requests} requests", flush=True)
    if brief:
        return
    print(f"  {run.seconds:.1f} s, exit code {run.exit_code}")
    if verdict and (verdict.evidence or verdict.remark):
        print(f"  {verdict.remark or verdict.evidence.splitlines()[0]}")
    print("\n".join(full(run, with_bytes)))


def table(cells: list[Cell]) -> None:
    clients = list(dict.fromkeys(cell.client for cell in cells))
    words = {(c.row, c.client): WORDS[c.verdict.outcome] if c.verdict else "" for c in cells}
    print("\n" + " " * 20 + "".join(f"{client[:14]:15}" for client in clients))
    for row in dict.fromkeys(cell.row for cell in cells):
        print(f"{row:20}" + "".join(f"{words.get((row, c), ''):15}" for c in clients))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
