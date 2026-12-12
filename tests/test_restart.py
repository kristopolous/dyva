"""Restart endpoint + re-exec — pytest.

Settings has a Shutdown button (POST /shutdown -> SIGINT -> graceful stop -> process exits).
Restart (POST /restart) is the SAME graceful stop, but main() re-execs the process afterwards
instead of exiting — the classic shutdown-then-exec: the graceful stop releases the listening
socket bind, THEN the new process re-binds. Because it reloads the source file, it doubles as
the deploy button.

Two properties that silently break it if miswired, each pinned below:

  1. /restart is admin-gated exactly like /shutdown — it kills the running server, so an
     unauthenticated caller must be refused and must NOT arm a restart.
  2. Restart ARMS the re-exec flag; _finish_or_reexec() then re-execs iff armed. A plain
     shutdown must NOT arm it — otherwise every shutdown turns into a restart and you could
     never actually stop dyva.

os.kill and os.execv are injected/stubbed so the test process is never signalled or replaced.

RED before the feature exists: dyva has no handle_restart / _finish_or_reexec / _RESTART_REQUESTED.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


class _Req:
    def __init__(self, headers=None, remote="203.0.113.7"):
        self.headers = headers or {}
        self.remote = remote


def _run(coro):
    return asyncio.run(coro)


def test_restart_requires_admin_when_password_set(monkeypatch):
    # RED when: /restart isn't gated (anyone could bounce the server), or a refused call still
    # arms the flag.
    monkeypatch.setattr(dyva, "ADMIN_PW", dyva._hash_pw("secret"))
    monkeypatch.setattr(dyva, "_RESTART_REQUESTED", False)
    monkeypatch.setattr(os, "kill", lambda *a, **k: None)      # never signal the test runner
    resp = _run(dyva.handle_restart(_Req()))                   # no X-Admin-Key
    assert resp.status == 403
    assert dyva._RESTART_REQUESTED is False                    # gate blocked -> nothing armed


def test_restart_arms_the_flag_with_the_admin_key(monkeypatch):
    # RED when: the handler doesn't record that a RESTART (not a shutdown) was asked — main()
    # would then exit instead of re-execing.
    monkeypatch.setattr(dyva, "ADMIN_PW", dyva._hash_pw("secret"))
    monkeypatch.setattr(dyva, "_RESTART_REQUESTED", False)
    monkeypatch.setattr(os, "kill", lambda *a, **k: None)
    resp = _run(dyva.handle_restart(_Req({"X-Admin-Key": "secret"})))
    assert resp.status == 200
    assert dyva._RESTART_REQUESTED is True


def test_finish_reexecs_faithfully_only_when_armed(monkeypatch):
    # RED when: an armed restart exits instead of re-execing, or re-execs with the wrong argv
    # (a non-faithful relaunch — wrong interpreter/flags/entrypoint).
    calls = []
    monkeypatch.setattr(dyva, "_RESTART_REQUESTED", True)
    dyva._finish_or_reexec(execv=lambda path, argv: calls.append((path, argv)))
    assert len(calls) == 1
    path, argv = calls[0]
    assert argv[0] == path                        # execv(path, argv) convention: argv[0] == path
    assert list(argv) == list(sys.orig_argv)      # relaunched exactly as we were started


def test_finish_does_not_reexec_on_a_plain_shutdown(monkeypatch):
    # RED when: _finish_or_reexec re-execs with the flag clear — a shutdown would never stop.
    calls = []
    monkeypatch.setattr(dyva, "_RESTART_REQUESTED", False)
    dyva._finish_or_reexec(execv=lambda path, argv: calls.append((path, argv)))
    assert calls == []


# ---- the wiring: WHERE main() calls the re-exec hook relative to web.run_app --------------
# The feature shipped broken here and the four tests above never caught it, because they test
# the helper in isolation — not the control flow around the server call. aiohttp's web.run_app
# catches the SIGINT/GracefulExit INTERNALLY and RETURNS NORMALLY (verified against aiohttp
# 3.14 source: `except (GracefulExit, KeyboardInterrupt): pass`, then a clean return). So a
# /restart whose re-exec lived only in main()'s `except KeyboardInterrupt` never fired: run_app
# returned, main fell through the except, and the process just exited. The Restart button was a
# Shutdown button. `_serve_and_maybe_reexec(run)` is the extracted control flow; it must reach
# the re-exec hook on run_app's NORMAL-return path, and must NOT re-exec a startup crash.


def test_reexec_hook_runs_after_a_graceful_return(monkeypatch):
    # THE bug guard. run() returning normally is exactly what web.run_app does on the restart
    # SIGINT. RED when: the hook is reached only on a raised interrupt (the shipped wiring).
    # VERIFIED by mutation: moving the hook call back inside `except` makes this fail (hook
    # never runs on a normal return) while the interrupt test below still passes.
    hits = []
    dyva._serve_and_maybe_reexec(lambda: None, reexec=lambda: hits.append("reexec"))
    assert hits == ["reexec"]


def test_reexec_hook_runs_on_a_propagated_interrupt(monkeypatch):
    # RED when: a KeyboardInterrupt/SystemExit that DOES escape run_app skips the hook — the
    # restart would be lost on the rare path where the interrupt propagates.
    for exc in (KeyboardInterrupt, SystemExit):
        hits = []
        def run():
            raise exc()
        dyva._serve_and_maybe_reexec(run, reexec=lambda: hits.append("reexec"))
        assert hits == ["reexec"]


def test_startup_crash_propagates_and_never_reexecs(monkeypatch):
    # RED when: a startup failure is swallowed, or (worse) triggers a re-exec — which would
    # spin a crash-loop of re-execs instead of printing the error and exiting once.
    hits = []
    def run():
        raise ValueError("port already in use")
    import pytest
    with pytest.raises(ValueError):
        dyva._serve_and_maybe_reexec(run, reexec=lambda: hits.append("reexec"))
    assert hits == []


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
