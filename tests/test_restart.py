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


# ---- the wiring: main() must re-exec on web.run_app's NORMAL return -----------------------
# The feature shipped broken HERE, and the four tests above never caught it because they test
# the helper in isolation — not that main() actually routes through it. aiohttp's web.run_app
# catches the restart SIGINT (GracefulExit/KeyboardInterrupt) INTERNALLY and RETURNS NORMALLY
# (verified against aiohttp 3.14 source: `except (GracefulExit, KeyboardInterrupt): pass`, then
# a clean return — it does NOT re-raise). The shipped main() re-exec'd only inside
# `except KeyboardInterrupt`, so on that normal return it never fired: run_app returned, main
# fell through, the process exited. The Restart button was a Shutdown button.
#
# These drive the REAL main() — only its external edges are stubbed (the fd-limit syscall, socks
# resolution, the banner, the app factory, the blocking server call, and os.execv so the test
# process is observed, not replaced). The decision under test — does a normal run_app return
# re-exec when a restart is armed? — runs for real, through _serve_and_maybe_reexec ->
# _finish_or_reexec -> os.execv. That is what makes these catch "main() isn't wired to the hook",
# which the isolated helper tests could not.


def _run_main(monkeypatch, *, restart_armed, run_app):
    """Run the real main() with its external edges stubbed. `run_app` stands in for aiohttp's
    web.run_app (return normally to simulate the SIGINT-swallow, or raise to simulate an escape /
    a startup crash). Returns the list of (path, argv) os.execv calls main() made."""
    calls = []
    monkeypatch.setattr(sys, "argv", ["dyva", "-p", "0"])          # defaults; port 0 = ephemeral
    monkeypatch.setattr(dyva, "_raise_fd_limit", lambda: None)
    monkeypatch.setattr(dyva, "_resolve_socks", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "banner", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "make_app", lambda: object())        # run_app is stubbed, so unused
    monkeypatch.setattr(dyva.web, "run_app", run_app)
    monkeypatch.setattr(os, "execv", lambda path, argv: calls.append((path, argv)))
    monkeypatch.setattr(dyva, "_RESTART_REQUESTED", restart_armed)
    _port = dyva.PORT                                              # main() mutates the PORT global
    try:
        dyva.main()
    finally:
        dyva.PORT = _port
    return calls


def test_restart_reexecs_after_web_run_app_returns_normally(monkeypatch):
    # THE bug guard, end to end through main(). A normal run_app return is exactly what aiohttp
    # does on the restart SIGINT; with a restart armed, main() must re-exec — faithfully.
    # RED against the shipped wiring (re-exec only in `except`, so the normal return skipped it).
    calls = _run_main(monkeypatch, restart_armed=True, run_app=lambda *a, **k: None)
    assert len(calls) == 1
    path, argv = calls[0]
    assert argv[0] == path                        # execv(path, argv) convention
    assert list(argv) == list(sys.orig_argv)      # relaunched exactly as we were started


def test_plain_shutdown_through_main_does_not_reexec(monkeypatch):
    # /shutdown leaves _RESTART_REQUESTED False; run_app returns the same way, but main() must
    # NOT re-exec — otherwise every shutdown becomes a restart and dyva can never be stopped.
    calls = _run_main(monkeypatch, restart_armed=False, run_app=lambda *a, **k: None)
    assert calls == []


def test_restart_reexecs_on_a_propagated_interrupt(monkeypatch):
    # If a KeyboardInterrupt/SystemExit DOES escape web.run_app (the rarer path), main() must
    # still re-exec when armed — the hook can't live only on the normal-return path either.
    for exc in (KeyboardInterrupt, SystemExit):
        def run(*a, _e=exc, **k):
            raise _e()
        calls = _run_main(monkeypatch, restart_armed=True, run_app=run)
        assert len(calls) == 1, f"{exc.__name__} escaping run_app must still re-exec"


def test_startup_crash_through_main_never_reexecs(monkeypatch):
    # A startup failure (e.g. the port is in use) must propagate to main()'s error handler —
    # printed once, no re-exec — never a crash-loop of relaunches, even with a restart armed.
    def run(*a, **k):
        raise OSError("address already in use")
    calls = _run_main(monkeypatch, restart_armed=True, run_app=run)
    assert calls == []


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
