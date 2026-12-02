"""
================================================================================
mcp_server/cache.py  -  THE TOOL-RESULT CACHE
================================================================================

PURPOSE
-------
This file REMEMBERS the results of our Azure searches for a short time.

When a tool asks the same search again, with the same inputs, we hand back
the saved result instead of asking Azure again.

    get_errors(payments, 02:00-03:00)   first time  → searches Log Analytics  (2-5 seconds)
    get_errors(payments, 02:00-03:00)   again       → saved result            (milliseconds)

WHAT PROBLEM DOES IT SOLVE
--------------------------
During one incident, the SAME searches happen again and again:
    - the AI often repeats a tool call while it investigates,
    - several engineers ask about the same app and the same time window.

Every repeat costs a Log Analytics search: a few seconds of waiting, and
one more query against Log Analytics' limit on how many queries we may run
in a short time. Every repeat also sends the same log texts to Prompt
Shields again.

WHY THIS IS NOT PROMPT CACHING OR LLM RESPONSE CACHING
------------------------------------------------------
Our server has NO AI model of its own. It never sends a prompt, and it
never writes an answer. The AI app (Claude, Copilot) does that, on its own
side. So the only slow, repeated work on OUR side is the Azure searches.
That's what we cache.

HOW LONG A RESULT IS KEPT
-------------------------
How long a saved result stays valid is called its TTL ("time to live").

    A time window that ended MORE than 15 minutes ago     → 30 minutes
        Those logs won't change any more. (15 minutes covers the delay
        before new logs show up in Log Analytics.)

    A time window that touches NOW, or has no end         → 60 seconds
        New logs keep arriving, so the result goes stale quickly.
        Example: get_error_summary, which looks at "the last N hours".

    A postmortem search                                   → 1 hour
        The 8 reports only change when someone runs build_index.py.

THE THREE SAFETY RULES
----------------------
    1. We save a result only AFTER Prompt Shields has checked it.
       So a saved result is always a checked result.

    2. We NEVER save a result that contains [hidden] (Prompt Shields could
       not be reached). Otherwise one short outage would keep hiding every
       log text for 30 minutes. Errors are never saved either.

    3. We keep at most 500 results. When full, the OLDEST one is dropped.

WHAT IS NEVER CACHED
--------------------
    run_log_query: the AI writes that search itself, it can be anything,
    and it's the least predictable tool. It always goes to Azure.

WHERE IT FITS
-------------
    AI app calls a tool, e.g. get_errors(payments, 02:00-03:00)
          │
          ▼
    tools.py → run_kql(the KQL search)
          │
          ▼
    cache.py → get(key)   ← THIS FILE
          │
          ├── found, not expired → return the saved result
          │
          └── not found or expired
                  │
                  ▼
              Log Analytics search → Prompt Shields check
                  │
                  ▼
              cache.py → put(key, result, ttl)   ← THIS FILE
                  │
                  ▼
              return the result

WHERE THE CACHE LIVES
---------------------
In the server's MEMORY: a plain Python dictionary. This is enough for our
setup, which runs ONE App Service instance. Two things to know:
    - Every restart (every deploy) empties it. That's fine: it fills again.
    - With several instances, each would keep its own copy. The next step
      then is a shared cache, such as Azure Managed Redis.

WHAT IT NEEDS IN .env
---------------------
Nothing.

HOW TO RUN
----------
You never run this file directly. tools.py uses it. To see it working,
start the server and call the same tool twice: the server's terminal
shows "Cache miss" the first time and "Cache hit" the second time.

EXPECTED OUTPUT
---------------
    INFO | mcp_server.cache | Cache miss (0 saved): AppLogs_CL | where TimeGenerated between ...
    INFO | mcp_server.cache | Cache hit (1 saved): AppLogs_CL | where TimeGenerated between ...
================================================================================
"""


# ── IMPORTS ───────────────────────────────────────────────────────────────────

