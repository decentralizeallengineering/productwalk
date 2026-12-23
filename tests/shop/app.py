"""A small shop used as the product under test. SHOP_FAULT switches one real fault on."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FAULT, BASKET = os.environ.get("SHOP_FAULT", ""), []
HEAD = """<!doctype html><html lang=en><meta charset=utf-8><title>Tea shop</title><link rel=icon href=data:,><style>body{font:18px Georgia;margin:40px;color:#222}nav a{margin-right:16px}button{padding:8px 14px}</style><nav><a href=/>Shop</a><a href=/basket>Basket</a></nav>"""
SHOP = """<h1>Tea</h1><label>Name <input id=n placeholder=Name></label> <button id=add>Add to basket</button><p id=said></p>
<script>add.onclick = async () => { %s const r = await fetch('/api/add', {method: 'POST', body: JSON.stringify({name: n.value || 'Green'})}); said.textContent = (await r.json()).said; }</script>"""


class Shop(BaseHTTPRequestHandler):
    def answer(self, body, kind="text/html", code=200):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        self.path = self.path.split("?")[0]
        if self.path == "/":
            self.answer(HEAD + SHOP % ("return;" if FAULT == "dead" else ""))
        elif self.path == "/basket" and FAULT != "missing-page":
            self.answer(HEAD + "<h1>Basket</h1><p>" + (", ".join(BASKET) or "Your basket is empty") + "</p>")
        elif self.path == "/options":  # a dialog over the page, a box hidden behind its label, a button that waits for words
            self.answer(HEAD + """<button onclick=d.showModal()>Options</button><label style="position:relative">Loose leaf<input type=checkbox style="position:absolute;opacity:0;pointer-events:none"></label>
<form id=f><textarea id=t></textarea><button>Ask</button></form><p id=o></p><dialog id=d><button onclick="o.textContent += '.'">Refresh</button></dialog>
<script>f.onsubmit = e => { e.preventDefault(); if (t.value) { o.textContent += t.value; t.value = '' } }</script>""")
        elif self.path.startswith("/tea/"):
            n = int(self.path[5:])
            self.answer(HEAD + f"<h1>Tea {n}</h1><a href=/tea/{n + 1}>Next</a>")
        else:
            self.answer("not found", code=404)

    def do_POST(self):
        item = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["name"]
        if item == "walk":
            return self.answer(json.dumps({"said": "We have no such tea"}), "application/json", 422)
        if FAULT != "forgets":
            BASKET.append(item)
        self.answer(json.dumps({"said": f"Added {item}"}), "application/json")

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    if FAULT == "no-start":
        sys.exit("cannot find settings.ini")
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Shop)
    if sys.argv[1] == "0":
        print(f"open http://127.0.0.1:{server.server_port}/{'basket' if len(sys.argv) < 3 else sys.argv[2]}", flush=True)
    server.serve_forever()
