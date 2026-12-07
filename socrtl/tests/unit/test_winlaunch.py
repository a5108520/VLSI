"""The installed Windows app's entry point: no console (output to a log), the demo on the first start, errors shown."""

from __future__ import annotations

import sys

from socrtl.apps import winlaunch as W


def test_entry_opens_last_or_demo_and_reports_problems(tmp_path, monkeypatch):
    shown, ran = [], []
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(W, "_message", lambda text, title="SoC Builder": shown.append(text))
    import socrtl.apps.desktop as D

    monkeypatch.setattr(D, "run_app", lambda project, **k: ran.append(project) or 0)
    monkeypatch.setattr(D, "last_project", lambda: None)
    monkeypatch.setattr(W, "bundled_demo", lambda: None)
    assert W.main([]) == 2 and "No project" in shown[-1]                      # nothing to open: said, not a silent exit
    assert W.main([str(tmp_path / "nope.yaml")]) == 2 and "not found" in shown[-1]
    demo = tmp_path / "demo" / "project.yaml"
    demo.parent.mkdir()
    demo.write_text("x")
    monkeypatch.setattr(W, "bundled_demo", lambda: demo)
    assert W.main([]) == 0 and ran[-1] == demo                                # the first start opens the demo
    monkeypatch.setattr(D, "run_app", lambda project, **k: (_ for _ in ()).throw(RuntimeError("broken design")))
    assert W.main([str(demo)]) == 1 and "broken design" in shown[-1]


def test_pythonw_output_goes_to_the_app_log(tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    out, err = sys.stdout, sys.stderr
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    try:
        log = W._log_to_file()
        print("hello from the app")
        sys.stdout.flush()
    finally:
        f = sys.stdout
        sys.stdout, sys.stderr = out, err
        f.close()
    assert log == tmp_path / "home" / "logs" / "app.log" and "hello from the app" in log.read_text()


def test_a_handed_over_app_server_stops_when_no_page_uses_it():
    import threading
    import time

    from socrtl.apps.desktop import wait_idle

    stop = threading.Event()
    th = threading.Thread(target=stop.wait, daemon=True)
    th.start()
    seen = [time.time()]
    t0 = time.time()
    wait_idle(th, seen, idle_s=0.6, step=0.1)                 # no request: returns after the idle time
    assert 0.5 < time.time() - t0 < 3 and th.is_alive()
    seen[0] = time.time() + 5                                # a page keeps talking: does not return
    done = threading.Event()
    threading.Thread(target=lambda: (wait_idle(th, seen, idle_s=0.6, step=0.1), done.set()), daemon=True).start()
    assert not done.wait(1.0)
    stop.set()                                               # the server ends: returns
    assert done.wait(3)
