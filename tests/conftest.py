"""Tests marked `live` call a real paid API. They run only when asked for by name (`-m live`), never in the normal
suite, even when their key is in the environment (2026-12-07: a full run started both live AI tests)."""
import pytest


def pytest_collection_modifyitems(config, items):
    if "live" in (config.getoption("markexpr") or ""):
        return
    skip = pytest.mark.skip(reason="costs money: run with -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
