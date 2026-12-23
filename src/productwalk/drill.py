"""Prove the walk can fail: put one known fault of each kind in front of your own product and see whether the walk names it."""
import json

BUTTON = "const b = document.createElement('button'); b.textContent = 'planted'; b.style.cssText = 'display:block;position:relative;z-index:9'; document.body.prepend(b);"
FAULTS = {
    "script": "setTimeout(() => { throw new Error('planted'); }, 0);",
    "console": "console.error('planted');",
    "request": "fetch('/__planted__');",
    "picture": "const i = new Image(); i.src = 'data:image/png;base64,planted'; document.body.prepend(i);",
    "sideways": "const w = document.createElement('div'); w.style.cssText = 'width:4000px;height:1px'; document.documentElement.style.overflowX = 'auto'; document.body.style.overflow = 'visible'; document.body.prepend(w);",
    "cut-off": "const c = document.createElement('p'); c.textContent = 'planted planted planted'; c.style.cssText = 'width:40px;overflow:hidden;white-space:nowrap'; document.body.prepend(c);",
    "dead": BUTTON,
    "covered": BUTTON + "b.onclick = () => b.remove(); const o = document.createElement('div'); o.style.cssText = 'position:fixed;inset:0;z-index:99'; document.body.append(o);",
    "empty": None,
}


def plant(check):
    def into(context):
        if check == "empty":
            context.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<!doctype html><title>planted</title>")
                          if route.request.resource_type == "document" else route.continue_())
            return
        context.route("**/__planted__", lambda route: route.fulfill(status=500, body="planted"))
        context.add_init_script("document.addEventListener('DOMContentLoaded', () => { %s });" % FAULTS[check])
    return into


def drill(walk_first_page):
    """walk_first_page(plant) returns the faults of one page. Returns {check: caught}."""
    clean = {json.dumps(vars(f), sort_keys=True) for f in walk_first_page(None)}
    return {check: any(f.check == check and json.dumps(vars(f), sort_keys=True) not in clean for f in walk_first_page(plant(check))) for check in FAULTS}
