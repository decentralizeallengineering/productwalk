"""Open every page, press every control, do the named jobs. Everything found is a Fault with the page, the place and what was seen."""
import json
import re
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from urllib.parse import urldefrag, urljoin, urlsplit

from .product import Infra

CONTROLS = ('a[href], button, select, summary, [role=button], [role=tab], [role=link], [role=menuitem], [role=switch], '
            'input:not([type=hidden]):not([type=file]), textarea')

TYPED = "walk"  # what goes into fields that no job fills

# Counts every change of the document, so "nothing happened" can be told from "something happened".
WATCH = """(() => { window.__changes = 0; const o = new MutationObserver(l => { window.__changes += l.length; });
  const go = () => o.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  document.documentElement ? go() : document.addEventListener('DOMContentLoaded', go);
  for (const kind of ['scroll', 'input', 'change', 'toggle']) document.addEventListener(kind, () => { window.__changes++; }, true); })()"""

# The next control not pressed yet. Rows of a list share a kind, and three of a kind are enough.
NEXT = """([done, kinds, perKind]) => { const seen = {};
  const words = e => (e.innerText || e.getAttribute('aria-label') || e.placeholder || (['button', 'submit', 'reset'].includes(e.type) && e.value) || e.name || e.id || e.getAttribute('href') || '').trim().replace(/\\s+/g, ' ').slice(0, 40);
  const open = [...document.querySelectorAll('dialog[open], [role=dialog][aria-modal=true]')].filter(d => d.getClientRects().length).pop();  // what lies behind it cannot be pressed
  for (const e of (open || document).querySelectorAll(%s)) {
    if (e.disabled || e.getAttribute('aria-disabled') === 'true' || !e.getClientRects().length || getComputedStyle(e).visibility !== 'visible') continue;
    const tag = e.tagName.toLowerCase(), base = tag + ' ' + JSON.stringify(words(e)), n = seen[base] = (seen[base] || 0) + 1, id = n > 1 ? base + ' #' + n : base;
    const kind = tag + '|' + e.className + '|' + (e.parentElement ? e.parentElement.tagName + e.parentElement.className : '') + (e.parentElement && e.parentElement.children.length > 3 ? '' : id);
    if (done.includes(id)) continue;
    if ((kinds[kind] || 0) >= perKind) continue;
    e.setAttribute('data-walk', '1'); return {id, kind, tag, type: (e.type || '').toLowerCase(), href: tag === 'a' ? e.href : '', newTab: e.target === '_blank'};
  } return null; }""" % json.dumps(CONTROLS)

LOOK = """() => { const out = [], show = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + ' "' + (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40) + '"';
  const body = document.body, text = (body && body.innerText || '').trim();
  if (!text && !document.querySelector('img, svg, canvas, video, input')) out.push(['empty', 'page', 'nothing to see: no text, picture or field']);
  const wide = document.documentElement.scrollWidth - innerWidth; if (wide > 2) out.push(['sideways', 'page', 'page is ' + wide + ' pixels wider than the window']);
  for (const i of document.images) if (i.complete && !i.naturalWidth && i.getAttribute('src')) out.push(['picture', 'img', 'did not load: ' + i.getAttribute('src').slice(0, 80)]);
  for (const e of document.querySelectorAll('button, a, label, h1, h2, h3, h4, th, td, p, li, span, div')) {
    if (![...e.childNodes].some(n => n.nodeType === 3 && n.data.trim()) || !e.getClientRects().length) continue;
    const s = getComputedStyle(e); if (s.visibility !== 'visible' || +s.opacity === 0 || e.clientWidth < 4) continue;
    const cut = v => v === 'hidden' || v === 'clip';
    if ((cut(s.overflowX) && s.textOverflow !== 'ellipsis' && e.scrollWidth > e.clientWidth + 2) || (cut(s.overflowY) && !s.webkitLineClamp.match(/\\d/) && e.scrollHeight > e.clientHeight + 4)) out.push(['cut-off', show(e), 'text does not fit its box']);
  } return out.slice(0, 40); }"""


