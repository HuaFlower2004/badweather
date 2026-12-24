"""python -m crashtest [client] [row]    run cells of the table, and show what happened"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from badweather.process import PATIENCE
from badweather.report import full
from badweather.verdict import Outcome
from crashtest.cells import Bench, Cell, Sink
from crashtest.clients import Client, load
from crashtest.results import Results
from crashtest.rows import ROWS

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


def main() -> None:
    clients = load()
    parser = argparse.ArgumentParser(prog="python -m crashtest", description=__doc__)
    parser.add_argument("client", nargs="?", choices=[*clients, "all"], default="all")
    parser.add_argument("row", nargs="?", choices=[row.id for row in ROWS])
    parser.add_argument("--bytes", action="store_true", help="show the bytes that were sent")
    parser.add_argument("--program", default="app", choices=["app", "fixed"])
    parser.add_argument("--calm", action="store_true", help="only see what works in good weather")
    parser.add_argument("--save", action="store_true", help="write the cells to results.json")
    parser.add_argument("--missing", action="store_true", help="skip cells that are in there")
    parser.add_argument("--judge", action="store_true", help="apply the rules to the saved cells")
    parser.add_argument("--newest", action="store_true", help="install the newest versions first")
    parser.add_argument("--jobs", type=int, default=1, help="clients to run at the same time")
    parser.add_argument("--patience", type=float, default=PATIENCE, metavar="SECONDS")
    options = parser.parse_args()

    if options.judge:
        results = Results()
        print("\n".join(results.judge_again()) or "Every verdict stays as it is.")
        results.save()
        return
    chosen = list(clients.values()) if options.client == "all" else [clients[options.client]]
    for client in chosen:
        if options.newest or not client.installed:
            print("installing", client.id, flush=True)
            client.install(options.newest)
    results = Results()
    with Sink() as sink:
        bench = Bench(sink, options.patience)
        if options.calm:
            for client in chosen:
                for mode in client.modes:
                    calm(bench, client, mode)
        else:
            rows = [row for row in ROWS if options.row in (None, row.id)]
            # Row by row, so that no library runs several times at once.
            todo = [(c, row) for row in rows for c in chosen if row.mode in c.modes]
            if options.missing:
                known = results.data["cells"]
                todo = [(c, row) for c, row in todo if row.id not in known.get(c.id, {})]
            cells = []
            with ThreadPoolExecutor(options.jobs) as pool:
                jobs = {
                    pool.submit(bench.cell, client, row, options.program): (client, row)
                    for client, row in todo
                }
                for job in as_completed(jobs):
                    client, row = jobs[job]
                    cells.append(job.result())
                    show(cells[-1], client.version, options.bytes, brief=options.save)
                    if options.save:
                        calm_run = bench.calm(client, row.mode)
                        results.add(client, row, cells[-1], calm_run, options.program == "fixed")
            if len(cells) > 1 and not options.save:
                table(cells)
        for knock in sorted(set(sink.knocks)):
            print("refused:", knock)


def calm(bench: Bench, client: Client, mode: str) -> None:
    run = bench.run(client, mode)
    print(f"{client.id} {client.version}  {mode}: exit code {run.exit_code}, {run.seconds:.1f} s")
    for name, text in (("stdout", run.stdout), ("stderr", run.stderr)):
        for line in text.splitlines()[-6:]:
            print(f"  {name} | {line}")
    for visit in run.visits:
        how = "stream" if (visit.request.json or {}).get("stream") else "document"
        number = visit.turn.number if visit.turn else "none"
        print(f"  {visit.at:5.2f} s  {visit.request.path}  answer {number}  {how}  {visit.end}")


def table(cells: list[Cell]) -> None:
    clients = list(dict.fromkeys(cell.client for cell in cells))
    words = {(c.row, c.client): WORDS[c.verdict.outcome] if c.verdict else "" for c in cells}
    print("\n" + " " * 20 + "".join(f"{client[:14]:15}" for client in clients))
    for row in dict.fromkeys(cell.row for cell in cells):
        print(f"{row:20}" + "".join(f"{words.get((row, c), ''):15}" for c in clients))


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


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
