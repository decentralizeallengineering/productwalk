"""The walk passes a good product, and names each real fault of a bad one."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from productwalk.cli import main

SHOP = Path(__file__).parent / "shop"
JOB = {"name": "buy tea", "steps": [{"open": "/"}, {"fill": {"Name": "Oolong"}}, {"press": "Add to basket"}, {"see": "Added Oolong"}, {"open": "/basket"}, {"see": "Oolong"}]}


@pytest.fixture
def walk(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    shutil.make_archive("dist/shop", "zip", SHOP)

    def run(do="run", source="dist/shop.zip", fault="", **more):
        Path("walk.json").write_text(json.dumps({"start": "{python} app.py {port}", "wait": 20, "patience": 1.5, "jobs": [JOB], "env": {"SHOP_FAULT": fault}, **more}))
        code = main([do, source] + (["--once"] if do == "watch" else []))
        return code, capsys.readouterr().out
    return run


def test_good_product_passes_and_leaves_pictures(walk):
    code, said = walk()
    assert code == 0, said
    assert "PASS  job buy tea" in said and "2 pages" in said
    assert Path("walk-out/report.html").exists() and Path("walk-out/home.png").stat().st_size > 1000


@pytest.mark.parametrize("fault, words", [
    ("dead", 'FAULT / dead button "Add to basket"'),
    ("missing-page", "404 GET /basket"),
    ("forgets", 'FAIL  job buy tea: could not see "Oolong"'),
    ("no-start", "exit code 1 before it answered. Last words: cannot find settings.ini"),
])
def test_each_real_fault_is_named(walk, fault, words):
    code, said = walk(fault=fault)
    assert code == 1 and words in said


def test_endless_pages_are_sampled_and_the_limit_is_told(walk):
    code, said = walk(jobs=[], pages=["/tea/1"])
    assert code == 0 and "5 pages" in said and "not reached" not in said  # three teas, the shop and the basket
    assert "4 known pages not reached" in walk(jobs=[], pages=["/tea/1", "/tea/2", "/", "/basket"], minutes=0)[1]


def test_drill_catches_every_planted_fault(walk):
    code, said = walk("drill")
    assert code == 0 and "9 of 9 planted faults caught" in said, said


def test_a_walk_that_cannot_be_done_is_not_blamed_on_the_product(walk):
    assert walk(source="dist/nothing-here.zip")[0] == 3


def test_watch_walks_each_build_once(walk):
    assert "PASS shop.zip" in walk("watch", "dist")[1]
    assert walk("watch", "dist") == (0, "")
    os.makedirs("copy", exist_ok=True)
    shutil.copytree(SHOP, "copy/shop"), Path("copy/shop/new.txt").write_text("a change")
    shutil.make_archive("dist/shop-2", "zip", "copy")
    assert "PASS shop-2.zip" in walk("watch", "dist")[1]


def test_a_running_product_is_never_written_to(walk, capsys):
    from productwalk.product import Product
    with Product(SHOP, "{python} app.py {port}", wait=20) as p:
        main(["run", "--url", p.url, "--config", "none.json"])
        assert "0 faults, 1 writes refused by the walk" in capsys.readouterr().out
        import urllib.request
        assert b"Your basket is empty" in urllib.request.urlopen(p.url + "/basket").read()


def test_nothing_is_left_running_or_on_disk(walk):
    from productwalk.product import Product
    with Product(SHOP, "{python} app.py {port}", wait=20) as p:
        room, process = p.room, p.process
    assert process.poll() is not None and not room.exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows has no SIGTERM to catch")
def test_stopped_from_outside_it_still_cleans_up(walk, tmp_path):
    walk()  # writes walk.json
    env = {**os.environ, "TMPDIR": str(tmp_path / "rooms"), "PYTHONPATH": str(Path(__file__).parents[1] / "src")}
    (tmp_path / "rooms").mkdir()
    rooms = lambda: list((tmp_path / "rooms").glob("productwalk-*/product.log"))
    run = subprocess.Popen([sys.executable, "-m", "productwalk", "run", "dist/shop.zip"], env=env)
    while not rooms() and run.poll() is None:
        time.sleep(0.05)
    time.sleep(0.5)
    run.send_signal(signal.SIGTERM)
    assert run.wait(20) == 143 and not rooms()
    left = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    assert str(tmp_path / "rooms") not in left
