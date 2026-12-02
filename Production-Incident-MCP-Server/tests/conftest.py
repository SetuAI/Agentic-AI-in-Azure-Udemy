"""
================================================================================
tests/conftest.py  -  SHARED SET-UP FOR EVERY TEST
================================================================================

PURPOSE
-------
pytest reads this file automatically, before it runs any test in this folder.
Anything defined here applies to EVERY test file.

WHAT PROBLEM DOES IT SOLVE
--------------------------
The server now remembers search results for a while (mcp_server/cache.py).
In the tests, that's a problem: if one test saves a result, the NEXT test
asking the same search would get that saved result, and never reach the fake
Azure it set up. The test would then check the wrong thing.

So before every test, we empty the cache. Every test starts clean.

WHERE IT FITS
-------------
    pytest starts
        │
        ▼
    conftest.py   ← THIS FILE   (empties the cache before each test)
        │
        ▼
    test_cache.py, test_query_safety.py, test_new_tools.py, ...

HOW TO RUN
----------
You never run this file directly. "uv run pytest" uses it on its own.
================================================================================
"""


# ── IMPORTS ───────────────────────────────────────────────────────────────────

import pytest
# The test runner. We use its "fixture" feature, below.

from mcp_server import cache
# The cache we empty before each test.


# ── THE SET-UP THAT RUNS BEFORE EVERY TEST ────────────────────────────────────

@pytest.fixture(autouse=True)
# A "fixture" is set-up code that pytest runs around a test.
# "autouse=True" means: run it for EVERY test, without the test asking for it.

def empty_cache():
    # Runs before each test, and again after it.
    """Start and finish every test with an empty cache."""
    # The function's one-line description.

    cache.clear()
    # Before the test: forget every saved result.

    yield
    # "yield" hands control to the test. The test runs here.

    cache.clear()
    # After the test: forget again, so nothing leaks into the next test.