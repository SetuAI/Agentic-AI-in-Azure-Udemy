"""
================================================================================
tests/test_cache.py  -  CHECKS FOR THE TOOL-RESULT CACHE
================================================================================

PURPOSE
-------
Checks that the server remembers Azure search results correctly
(mcp_server/cache.py), and that it never remembers something it shouldn't.

None of these tests need Azure. Where a tool would search Azure, we swap in
a FAKE Azure that counts how many times it was asked. Then we can check:
"did the second call reach Azure, or did it come from the cache?"

WHAT IT CHECKS
--------------
    1. The same tool call twice → Azure is searched ONCE.
    2. Different inputs (another app, another time window) → never mixed up.
    3. A settled time window is kept for 30 minutes; a window that touches
       NOW is kept for only 60 seconds.
    4. A result with [hidden] text (Prompt Shields unreachable) is NOT saved.
    5. A failed search is NOT saved: the next call tries Azure again.
    6. run_log_query is NEVER cached.
    7. Postmortem searches are cached too.
    8. The cache never grows past its size limit; the oldest result goes first.
    9. Changing a result we got back does not change the saved result.

WHERE IT FITS
-------------
    tests/conftest.py empties the cache before each test
            │
            ▼
    test_cache.py   ← THIS FILE
            │
            ▼
    mcp_server/tools.py → run_kql() → mcp_server/cache.py

HOW TO RUN
----------
From the project folder:

    uv run pytest tests/test_cache.py -v

EXPECTED OUTPUT
---------------
Every test shows PASSED.
================================================================================
"""


# ── IMPORTS ───────────────────────────────────────────────────────────────────

from datetime import datetime, timedelta, timezone
# "datetime" is a date plus a time. "timedelta" is a length of time.
# "timezone.utc" is UTC. We use them to build time windows that ended long
# ago, and windows that end right now.

from types import SimpleNamespace
# A quick way to make a small object with any fields we like. We use it to
# build the fake Azure's replies, which must look like the real ones.

import pytest
# The test runner. "pytest.raises" checks that an error happens.

from azure.core.exceptions import HttpResponseError
# The error the real Azure gives when it refuses a search. Our fake raises it
# once, to check that a failed search is never saved.

from azure.monitor.query import LogsQueryStatus
# The "it worked" label the real Azure uses in its replies. Our fake uses it too.

from mcp.server.mcpserver.exceptions import ToolError
# The error our tools raise when a search fails.

from config import settings
# Our settings. We fill in a pretend workspace ID, so the tools don't stop
# at "LOG_ANALYTICS_WORKSPACE_ID is empty".

from mcp_server import cache, postmortems, shields, tools
# The code under test:
#   cache         the cache itself
#   postmortems   the postmortem search (we swap it for a fake)
#   shields       Prompt Shields (we swap it for a fake)
#   tools         the tools that use the cache


# ── A FAKE AZURE THAT COUNTS ITS SEARCHES ─────────────────────────────────────

class CountingAzure:
    # Pretends to be Azure's LogsQueryClient. It hands back the rows we give
    # it, and counts how many times it was asked.
    """A fake Log Analytics that counts its searches."""
    # The class's one-line description.

    def __init__(self, rows: list[list], columns: list[str], fail_first: bool = False):
        # Called when we create the fake.
        #   rows        the rows to hand back, e.g. [["Timed out ...", 571]]
        #   columns     the column names, e.g. ["Message", "Count"]
        #   fail_first  if True, the FIRST search fails, the way a real Azure
        #               error would
        self.rows = rows
        # Remember the rows.
        self.columns = columns
        # Remember the column names.
        self.fail_first = fail_first
        # Remember whether to fail once.
        self.searches = 0
        # How many searches we've received. Starts at 0.

    def query_workspace(self, workspace_id, query, **options):
        # Same name and inputs as the real Azure method, so tools.py can't
        # tell the difference.
        self.searches += 1
        # Count this search.
        if self.fail_first and self.searches == 1:
            # This is the first search, and we were told to fail it.
            raise HttpResponseError(message="Pretend Azure error")
            # Fail the way the real Azure does.
        table = SimpleNamespace(columns=self.columns, rows=self.rows)
        # A pretend table holding our rows.
        return SimpleNamespace(status=LogsQueryStatus.SUCCESS, tables=[table])
        # A pretend "it worked" reply, holding that table.


def use_fake_azure(monkeypatch, rows=None, columns=None, fail_first=False) -> CountingAzure:
    # Swaps the real Azure for a CountingAzure, for one test only.
    # "monkeypatch" is a pytest helper that undoes every swap after the test.
    """Make tools.py talk to a CountingAzure, and return that fake."""
    # The function's one-line description.

    fake = CountingAzure(rows if rows is not None else [["Timed out waiting for a connection", 571]],
                         columns or ["Message", "Count"], fail_first)
    # Make the fake. By default it returns one error message with its count.

    monkeypatch.setattr(tools, "get_client", lambda: fake)
    # Every time tools.py asks for an Azure connection, give it the fake.

    monkeypatch.setattr(settings, "LOG_ANALYTICS_WORKSPACE_ID", "test-workspace")
    # A pretend workspace ID, so the "is it empty?" check passes.

    return fake
    # Give the fake back, so the test can count its searches.


