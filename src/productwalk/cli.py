"""productwalk: unpack what you ship, start it, open every page, press every control, do the jobs a user comes for.

  productwalk run  dist/shop.zip --start "{python} app.py --port {port}"
  productwalk run  --url http://127.0.0.1:8000          a running product; anything that would write is refused by the walk
  productwalk drill dist/shop.zip --start "..."         plants nine faults and reports which ones the walk would miss
  productwalk watch dist/ --start "..." [--once]        walks each new archive once, by itself

Exit 0 pass, 1 the product has faults, 3 the walk itself could not be done. walk.json in the current folder can hold every option.
PRODUCTWALK_BROWSER names a Chrome or Chromium to use instead of the one Playwright installs."""
import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import signal
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .drill import drill
from .product import Broken, Infra, Product
from .report import write
from .walker import Walker

SETTINGS = {"start": None, "stop": None, "address": "port", "ready": "/", "wait": 60, "network": False, "env": {}, "pages": ["/"], "jobs": [], "skip": None, "ignore": None,
            "max_pages": 40, "max_controls": 80, "per_kind": 3, "size": [1280, 800], "patience": 10, "minutes": 5, "alike": 3}


def settings(args):
    path = Path(args.config)
    said = json.loads(path.read_text("utf-8")) if path.exists() else {}
    unknown = set(said) - set(SETTINGS)
    if unknown:
        raise Infra(f"{path}: unknown setting {', '.join(sorted(unknown))}; known: {', '.join(SETTINGS)}")
    given = {k: v for k, v in vars(args).items() if k in SETTINGS and v not in (None, False)}
    return {**SETTINGS, **said, **given}


@contextmanager
def chromium():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise Infra("Playwright is missing: pip install playwright && playwright install chromium")
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=os.environ.get("PRODUCTWALK_BROWSER") or None)
        except Exception as error:
            raise Infra("the browser does not start: " + str(error).strip().splitlines()[0])
        yield browser
        browser.close()


def product(source, s):
    if not s["start"]:
        raise Infra("say how the product starts, for example --start '{python} app.py --port {port}'")
    return Product(source, s["start"], s["ready"], s["wait"], s["network"], s["env"], s["address"] == "printed", s["stop"])


def walker(browser, url, out, s, **more):
    keep = ("max_pages", "max_controls", "per_kind", "skip", "ignore", "size", "patience", "minutes", "alike")
    return Walker(browser, url, out, **{**{k: s[k] for k in keep}, **more})