import copy
# "copy" makes copies of Python values.
# We use copy.deepcopy(): it copies a value AND everything inside it (every
# list, every dictionary). See put() and get() below for why.

import json
# "json" turns Python values into text.
# We use it in one place: to look for the [hidden] text anywhere inside a
# result, however deeply it's nested.

import time
# "time" gives us time.monotonic(): a clock that only ever moves forward.
# We use it to decide when a saved result has expired.
#
# Here, we can notice: we do NOT use the normal wall clock for expiry.
# The wall clock can jump (for example, when the computer corrects its time).
# time.monotonic() never jumps backwards, so expiry is always reliable.

from collections import OrderedDict
# An "OrderedDict" is a dictionary that remembers the ORDER items were added.
# We use it so we can always find, and drop, the OLDEST saved result.

from datetime import datetime, timedelta, timezone
# "datetime" is a date plus a time. "timedelta" is a length of time, like
# 15 minutes. "timezone.utc" is the UTC time zone.
# We use them to check whether a search's time window ended long enough ago.

from config.logging_config import get_logger
# Our logger, to print "Cache hit" and "Cache miss" lines with the time.

from mcp_server import shields
# The Prompt Shields module. We only use its HIDDEN_TEXT, the text that
# replaces log lines Prompt Shields could not check. A result containing it
# must never be saved.

logger = get_logger(__name__)
# A logger named after this file: "mcp_server.cache".


# ── THE RULES ─────────────────────────────────────────────────────────────────

SETTLED_AFTER = timedelta(minutes=15)
# A time window that ended more than 15 minutes ago is "settled": all its
# logs have arrived in Log Analytics, so its result won't change any more.

SETTLED_SECONDS = 30 * 60
# How long to keep the result of a SETTLED window: 30 minutes.

LIVE_SECONDS = 60
# How long to keep the result of a window that touches NOW, or has no end:
# 60 seconds.

POSTMORTEM_SECONDS = 60 * 60
# How long to keep a postmortem search result: 1 hour.

MAX_ITEMS = 500
# The most results we keep at once. When full, the oldest is dropped.


# ── THE STORE ─────────────────────────────────────────────────────────────────

_store: OrderedDict = OrderedDict()
# The saved results. Each item is:
#     key  →  (expires_at, result)
#
#   key         the search, as text. For a Log Analytics search, the key is
#               the full KQL text. The KQL already contains the app name and
#               the exact UTC times, so two different questions can never
#               share a key.
#   expires_at  the moment (on the monotonic clock) this result stops being valid
#   result      the checked rows
#
# The "_" at the start of the name means: only this file should touch it.

_clock = time.monotonic
# The clock we use for expiry.
#
# Here, we can notice: we keep the clock in a variable, instead of calling
# time.monotonic() directly. That lets the tests swap in a fake clock and
# "jump forward" 61 seconds, without really waiting.


# ==============================================================================
# SECTION 1 - DECIDING HOW LONG TO KEEP A RESULT
# ==============================================================================

def ttl_for_window(window_end: datetime | None) -> int:
    # Takes the END of a search's time window (in UTC), or None if the search
    # has no fixed end. Gives back how many seconds to keep its result.
    #   window ended at 03:00, and it's now 09:00   →  1800 (30 minutes)
    #   window ends now                              →  60
    #   no end at all (None)                         →  60
    """Seconds to keep a search result: long for settled windows, short otherwise."""
    # The function's one-line description.

    if window_end is None:
        # No fixed end: for example get_error_summary ("the last 24 hours"),
        # which always looks up to NOW.
        return LIVE_SECONDS
        # So keep it only briefly.

    settled = window_end < datetime.now(timezone.utc) - SETTLED_AFTER
    # Did the window end more than 15 minutes ago?
    #   datetime.now(timezone.utc)   the time right now, in UTC
    #   - SETTLED_AFTER              minus 15 minutes
    #   window_end < ...             True if the window ended before that moment

    return SETTLED_SECONDS if settled else LIVE_SECONDS
    # Settled → 30 minutes. Otherwise → 60 seconds.


