![productwalk](docs/banner.gif)

# productwalk

Tests passed, and the product still did not start on the user's computer. productwalk takes the file you ship, unpacks it into an empty folder, starts it, opens every page, presses every control and does the jobs a user comes for. It works on anything that serves a web page.

```
$ productwalk run dist/shop.zip --start "{python} app.py {port}"
FAIL  job buy tea: could not see "Added Oolong"
FAULT / dead button "Add to basket": pressed, and nothing changed, moved or was asked for
FAIL shop.zip: 2 pages, 4 controls pressed, 1 faults
walk-out/report.html
```

This is the small shop in `tests/shop`, with one real fault switched on. The report shows a picture of every page with its faults beside it.

## Install

```
pip install git+https://github.com/decentralizeallengineering/productwalk
playwright install chromium
```

## What counts as a stranger's computer

The product gets a new home folder, none of your environment variables or keys, and no network unless you pass `--network`. What works only on your machine fails here. Everything is removed afterwards, including processes the product left running.

## What it finds

| Check | Meaning |
|---|---|
| start | does not unpack, stops by itself, or does not answer in time; its last words are quoted |
| dead | a control was pressed and nothing happened |
| covered | something lies over a control, so it cannot be pressed |
| script, console | errors in the page |
| request | the page asked for something and got an error |
| empty, picture, cut-off, sideways | nothing to see, a picture that did not load, text that does not fit its box, a page wider than the window |

It also does named jobs, written in `walk.json`:

```json
{"start": "{python} app.py --port {port}",
 "jobs": [{"name": "buy tea", "steps": [{"open": "/"}, {"fill": {"Name": "Oolong"}}, {"press": "Add to basket"}, {"see": "Added Oolong"}]}]}
```

The steps are `open`, `press`, `fill`, `see` and `gone`.

Some products choose their own port, or keep running after the start command ends. For those, `walk.json` takes `"address": "printed"` (use the address the product prints) and `"stop": "COMMAND"`. A key in a printed address does not appear in the report.

## Automatic

```
productwalk watch dist/
```

walks every new archive in the folder once, by itself. It knows an archive by its content, so a rebuild is walked and a copy is not. Use `--once` from a timer or a build job.

## Can it fail?

A check that cannot fail is worth nothing. `drill` puts one known fault of each kind into your own product, in the browser only, and reports which ones the walk would have missed:

```
$ productwalk drill dist/shop.zip --start "..."
9 of 9 planted faults caught
```

The other direction matters as much. We walked two public products, [datasette](https://github.com/simonw/datasette) 0.65.7 and [sqlite-web](https://github.com/coleifer/sqlite-web) 0.8.2: 60 pages, 180 controls, no false alarm. The first version raised three false alarms; two rules removed them.

## Exit codes

0 pass. 1 the product has faults. 3 the walk itself could not be done, for example because the browser is missing. Do not count a 3 against the product.

## Limits

- Chromium only, one window size per run (`size` in `walk.json`).
- Of pages that differ only in numbers, such as `/tea/1` and `/tea/2`, it walks three. It stops after 5 minutes and tells you how many known pages it did not reach. Raise `alike` and `minutes` for more.
- It presses every control, including "Delete all". That is safe on the unpacked copy. With `--url` it walks a running product and refuses every request that would write, but it cannot refuse a link that deletes on GET.
- It judges whether things work, not whether they look good. Look at the pictures.

## Neighbours

[agent-evals](https://github.com/decentralizeallengineering/agent-evals) checks files an agent made, such as Word and Excel. [donegate](https://github.com/decentralizeallengineering/donegate) stops an agent from saying "done" without running a check; a walk is a good check to run.