def pass_all_texts(monkeypatch):
    # Swaps Prompt Shields for a fake that says "no attack" to every text.
    """Make Prompt Shields pass every text."""
    # The function's one-line description.

    shields._verdicts.clear()
    # Forget any verdicts remembered from earlier tests.

    monkeypatch.setattr(shields, "send_to_prompt_shields", lambda texts: [False] * len(texts))
    # The fake: one False ("no attack") for each text.


def shields_unreachable(monkeypatch):
    # Swaps Prompt Shields for a fake that always fails, as if Azure were down.
    """Make every Prompt Shields check fail."""
    # The function's one-line description.

    shields._verdicts.clear()
    # Forget any remembered verdicts, so every text really goes to the fake.

    def fail(texts):
        # The fake: it always raises an error.
        raise ConnectionError("Prompt Shields is down")
        # Like a real network failure.

    monkeypatch.setattr(shields, "send_to_prompt_shields", fail)
    # Use the failing fake.


def local_text(moment: datetime) -> str:
    # Turns a UTC moment into the local-time text the tools expect,
    # like "2026-11-27 02:00".
    """A UTC datetime as 'YYYY-MM-DD HH:MM' in local time."""
    # The function's one-line description.

    return moment.astimezone(tools.LOCAL_TZ).strftime(tools.TIME_FORMAT)
    # Change it to local time, then write it as text.


PAST_START, PAST_END = "2026-10-29 02:00", "2026-10-29 03:00"
# A time window that ended long ago: a SETTLED window, kept for 30 minutes.


# ==============================================================================
# 1 and 2. Same call → one search. Different inputs → separate searches.
# ==============================================================================

def test_same_call_searches_azure_once(monkeypatch):
    # The same tool call, twice, must reach Azure only once.
    fake = use_fake_azure(monkeypatch)
    # Use the counting fake.
    pass_all_texts(monkeypatch)
    # Let every text through Prompt Shields.

    first = tools.get_errors("payments", PAST_START, PAST_END)
    # First call: the cache is empty, so this searches Azure.
    second = tools.get_errors("payments", PAST_START, PAST_END)
    # Second call: same inputs, so this should come from the cache.

    assert fake.searches == 1
    # Azure was searched only once.
    assert first == second
    # Both calls gave the same result.


def test_different_inputs_are_never_mixed_up(monkeypatch):
    # Another app, or another time window, is a different search.
    fake = use_fake_azure(monkeypatch)
    # Use the counting fake.
    pass_all_texts(monkeypatch)
    # Let every text through.

    tools.get_errors("payments", PAST_START, PAST_END)
    # Search 1.
    tools.get_errors("notifications", PAST_START, PAST_END)
    # Another app: search 2.
    tools.get_errors("payments", PAST_START, "2026-10-29 04:00")
    # Another time window: search 3.

    assert fake.searches == 3
    # Three different searches, so Azure was asked three times.


# ==============================================================================
# 3. How long results are kept
# ==============================================================================

def test_settled_window_is_kept_for_30_minutes(monkeypatch):
    # A window that ended long ago: still saved after 61 seconds, gone after 30 minutes.
    fake = use_fake_azure(monkeypatch)
    # Use the counting fake.
    pass_all_texts(monkeypatch)
    # Let every text through.
    now = [1000.0]
    # A pretend clock, in seconds. It's a list so the lambda below sees changes to it.
    monkeypatch.setattr(cache, "_clock", lambda: now[0])
    # The cache now reads our pretend clock.

    tools.get_errors("payments", PAST_START, PAST_END)
    # Search 1: saved for 30 minutes.

    now[0] += 61
    # Jump forward 61 seconds.
    tools.get_errors("payments", PAST_START, PAST_END)
    # Still saved: no new search.
    assert fake.searches == 1
    # Check: still only one search.

    now[0] += cache.SETTLED_SECONDS
    # Jump forward 30 more minutes.
    tools.get_errors("payments", PAST_START, PAST_END)
    # Expired now: a new search.
    assert fake.searches == 2
    # Check: Azure was asked again.


def test_window_touching_now_expires_after_60_seconds(monkeypatch):
    # A window that ends right now: kept for only 60 seconds.
    fake = use_fake_azure(monkeypatch)
    # Use the counting fake.
    pass_all_texts(monkeypatch)
    # Let every text through.
    now = [1000.0]
    # A pretend clock.
    monkeypatch.setattr(cache, "_clock", lambda: now[0])
    # The cache reads it.

    end = datetime.now(timezone.utc)
    # The window ends now.
    start, end = local_text(end - timedelta(hours=1)), local_text(end)
    # The last hour, written as local-time text.

    tools.get_errors("payments", start, end)
    # Search 1: saved for 60 seconds only.
    now[0] += 30
    # 30 seconds later.
    tools.get_errors("payments", start, end)
    # Still saved.
    assert fake.searches == 1
    # Check: one search so far.

    now[0] += 31
    # 61 seconds after the first search.
    tools.get_errors("payments", start, end)
    # Expired: a new search.
    assert fake.searches == 2
    # Check: Azure was asked again.


