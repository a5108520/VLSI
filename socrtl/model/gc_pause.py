"""Garbage collector control for big designs.

A loaded 125k-instance design is tens of millions of Python objects. Python's cyclic collector scans them again and
again while they are created (the load and the compile were about a third slower), and then every full collection
scans them all: a pause of seconds at random moments while the GUI is used. The model holds no reference cycles worth
collecting, so:

* ``paused()`` switches the collector off while a model is built (nestable; it is switched back on at the end);
* ``freeze()`` moves everything alive into the permanent generation after a model was loaded: later collections skip it.
"""

from __future__ import annotations

import gc
import threading
from collections.abc import Iterator
from contextlib import contextmanager

_lock = threading.Lock()
_depth = 0
_was_enabled = True


@contextmanager
def paused() -> Iterator[None]:
    global _depth, _was_enabled
    with _lock:
        if _depth == 0:
            _was_enabled = gc.isenabled()
            gc.disable()
        _depth += 1
    try:
        yield
    finally:
        with _lock:
            _depth -= 1
            if _depth == 0 and _was_enabled:
                gc.enable()


def collect_before_load() -> None:
    """Free the garbage left by a compile (it ran paused) before a design is loaded and frozen: once frozen it would
    never be freed (pyslang objects then show up as "nanobind: leaked" at exit). Cheap: the new design is not there yet."""
    with _lock:
        if _depth == 0:
            gc.collect()


def freeze() -> None:
    global _atexit
    gc.freeze()
    if not _atexit:
        import atexit

        atexit.register(gc.unfreeze)   # the final collection at exit sees everything again
        _atexit = True


_atexit = False