@dataclass(frozen=True)
class Fault:
    page: str
    check: str
    place: str
    detail: str


@dataclass
class Result:
    pages: list = field(default_factory=list)
    not_reached: list = field(default_factory=list)
    pressed: int = 0
    writes_refused: int = 0
    faults: list = field(default_factory=list)
    jobs: list = field(default_factory=list)
    shots: dict = field(default_factory=dict)

    def as_dict(self):
        return {**asdict(self), "shots": {k: str(v) for k, v in self.shots.items()}}


class Walker:
    def __init__(self, browser, url, out, max_pages=40, max_controls=80, per_kind=3, skip=None, read_only=False, ignore=None, plant=None, size=(1280, 800), patience=10, minutes=5, alike=3):
        self.url, self.out, self.max_pages, self.max_controls, self.per_kind = url.rstrip("/"), out, max_pages, max_controls, per_kind
        self.patience, self.end, self.alike, self.links_done = patience * 1000, time.monotonic() + minutes * 60, alike, []
        self.skip, self.ignore = re.compile(skip) if skip else None, re.compile(ignore) if ignore else None
        self.result, self.at, self.place, self.signs = Result(), "/", "load", 0
        self.context = browser.new_context(viewport={"width": size[0], "height": size[1]}, accept_downloads=True)
        self.context.add_init_script(WATCH)
        if read_only:
            self.context.route("**/*", self._refuse_writes)
        if plant:
            plant(self.context)
        self.page = self.context.new_page()
        self.context.on("page", self._sign)
        for event, act in (("pageerror", lambda e: self.fault("script", str(e))), ("console", self._console), ("response", self._response), ("request", self._request),
                           ("requestfailed", self._failed), ("dialog", self._dialog), ("download", self._sign)):
            self.page.on(event, act)

    # what the browser tells us
    def _refuse_writes(self, route):
        if route.request.method in ("GET", "HEAD", "OPTIONS"):
            return route.continue_()
        self.result.writes_refused += 1
        route.fulfill(status=403, body="{}", headers={"x-productwalk": "refused"})

    def _sign(self, *_):
        self.signs += 1

    def _console(self, message):
        if message.type == "error" and not message.text.startswith("Failed to load resource"):
            self.fault("console", message.text)

    def _request(self, request):
        self.signs += request.resource_type != "image"

    def _response(self, response):
        ours = response.status < 500 and TYPED in response.request.url + (response.request.post_data or "")  # it turned down the nonsense we typed: right so
        if response.status >= 400 and not ours and "x-productwalk" not in response.headers and not response.url.endswith("/favicon.ico"):
            self.fault("request", f"{response.status} {response.request.method} {self.short(response.url)}")

    def _failed(self, request):
        if request.failure != "net::ERR_ABORTED":  # aborted: the page moved on by itself
            self.fault("request", f"{request.failure} {self.short(request.url)}")

    def _dialog(self, dialog):
        self.signs += 1
        dialog.accept()

    def short(self, url):
        return url[len(self.url):] or "/" if url.startswith(self.url) else url[:120]

    def fault(self, check, detail, place=None):
        fault = Fault(self.at, check, place or self.place, re.sub(r"\s+", " ", detail).strip()[:200])
        if fault not in self.result.faults and not (self.ignore and self.ignore.search(f"{fault.page} {check} {fault.place} {fault.detail}")):
            self.result.faults.append(fault)

    # walking
    def rest(self, quiet=0.25, most=5.0):
        """Wait until the page has not changed for a moment."""
        end, last, since = time.monotonic() + most, None, time.monotonic()
        while time.monotonic() < end:
            try:
                now = (self.page.evaluate("window.__changes"), self.signs)
            except Exception:  # navigating
                now = None
            if now is None or now != last:
                last, since = now, time.monotonic()
            elif time.monotonic() - since >= quiet:
                return
            self.page.wait_for_timeout(50)

    def open(self, path):
        self.at, self.place = path, "load"
        try:
            self.page.goto(self.url + path, wait_until="load", timeout=30000)
        except Exception as error:
            if not re.search("ERR_ABORTED|Download is starting", str(error)):  # a download is not a failure
                self.fault("request", str(error).splitlines()[0])
            return False
        self.rest()
        return True

    def landed(self):
        """Where the browser is now, without the query: that may hold a key, and a report gets passed around."""
        self.at = urlsplit(self.page.url).path or "/"
        for n, fault in enumerate(self.result.faults):
            self.result.faults[n] = Fault(self.at, fault.check, fault.place, fault.detail)
        return self.at

    def look(self):
        for check, place, detail in self.page.evaluate(LOOK):
            self.fault(check, detail, place)

    def shoot(self, name):
        path = self.out / (re.sub(r"[^\w.-]+", "-", name).strip("-") + ".png" if name.strip("/") else "home.png")
        self.page.screenshot(path=str(path))
        self.result.shots[name] = path

    def links(self):
        for href in self.page.evaluate("[...document.querySelectorAll('a[href]')].filter(a => !a.hasAttribute('download')).map(a => a.href)"):
            href = urldefrag(href)[0]
            if href.startswith(self.url + "/") and not (self.skip and self.skip.search(self.short(href))):
                yield self.short(href)

    def press_all(self, path):
        done, kinds = list(self.links_done), {}  # a link that is on every page is pressed once
        for _ in range(self.max_controls):
            if time.monotonic() > self.end:
                return
            control = self.page.evaluate(NEXT, [done, kinds, self.per_kind])
            if not control:
                if not self.close_dialog():
                    return
                continue
            done.append(control["id"])
            if control["tag"] == "a":
                self.links_done.append(control["id"])
            kinds[control["kind"]] = kinds.get(control["kind"], 0) + 1
            elsewhere = control["href"] and not control["href"].startswith(self.url)
            if elsewhere or (self.skip and self.skip.search(control["id"])):
                self.page.evaluate("document.querySelector('[data-walk]')?.removeAttribute('data-walk')")
                continue
            self.place = control["id"]
            self.press(control)
            if urldefrag(self.page.url)[0] != urldefrag(self.url + path)[0] and not self.open(path):
                return

    def close_dialog(self):
        """Everything in an open dialog is pressed: leave it, so the page behind it gets its turn. False when none is open."""
        is_open = "[...document.querySelectorAll('dialog[open], [role=dialog][aria-modal=true]')].some(d => d.getClientRects().length)"
        if not self.page.evaluate(is_open):
            return False
        self.page.keyboard.press("Escape")
        self.rest(quiet=0.1, most=1.0)
        return not self.page.evaluate(is_open) or self.open(self.at)

    def press(self, control):
        target = self.page.locator("[data-walk]").first
        handle = target.element_handle()
        handle.evaluate("e => e.removeAttribute('data-walk')")
        self.page.evaluate("document.activeElement && document.activeElement.blur()")
        self.rest(quiet=0.1, most=1.0)
        try:
            if control["type"] == "submit":  # a person fills a form before pressing its button
                handle.evaluate("""(e, word) => { for (const f of (e.form ? e.form.elements : [])) if (!f.value && !f.readOnly && !f.disabled && (f.tagName === 'TEXTAREA' || ['text', 'search'].includes(f.type)))
                    { f.value = word; f.dispatchEvent(new Event('input', {bubbles: true})); f.dispatchEvent(new Event('change', {bubbles: true})); } }""", TYPED)
            before = (self.page.evaluate("window.__changes"), self.signs, self.page.url)
            if control["tag"] == "textarea" or (control["tag"] == "input" and control["type"] not in ("checkbox", "radio", "button", "submit", "reset", "range", "color", "image")):
                handle.fill({"number": "1", "date": "2026-01-02", "email": TYPED + "@example.com", "url": "https://example.com", "time": "09:30"}.get(control["type"], TYPED), timeout=3000)
            elif control["tag"] == "select":
                values = handle.evaluate("e => [...e.options].filter(o => !o.disabled && !o.selected).map(o => o.value)")
                if values:
                    handle.select_option(values[0], timeout=3000)
                else:
                    return
            else:
                already = handle.evaluate("e => (e.type === 'radio' && e.checked) || e.getAttribute('aria-selected') === 'true' || !!e.getAttribute('aria-current')")
                label = handle.evaluate_handle("e => e.type === 'radio' || e.type === 'checkbox' ? e.closest('label') || (e.labels && e.labels[0]) || e : e")
                label.as_element().click(timeout=3000)  # styled boxes hide the real one behind its label, and people press the label
                if already or control["href"].split("#")[0] == urldefrag(self.page.url)[0]:
                    self.result.pressed += 1
                    return  # it is where it leads: nothing has to happen
            self.result.pressed += 1
        except Exception as error:
            said = str(error)
            if "intercepts pointer events" in said:
                self.fault("covered", "something lies over it, so it cannot be pressed: " + (re.search(r"<[^>]{1,80}>", said) or [""])[0])
            elif "Timeout" in said:
                self.fault("covered", "could not be pressed within 3 s")
            return
        self.rest(most=3.0)
        try:
            after = (self.page.evaluate("window.__changes"), self.signs, self.page.url)
            if after == before:
                self.fault("dead", "pressed, and nothing changed, moved or was asked for")
        except Exception:
            pass  # it navigated: alive

    def walk(self, start):
        """Every page reachable from the start pages, breadth first. Of pages that differ only in numbers or in the query, a few stand for all."""
        queue, seen, families = list(dict.fromkeys(start)), set(), Counter()
        while queue:
            path = queue.pop(0)
            family = re.sub(r"\d+", "#", path.split("?")[0]) + ("?" if "?" in path else "")
            if path in seen or families[family] >= self.alike:
                continue
            seen.add(path)
            if time.monotonic() > self.end or len(self.result.pages) >= self.max_pages:
                self.result.not_reached.append(path)
                continue
            families[family] += 1
            if not self.open(path):
                continue
            self.result.pages.append(path)
            self.look()
            self.shoot(path)
            queue += [p for p in self.links() if p not in seen]
            self.press_all(path)
        return self.result

    def job(self, name, steps):
        """One thing a user comes to do. Steps: open, press, fill, see, gone. Stops at the first step that fails."""
        self.at, self.place = steps[0].get("open", "/"), name
        began, faults, verdict, why = time.monotonic(), len(self.result.faults), "PASS", ""
        for step in steps:
            (verb, value), = step.items()
            try:
                if verb == "open":
                    self.page.goto(urljoin(self.url + "/", value.lstrip("/")), wait_until="load", timeout=30000)
                elif verb == "press":
                    self.page.locator(f"{CONTROLS}, label").filter(has_text=value).or_(self.page.get_by_label(value, exact=True)).first.click(timeout=self.patience)
                elif verb == "fill":
                    for label, text in value.items():
                        self.page.get_by_label(label).or_(self.page.get_by_placeholder(label)).first.fill(text, timeout=self.patience)
                elif verb == "see":
                    self.page.get_by_text(value).first.wait_for(state="visible", timeout=self.patience)
                elif verb == "gone":
                    self.page.get_by_text(value).first.wait_for(state="hidden", timeout=self.patience)
                else:
                    raise Infra(f"job {name!r}: unknown step {verb!r}; use open, press, fill, see or gone")
            except Infra:
                raise
            except Exception:
                verdict, why = "FAIL", f"could not {verb} {json.dumps(value)}"
                break
        if verdict == "PASS" and len(self.result.faults) > faults:
            verdict, why = "FAIL", "finished, but with errors on the way"
        self.shoot("job " + name)
        self.result.jobs.append({"name": name, "verdict": verdict, "why": why, "seconds": round(time.monotonic() - began, 1)})