def test_ttl_rules():
    # The rule on its own: no end or a recent end → 60 seconds; an old end → 30 minutes.
    now = datetime.now(timezone.utc)
    # The time right now, in UTC.
    assert cache.ttl_for_window(None) == cache.LIVE_SECONDS
    # No fixed end (like "the last 24 hours"): short.
    assert cache.ttl_for_window(now - timedelta(minutes=5)) == cache.LIVE_SECONDS
    # Ended 5 minutes ago: logs may still be arriving, so short.
    assert cache.ttl_for_window(now - timedelta(hours=2)) == cache.SETTLED_SECONDS
    # Ended 2 hours ago: settled, so long.


# ==============================================================================
# 4 and 5. Things that must never be saved
# ==============================================================================

def test_hidden_result_is_not_saved(monkeypatch):
    # If Prompt Shields can't be reached, the texts become [hidden]. That must not be saved.
    fake = use_fake_azure(monkeypatch)
    # Use the counting fake. Its row has a long message, so Prompt Shields must check it.
    shields_unreachable(monkeypatch)
    # Prompt Shields is down.

    first = tools.get_errors("payments", PAST_START, PAST_END)
    # Search 1. The message comes back as [hidden].
    assert first["errors"][0]["Message"] == shields.HIDDEN_TEXT
    # Check that the message really was hidden.

    tools.get_errors("payments", PAST_START, PAST_END)
    # Same call again.
    assert fake.searches == 2
    # It searched Azure again: the hidden result was not saved.
    assert cache.size() == 0
    # And the cache is still empty.


def test_failed_search_is_not_saved(monkeypatch):
    # A search that fails must not block the next try.
    fake = use_fake_azure(monkeypatch, fail_first=True)
    # The first search fails.
    pass_all_texts(monkeypatch)
    # Let every text through.

    with pytest.raises(ToolError):
        # The first call must fail.
        tools.get_errors("payments", PAST_START, PAST_END)
        # Try it.

    result = tools.get_errors("payments", PAST_START, PAST_END)
    # The second call tries Azure again, and this time it works.
    assert fake.searches == 2
    # Two searches: the failure was not saved.
    assert result["errors"]
    # And the second call got real rows.


# ==============================================================================
# 6 and 7. run_log_query is never cached; postmortem searches are
# ==============================================================================

def test_run_log_query_is_never_cached(monkeypatch):
    # The AI's own searches always go to Azure.
    fake = use_fake_azure(monkeypatch, rows=[[1]], columns=["n"])
    # Use the counting fake, with one short row (nothing for Prompt Shields to check).

    tools.run_log_query("AppLogs_CL | count")
    # Search 1.
    tools.run_log_query("AppLogs_CL | count")
    # Exactly the same search again.

    assert fake.searches == 2
    # Both went to Azure.
    assert cache.size() == 0
    # Nothing was saved.


def test_postmortem_search_is_cached(monkeypatch):
    # The same postmortem search twice → Azure AI Search is asked once.
    searches = []
    # A list to record each search the fake receives.

    def fake_search(query, service):
        # Pretends to be postmortems.search(): records the call, returns one result.
        searches.append((query, service))
        # Record it.
        return [{"id": "PM-2026-03", "title": "Payments ran out of database connections"}]
        # One made-up postmortem.

    monkeypatch.setattr(postmortems, "search", fake_search)
    # Use the fake search.
    pass_all_texts(monkeypatch)
    # Let every text through.

    tools.search_postmortems("payments pool timeouts", "payments")
    # Search 1.
    tools.search_postmortems("payments pool timeouts", "payments")
    # The same search again: from the cache.
    tools.search_postmortems("payments pool timeouts")
    # Without the app filter: a different search.

    assert len(searches) == 2
    # Two real searches: the repeat came from the cache.


# ==============================================================================
# 8 and 9. Size limit, and saved results can't be changed by accident
# ==============================================================================

def test_cache_never_grows_past_its_limit(monkeypatch):
    # With a limit of 3, saving 5 results keeps only the newest 3.
    monkeypatch.setattr(cache, "MAX_ITEMS", 3)
    # A small limit, for this test only.

    for number in range(5):
        # Save 5 results: "key-0" to "key-4".
        cache.put(f"key-{number}", [number], ttl_seconds=60)
        # Each result is a tiny list.

    assert cache.size() == 3
    # Only 3 are kept.
    assert cache.get("key-0") is None and cache.get("key-1") is None
    # The two oldest were dropped.
    assert cache.get("key-4") == [4]
    # The newest is still there.


def test_changing_a_result_does_not_change_the_saved_one(monkeypatch):
    # A tool that changes the result it got must not change what's saved.
    cache.put("key", [{"Message": "original"}], ttl_seconds=60)
    # Save a result.

    got = cache.get("key")
    # Get it back.
    got[0]["Message"] = "changed"
    # Change what we got.

    assert cache.get("key") == [{"Message": "original"}]
    # The saved result is unchanged.