"""report.html: the pictures first, what is wrong beside them."""
import html
import json
import os

STYLE = """body{margin:0;background:#000;color:#f0dfae;font:16px/1.5 Inter,system-ui,sans-serif}main{max-width:1180px;margin:auto;padding:48px 24px}
h1{font:300 64px/1 Antonio,"Arial Narrow",sans-serif;margin:0}h2{font-weight:500;font-size:20px;margin:48px 0 12px}p,td,th{color:#f0dfaea8}b{color:#f0dfae;font-weight:500}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:8px 12px 8px 0;border-top:1px solid #f0dfae29;vertical-align:top;overflow-wrap:anywhere}th{font-weight:500}
.bad{color:#ff5a48}img{width:100%;border:1px solid #f0dfae29}section{display:grid;grid-template-columns:3fr 2fr;gap:24px;border-top:1px solid #f0dfae29;padding:24px 0}@media(max-width:800px){section{grid-template-columns:1fr}}"""


def write(out, record):
    (out / "result.json").write_text(json.dumps(record, indent=1), "utf-8")
    e = lambda s: html.escape(str(s))
    walk, rows = record.get("walk") or {}, []
    faults = walk.get("faults", [])
    jobs = "".join(f"<tr><td class='{'' if j['verdict'] == 'PASS' else 'bad'}'>{j['verdict']}</td><td><b>{e(j['name'])}</b></td><td>{e(j['why'])}</td><td>{j['seconds']} s</td></tr>" for j in walk.get("jobs", []))
    for name, shot in walk.get("shots", {}).items():
        mine = [f for f in faults if f["page"] == name or "job " + f["place"] == name]
        found = "".join(f"<tr><td class=bad>{e(f['check'])}</td><td><b>{e(f['place'])}</b><br>{e(f['detail'])}</td></tr>" for f in mine) or "<tr><td>nothing wrong found</td></tr>"
        rows.append(f"<section><a href='{e(os.path.basename(shot))}'><img src='{e(os.path.basename(shot))}' alt='{e(name)}'></a><div><b>{e(name)}</b><table>{found}</table></div></section>")
    facts = f"{len(walk.get('pages', []))} pages, {walk.get('pressed', 0)} controls pressed, {len(faults)} faults" if walk else ""
    started = f", answered after {record['start_seconds']} s" if record.get("start_seconds") is not None else ""
    (out / "report.html").write_text(
        f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>{record['verdict']}: {e(record['product'])}</title><style>{STYLE}</style><main>"
        f"<h1 class='{'' if record['verdict'] == 'PASS' else 'bad'}'>{record['verdict']}</h1><p><b>{e(record['product'])}</b>{started}. {facts}</p><p>{e(record.get('why', ''))}</p>"
        + (f"<h2>Jobs</h2><table>{jobs}</table>" if jobs else "") + (f"<h2>Pages</h2>{''.join(rows)}" if rows else "") + "</main></html>", "utf-8")
