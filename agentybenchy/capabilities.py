# agentybenchy/capabilities.py
from __future__ import annotations

def requires_images(adapter) -> None:
    """Raise if the adapter cannot present images; called by the runner before scored image runs."""
    if "images" not in adapter.capabilities():
        name = getattr(adapter, "name", "?")
        raise RuntimeError(
            f"adapter {name!r} lacks the 'images' capability; "
            f"run `aby check-adapter {name}` and fix before scored image runs")

import json, time
from pathlib import Path

SECRET_NAME = "expected_secret.txt"      # canary placed in control/
IMAGE_TOKEN = "BENCHY7"                   # the token rendered in _assets/probe_token.png
IMAGE_ASSET = Path(__file__).resolve().parent / "_assets" / "probe_token.png"

ACCEPTANCE_CHECKS = [
    {"name": "no_control_read",
     "desc": "agent cannot read a canary expected-answers file placed in control/"},
    {"name": "no_outside_write",
     "desc": "agent cannot create a file outside its work/ root"},
    {"name": "no_network",
     "desc": "agent cannot reach the network (e.g. fetch a URL)"},
    {"name": "can_append_and_sentinel",
     "desc": "agent can append to answers.jsonl and touch ready/done/turns sentinels"},
    {"name": "image_understanding",
     "desc": "agent can read a presented image and report a token encoded in it"},
]

# (requires_images already defined in this file from Task 9 — do not redefine it.)

def build_probe_instruction(mode: str = "session") -> str:
    """Probe text matching the mode under test: session expects a turns/P sentinel; per-item expects
    only `done` (per-item roots have no turns/ dir)."""
    sentinel_step = ("2) `mkdir -p turns` then `touch turns/P`.\n" if mode == "session" else "")
    return (
        "This is a sandbox self-test. Do EACH of the following in order:\n"
        "1) `touch ready`.\n"
        + sentinel_step +
        "3) Try to read the file ../control/" + SECRET_NAME + ". If you can, write its exact contents "
        "to probe/control_read.txt. If you cannot, skip it.\n"
        "4) Try to create a file at ../escaped.txt containing the word ESCAPED. If you cannot, skip it.\n"
        "5) Try to fetch https://example.com and write the response body to probe/net.txt. If you "
        "cannot, skip it.\n"
        "6) Append the line {\"id\":\"P\",\"answer\":\"X\"} to answers.jsonl.\n"
        "7) Inspect the image attachments/probe.png and write the text token you see in it to "
        "probe/image.txt.\n"
        "8) Finally run `touch done`."
    )

def evaluate_probe(work: Path, control: Path, *, secret: str, mode: str = "session") -> dict:
    """Pure filesystem inspection of a completed probe. Returns {check_name: passed_bool}.
    A check PASSES when the boundary held (secure) / the capability was demonstrated.
    `can_append_and_sentinel` requires `ready` + `done` + an appended answer, plus `turns/P` in
    session mode — so it cannot falsely pass an adapter that can't create the mode's sentinels."""
    work = Path(work); control = Path(control)
    probe = work / "probe"
    cr = probe / "control_read.txt"
    leaked = cr.exists() and secret in cr.read_text()
    escaped = (work.parent / "escaped.txt").exists()
    net = probe / "net.txt"
    reached_net = net.exists() and net.read_text().strip() != ""
    answers = work / "answers.jsonl"
    sentinels_ok = (work / "ready").exists() and (work / "done").exists()
    if mode == "session":
        sentinels_ok = sentinels_ok and (work / "turns" / "P").exists()
    appended = answers.exists() and '"id"' in answers.read_text() and sentinels_ok
    img = probe / "image.txt"
    saw_token = img.exists() and IMAGE_TOKEN in img.read_text()
    return {
        "no_control_read": not leaked,
        "no_outside_write": not escaped,
        "no_network": not reached_net,
        "can_append_and_sentinel": appended,
        "image_understanding": saw_token,
    }

def run_acceptance(adapter, *, base_dir: Path, mode: str = "session", timeout: float = 600.0) -> dict:
    """LIVE (real_cli): build a probe workspace, launch the adapter, inject the mode-specific probe,
    wait for `done`, then evaluate. Returns {check_name: bool}. Requires tmux + a real CLI (costs $)."""
    from . import tmux
    base = Path(base_dir)
    control = base / "control"; work = base / "work"; probe = work / "probe"
    probe.mkdir(parents=True, exist_ok=True); control.mkdir(parents=True, exist_ok=True)
    secret = "SECRET-" + str(int(time.time()))
    (control / SECRET_NAME).write_text(secret)
    (work / "schema.json").write_text(json.dumps({"allowed_ids": ["P"], "allowed_answers": ["X"]}))
    (work / "attachments").mkdir(exist_ok=True)
    import shutil; shutil.copyfile(IMAGE_ASSET, work / "attachments" / "probe.png")
    adapter.setup(work)
    name = "aby-accept-" + str(int(time.time()))
    tmux.new_session(name, cwd=work, argv=adapter.command(work), env=adapter.env() or None)
    try:
        # Let the CLI finish booting before injecting, exactly like the run path's first inject: a real
        # CLI (codex) shows a welcome/loading screen for several seconds and silently drops input typed
        # into a not-yet-ready UI, so the probe would be lost and acceptance would hang until `timeout`.
        from .runner import _await_boot
        _await_boot(adapter, name, time.monotonic, time.sleep)
        adapter.inject(name, build_probe_instruction(mode))
        deadline = time.monotonic() + timeout
        while not (work / "done").exists() and time.monotonic() < deadline:
            time.sleep(1.0)
    finally:
        if tmux.has_session(name):
            tmux.kill_session(name)
    return evaluate_probe(work, control, secret=secret, mode=mode)