def walk_once(source, url, out, s):
    """One whole walk. Always leaves result.json and report.html, whatever happened."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    record = {"product": url or Path(source).name, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "verdict": "PASS", "why": ""}

    def go(browser, address, read_only, first=None):
        w = walker(browser, address, out, s, read_only=read_only)
        if first:  # the address it printed may carry a key that lets the browser in
            w.open(first)
            first = w.landed()
        for job in s["jobs"]:
            w.job(job["name"], job["steps"])
        w.walk([first] + s["pages"] if first else s["pages"])
        record["walk"] = w.result.as_dict()
        failed = [j["name"] for j in w.result.jobs if j["verdict"] != "PASS"]
        if failed or w.result.faults:
            record.update(verdict="FAIL", why="; ".join(filter(None, [f"jobs not done: {', '.join(failed)}" if failed else "", f"{len(w.result.faults)} faults" if w.result.faults else ""])))
    try:
        with chromium() as browser:
            if url:
                go(browser, url.rstrip("/"), True)
            else:
                with product(source, s) as p:
                    record["start_seconds"] = p.seconds
                    go(browser, p.url, False, p.page)
    except Broken as error:
        record.update(verdict="FAIL", why=str(error))
    except Infra as error:
        record.update(verdict="INFRA", why=str(error))
    except Exception as error:
        record.update(verdict="INFRA", why=f"the walk broke: {type(error).__name__}: {str(error).splitlines()[0] if str(error) else ''}")
    write(out, record)
    return record


def tell(record, out):
    walk = record.get("walk") or {}
    for job in walk.get("jobs", []):
        print(f"{job['verdict']:5} job {job['name']}" + (f": {job['why']}" if job["why"] else ""))
    for f in walk.get("faults", []):
        print(f"FAULT {f['page']} {f['check']} {f['place']}: {f['detail']}")
    print(f"{record['verdict']} {record['product']}: {len(walk.get('pages', []))} pages, {walk.get('pressed', 0)} controls pressed, {len(walk.get('faults', []))} faults"
          + (f", {walk['writes_refused']} writes refused by the walk" if walk.get("writes_refused") else "") + (f", {len(walk['not_reached'])} known pages not reached (raise minutes or max_pages)" if walk.get("not_reached") else "") + (f". {record['why']}" if record["why"] and not walk else "") + f"\n{out / 'report.html'}")
    return {"PASS": 0, "FAIL": 1}.get(record["verdict"], 3)


def watch(folder, match, once, every, out, s):
    """Each archive is known by its content, so a rebuild is walked, a copy is not, and a walk that could not be done is tried again."""
    known_file = out / "walked.json"
    out.mkdir(parents=True, exist_ok=True)
    code = 0
    while True:
        known = json.loads(known_file.read_text("utf-8")) if known_file.exists() else {}
        for path in sorted((p for p in folder.iterdir() if p.is_file() and fnmatch.fnmatch(p.name, match)), key=lambda p: p.stat().st_mtime):
            if time.time() - path.stat().st_mtime < 2:  # still being written
                if not once:
                    continue
                time.sleep(2)
            mark = hashlib.sha256(path.read_bytes()).hexdigest()
            if mark in known:
                continue
            to = out / f"{path.stem}-{mark[:8]}"
            record = walk_once(path, None, to, s)
            code = max(code, tell(record, to))
            if record["verdict"] != "INFRA":
                known[mark] = {"file": path.name, "verdict": record["verdict"], "at": record["at"], "report": str(to / "report.html")}
                known_file.write_text(json.dumps(known, indent=1), "utf-8")
        if once:
            return code
        time.sleep(every)


def main(argv=None):
    ask = argparse.ArgumentParser(prog="productwalk", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("do", choices=("run", "drill", "watch"))
    ask.add_argument("source", nargs="?", help="archive or folder; for watch, the folder new archives land in")
    ask.add_argument("--url")
    ask.add_argument("--config", default="walk.json")
    ask.add_argument("--out", type=Path, default=Path("walk-out"))
    ask.add_argument("--start", help="command that starts it; {port} and {python} are filled in")
    ask.add_argument("--ready", help="path that answers once it is up")
    ask.add_argument("--wait", type=float, help="seconds it may take to start")
    ask.add_argument("--minutes", type=float, help="time limit of the walk; what it did not reach is reported")
    ask.add_argument("--network", action="store_true", help="let the product reach the network; off by default")
    ask.add_argument("--pages", nargs="+")
    ask.add_argument("--skip", help="pattern of controls and pages to leave alone")
    ask.add_argument("--ignore", help="pattern of faults you accept")
    ask.add_argument("--match", default="*.zip")
    ask.add_argument("--once", action="store_true")
    ask.add_argument("--every", type=float, default=5)
    a = ask.parse_args(argv)
    if threading.current_thread() is threading.main_thread():  # a timer or build job that stops us must not leave the product running
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        s = settings(a)
        if a.do == "watch":
            return watch(Path(a.source or "."), a.match, a.once, a.every, a.out, s)
        if not (a.source or a.url):
            ask.error("name the archive or folder you ship, or --url")
        if a.do == "run":
            return tell(walk_once(a.source, a.url, a.out, s), a.out)
        with chromium() as browser, product(a.source, s) as p:
            a.out.mkdir(parents=True, exist_ok=True)

            def first_page(plant):
                w = walker(browser, p.url, a.out, s, max_pages=1, max_controls=3, plant=plant)
                try:
                    return w.walk([p.page] if p.page else s["pages"][:1]).faults
                finally:
                    w.context.close()
            caught = drill(first_page)
        for check, ok in caught.items():
            print(f"{'caught' if ok else 'MISSED'} {check}")
        print(f"{sum(caught.values())} of {len(caught)} planted faults caught")
        return 0 if all(caught.values()) else 1
    except Broken as error:
        print(f"FAIL {a.source}: {error}")
        return 1
    except (Infra, ValueError) as error:
        print(f"INFRA {error}", file=sys.stderr)
        return 3
