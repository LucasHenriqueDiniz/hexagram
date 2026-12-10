#!/usr/bin/env python3
"""Audits a screen in headless Chrome, in light and dark, and fails on what a user would hit.

    gate.py docs/ui/slice-03-onboarding/round-1.html       # a mockup page: every option
    gate.py http://localhost:8081/quiz --profile app       # the built screen

Exit 0 clean, 1 findings, 2 the gate could not run. Exit 2 is never a pass: no
Chrome, a page that did not load or an audit that threw is reported as what it
is, because a gate that passes when it did not run is worse than no gate.

Fails on: axe's WCAG 2.2 AA rules (contrast 4.5:1, names, labels, alt text...),
a target under the profile's minimum, content wider than the viewport, and on a
mockup also: a control with no data-testid, a control in the safe-area bands,
tokens that did not load, and a var() the tokens do not define.

Chrome is driven over --remote-debugging-pipe (file descriptors 3 and 4), so
there is no port to collide with and nothing to install beyond Chrome itself.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import pathlib
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
AXE = HERE / "vendor" / "axe.min.js"
AUDIT = HERE / "audit.js"

PROFILES = {
    # WCAG 2.5.8: 24x24 CSS px, with its spacing exception, as axe's target-size rule implements it.
    "web": {"width": 1280, "height": 800, "scale": 1, "mobile": False, "min_target": 24},
    # Android recommends 48dp; Apple's default control is 44pt. 48 meets both.
    "app": {"width": 390, "height": 844, "scale": 3, "mobile": True, "min_target": 48},
}
MOCKUP_VIEWPORT = {"width": 1440, "height": 1000, "scale": 1, "mobile": False}
VIEWPORTS = {
    "desktop": {"width": 1280, "height": 800, "scale": 1, "mobile": False},
    "phone": {"width": 390, "height": 844, "scale": 3, "mobile": True},
}


def parse_viewport(value: str) -> dict:
    """desktop, phone, or WxH (a phone when narrower than 600)."""
    if value in VIEWPORTS:
        return VIEWPORTS[value]
    try:
        width, height = (int(n) for n in value.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value}: use desktop, phone or WxH") from None
    return {"width": width, "height": height, "scale": 3 if width < 600 else 1, "mobile": width < 600}
CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
)


class GateError(Exception):
    """The gate could not run. Never a pass."""


def find_chrome(explicit: str | None) -> str:
    named = explicit or os.environ.get("CHROME_BIN")
    if named:
        if os.access(named, os.X_OK):
            return named
        raise GateError(f"CHROME_BIN={named} is not an executable; the gate cannot run")
    for candidate in CHROME_PATHS:
        path = candidate if os.path.isabs(candidate) else shutil.which(candidate)
        if path and os.access(path, os.X_OK):
            return path
    raise GateError("no Chrome or Chromium found (set CHROME_BIN); the gate cannot run")


class Chrome:
    """One headless Chrome, spoken to in CDP over a pipe: JSON messages ended by NUL."""

    def __init__(self, binary: str, timeout: float):
        self.timeout = timeout
        self.profile_dir = tempfile.mkdtemp(prefix="hexagram-ui-gate-")
        to_chrome_r, self._out = os.pipe()
        self._in, from_chrome_w = os.pipe()
        # Above 10 so dup2 onto 3 and 4 in the child cannot clobber its own source.
        child_r = fcntl.fcntl(to_chrome_r, fcntl.F_DUPFD_CLOEXEC, 10)
        child_w = fcntl.fcntl(from_chrome_w, fcntl.F_DUPFD_CLOEXEC, 10)

        def wire():
            os.dup2(child_r, 3)
            os.dup2(child_w, 4)

        args = [binary, "--headless", "--remote-debugging-pipe", f"--user-data-dir={self.profile_dir}",
                "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--hide-scrollbars",
                "--mute-audio", "--disable-extensions", "--disable-background-networking", "--disable-sync",
                "about:blank"]
        if os.geteuid() == 0:
            args.insert(1, "--no-sandbox")
        self.log = open(os.path.join(self.profile_dir, "chrome.log"), "wb")
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log,
                                     preexec_fn=wire, close_fds=False)
        for fd in (to_chrome_r, from_chrome_w, child_r, child_w):
            os.close(fd)
        self._buffer = b""
        self._queue: list[dict] = []
        self._id = 0

    def call(self, method: str, params: dict | None = None, session: str | None = None,
             timeout: float | None = None) -> dict:
        self._id += 1
        message = {"id": self._id, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        data = json.dumps(message).encode() + b"\0"
        while data:
            data = data[os.write(self._out, data):]
        reply = self._wait(lambda m, wanted=self._id: m.get("id") == wanted, timeout or self.timeout, method)
        if "error" in reply:
            raise GateError(f"{method}: {reply['error'].get('message')}")
        return reply.get("result", {})

    def event(self, method: str, session: str, timeout: float | None = None) -> dict:
        return self._wait(lambda m: m.get("method") == method and m.get("sessionId") == session,
                          timeout or self.timeout, method)

    def _wait(self, wanted, timeout: float, what: str) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            for index, message in enumerate(self._queue):
                if wanted(message):
                    return self._queue.pop(index)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise GateError(f"timed out after {timeout:g}s waiting for {what}")
            ready, _, _ = select.select([self._in], [], [], remaining)
            if not ready:
                continue
            chunk = os.read(self._in, 1 << 20)
            if not chunk:
                raise GateError(f"Chrome exited while waiting for {what}; its log is {self.log.name}")
            self._buffer += chunk
            *messages, self._buffer = self._buffer.split(b"\0")
            self._queue.extend(json.loads(m) for m in messages if m)

    def close(self):
        try:
            self.call("Browser.close", timeout=5)
        except (GateError, OSError):
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        for fd in (self._in, self._out):
            try:
                os.close(fd)
            except OSError:
                pass
        self.log.close()
        shutil.rmtree(self.profile_dir, ignore_errors=True)


def evaluate(chrome: Chrome, session: str, expression: str, timeout: float | None = None):
    result = chrome.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True,
                                              "returnByValue": True}, session, timeout)
    if "exceptionDetails" in result:
        details = result["exceptionDetails"]
        text = details.get("exception", {}).get("description") or details.get("text")
        raise GateError(f"the page threw while being audited: {text}")
    return result.get("result", {}).get("value")


def audit(chrome: Chrome, url: str, theme: str, viewport: dict, profile: str, min_target: int,
          wait_for: str | None, settle: float) -> dict:
    target = chrome.call("Target.createTarget", {"url": "about:blank"})["targetId"]
    session = chrome.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
    try:
        chrome.call("Page.enable", session=session)
        chrome.call("Emulation.setDeviceMetricsOverride", {
            "width": viewport["width"], "height": viewport["height"],
            "deviceScaleFactor": viewport["scale"], "mobile": viewport["mobile"]}, session)
        if viewport["mobile"]:
            chrome.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}, session)
        chrome.call("Emulation.setEmulatedMedia",
                    {"features": [{"name": "prefers-color-scheme", "value": theme}]}, session)
        navigation = chrome.call("Page.navigate", {"url": url}, session)
        if navigation.get("errorText"):
            raise GateError(f"{url} did not load: {navigation['errorText']}")
        chrome.event("Page.loadEventFired", session)
        evaluate(chrome, session, "document.fonts.ready.then(() => true)")
        if wait_for:
            deadline = time.monotonic() + chrome.timeout
            while not evaluate(chrome, session, f"!!document.querySelector({json.dumps(wait_for)})"):
                if time.monotonic() > deadline:
                    raise GateError(f"{wait_for} never appeared on {url}")
                time.sleep(0.2)
        time.sleep(settle)
        evaluate(chrome, session, AXE.read_text(encoding="utf-8") + "\n;typeof axe")
        evaluate(chrome, session, AUDIT.read_text(encoding="utf-8") + "\n;true")
        options = {"profile": profile, "minTarget": min_target, "viewportWidth": viewport["width"]}
        result = evaluate(chrome, session, f"hexagramAudit({json.dumps(options)})", timeout=120)
        if not isinstance(result, dict) or "findings" not in result:
            raise GateError("the audit returned nothing, so there is nothing to vouch for")
        for seen in result["seen"]:
            if not seen["text"] and not seen["controls"]:
                raise GateError(f"{seen['scope']} rendered no text and no controls on {url}, "
                                "so there is nothing to vouch for")
        return result
    finally:
        try:
            chrome.call("Target.closeTarget", {"targetId": target}, timeout=5)
        except GateError:
            pass  # the error that brought us here is the one worth reporting


def page_profile(path: pathlib.Path) -> str | None:
    """The profile a mockup declares on its <html> tag; its CSS names both, so only the tag counts."""
    match = re.search(r"<html\b[^>]*\bdata-profile=[\"']?(\w+)", path.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match and match.group(1) in PROFILES else None


def repo_profile(start: pathlib.Path) -> str:
    """app when the nearest package.json depends on react-native or expo, else web."""
    for directory in [start, *start.parents]:
        manifest = directory / "package.json"
        if manifest.is_file():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except ValueError:
                return "web"
            deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
            return "app" if "react-native" in deps or "expo" in deps else "web"
    return "web"


def group(results: dict) -> list[tuple[str, dict]]:
    """One line per finding, with the themes it showed up in."""
    merged: dict = {}
    for theme, result in results.items():
        for finding in result["findings"]:
            key = (finding["scope"], finding["rule"], finding["where"], finding["detail"])
            merged.setdefault(key, []).append(theme)
    return [("+".join(themes), dict(zip(("scope", "rule", "where", "detail"), key)))
            for key, themes in merged.items()]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("target", help="a mockup .html file, or the URL of a built screen")
    parser.add_argument("--profile", choices=sorted(PROFILES), help="web or app; read from the page "
                        "(data-profile) or from package.json when omitted")
    parser.add_argument("--theme", default="light,dark", help="themes to audit (default light,dark)")
    parser.add_argument("--viewport", type=parse_viewport, help="a built screen's viewport: desktop, phone "
                        "or WxH. Default: phone for app, desktop for web. A site on a phone is "
                        "--profile web --viewport phone: phone width, web target rules")
    parser.add_argument("--min-target", type=int, help="override the profile's minimum target, in px/dp/pt")
    parser.add_argument("--wait-for", help="CSS selector that means the screen has rendered")
    parser.add_argument("--settle", type=float, default=1.0, help="seconds to wait after load (default 1)")
    parser.add_argument("--timeout", type=float, default=30, help="seconds for the page to load (default 30)")
    parser.add_argument("--chrome", help="Chrome binary; else CHROME_BIN, else the usual places")
    parser.add_argument("--json", action="store_true", help="print the findings as JSON")
    args = parser.parse_args(argv)

    is_url = args.target.startswith(("http://", "https://", "file://"))
    if not is_url and not os.path.isfile(args.target):
        print(f"ui-gate: {args.target} is neither a file nor a URL", file=sys.stderr)
        return 2
    url = args.target if is_url else pathlib.Path(args.target).resolve().as_uri()
    profile = args.profile or (None if is_url else page_profile(pathlib.Path(args.target))) \
        or repo_profile(pathlib.Path.cwd())
    min_target = args.min_target or PROFILES[profile]["min_target"]
    viewport = MOCKUP_VIEWPORT if not is_url else (args.viewport or PROFILES[profile])

    results = {}
    chrome = None
    try:
        chrome = Chrome(find_chrome(args.chrome), args.timeout)
        for theme in [t.strip() for t in args.theme.split(",") if t.strip()]:
            results[theme] = audit(chrome, url, theme, viewport, profile, min_target, args.wait_for, args.settle)
    except (GateError, OSError) as error:
        print(f"ui-gate: could not run: {error}", file=sys.stderr)
        return 2
    finally:
        if chrome:
            chrome.close()

    findings = group(results)
    any_result = next(iter(results.values()))
    if not any_result["mockup"]:
        seen = any_result["seen"][0]
        print(f'ui-gate: audited "{seen["text"]}" ({seen["controls"]} controls). If that is not the screen '
              "you meant, pass --wait-for with a selector only it has.", file=sys.stderr)
    what = f"{any_result['scopes']} option(s)" if any_result["mockup"] else "the screen"
    if args.json:
        print(json.dumps({"target": args.target, "profile": profile, "min_target": min_target,
                          "findings": [dict(f, themes=t) for t, f in findings]}, indent=2))
    else:
        for themes, f in findings:
            print(f"{themes:<10} {f['scope']:<9} {f['rule']:<16} {f['where']}  {f['detail']}")
    summary = f"{args.target}: profile {profile}, min target {min_target}, {what}, {'+'.join(results)}"
    if findings:
        print(f"ui-gate: {len(findings)} finding(s) on {summary}. Fix the page; never weaken the audit.",
              file=sys.stderr)
        return 1
    print(f"ui-gate: clean on {summary}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