# ==============================================================================
# SECTION 2 - READING AND SAVING
# ==============================================================================

def get(key: str):
    # Takes a key. Gives back the saved result, or None if there is none, or
    # if it has expired.
    """The saved result for this key, or None if missing or expired."""
    # The function's one-line description.

    item = _store.get(key)
    # Look the key up. "item" is (expires_at, result), or None if not saved.

    if item is None:
        # Never saved (or already dropped).
        logger.info("Cache miss (%d saved): %s", len(_store), _short(key))
        # Write a line, so we can see the cache working in the server's terminal.
        return None
        # Nothing to give back.

    expires_at, result = item
    # Split the item into its two parts.

    if _clock() >= expires_at:
        # It's saved, but it has expired.
        del _store[key]
        # Remove it, so it doesn't take up space.
        logger.info("Cache expired (%d saved): %s", len(_store), _short(key))
        # Write a line.
        return None
        # Treat it like a miss: the caller will search Azure again.

    logger.info("Cache hit (%d saved): %s", len(_store), _short(key))
    # A valid saved result. Write a line.

    return copy.deepcopy(result)
    # Give back a COPY of the result, not the saved one itself.
    #
    # Why a copy? A tool might change the result it receives, for example by
    # cutting a list short. If we handed out the saved object itself, that
    # change would quietly change the saved result too, and the next caller
    # would get the changed version. A copy keeps the saved result untouched.


def put(key: str, result, ttl_seconds: int) -> None:
    # Takes a key, a result, and how many seconds to keep it. Saves it,
    # unless the result must not be saved.
    """Save a checked result for ttl_seconds, unless it holds [hidden] text."""
    # The function's one-line description.

    if shields.HIDDEN_TEXT in json.dumps(result, default=str):
        # Safety rule 2: the result contains [hidden], because Prompt Shields
        # could not be reached.
        #   json.dumps(result)   the whole result as ONE text, however deeply
        #                        nested, so a simple "in" check finds the
        #                        [hidden] text anywhere inside it
        #   default=str          turn anything json doesn't know into text,
        #                        so this check can never crash
        logger.info("Not cached (contains [hidden] text): %s", _short(key))
        # Write a line, so we can see why it wasn't saved.
        return
        # Don't save it. The next call will try Prompt Shields again.

    _store[key] = (_clock() + ttl_seconds, copy.deepcopy(result))
    # Save a COPY of the result, with the moment it expires.
    #   _clock() + ttl_seconds   now, plus how long to keep it
    #   copy.deepcopy(result)    a copy, so a later change to the caller's
    #                            result can't change the saved one

    _store.move_to_end(key)
    # Mark it as the NEWEST item. If this key was already saved before,
    # saving it again moves it to the end of the order.

    while len(_store) > MAX_ITEMS:
        # Safety rule 3: too many saved results.
        _store.popitem(last=False)
        # Drop the OLDEST one. "last=False" means: take from the front of
        # the order, where the oldest item is.


def clear() -> None:
    # Empties the cache. The tests call it before each test, so one test's
    # saved results can never leak into another test.
    """Forget every saved result."""
    # The function's one-line description.

    _store.clear()
    # Remove everything.


def size() -> int:
    # Gives back how many results are saved right now.
    """How many results are saved."""
    # The function's one-line description.

    return len(_store)
    # The number of items in the store.


# ==============================================================================
# SECTION 3 - A SMALL HELPER FOR THE LOG LINES
# ==============================================================================

def _short(key: str) -> str:
    # Takes a key (often a long KQL search over several lines). Gives back a
    # short, one-line version for the log.
    """The first 80 characters of the key, on one line."""
    # The function's one-line description.

    return " ".join(key.split())[:80]
    # key.split()        split the text at every space and new line
    # " ".join(...)      put it back together with single spaces, on one line
    # [:80]              keep only the first 80 characters