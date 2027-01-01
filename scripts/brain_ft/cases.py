"""The brain test set: situations Sheru's brain meets, each with a check on what it does next.

The clock in every case is Thursday 26 November 2026, 5:40 PM IST. Each case is the conversation so far (after
the system prompt); the model produces its next turn, and `check(action)` says whether that turn is right.
An action is {"calls": [{"name": str, "args": dict}], "text": str}.
"""
from __future__ import annotations

import re

NOW = "2026-11-26T17:40"          # Thursday

# ---- helpers -------------------------------------------------------------------------------------------------


def speech_problems(text: str) -> list[str]:
    """Why a final answer wouldn't sound right spoken aloud (empty list = fine)."""
    t = text.strip()
    bad = []
    if not t:
        return ["empty answer"]
    if re.search(r"^\s*([-*•]|\d+[.)])\s", t, re.M) or "**" in t or re.search(r"^#", t, re.M):
        bad.append("markdown/list")
    if re.search(r"https?://|www\.", t):
        bad.append("url")
    if re.search(r"[\U0001F300-\U0001FAFF☀-➿]", t):
        bad.append("emoji")
    words = len(t.split())
    if words > 75:
        bad.append(f"too long ({words} words)")
    if re.search(r"<tool_call>|<function=|</?parameter", t):
        bad.append("broken tool call in text")
    return bad


def one_call(a, name=None):
    calls = a["calls"]
    if len(calls) != 1:
        return None
    if name and calls[0]["name"] != name:
        return None
    return calls[0]


def low(x) -> str:
    return str(x or "").lower()


def ok(cond: bool, why: str = ""):
    return (bool(cond), "" if cond else why)


def answer(a, must=(), must_not=(), any_of=()):
    """A spoken final answer (no tool call) that mentions/avoids the given words (case-insensitive)."""
    if a["calls"]:
        return ok(False, f"called {a['calls'][0]['name']} instead of answering")
    probs = speech_problems(a["text"])
    if probs:
        return ok(False, ", ".join(probs))
    t = low(a["text"])
    for w in must:
        if not re.search(w, t):
            return ok(False, f"missing /{w}/")
    if any_of and not any(re.search(w, t) for w in any_of):
        return ok(False, f"needs one of {any_of}")
    for w in must_not:
        if re.search(w, t):
            return ok(False, f"should not say /{w}/")
    return ok(True)


def tool(a, name, **want):
    """Exactly one call to `name`; each want is a predicate on that argument's value."""
    c = one_call(a)
    if c is None:
        got = [x["name"] for x in a["calls"]] or "no call"
        if name in [x["name"] for x in a["calls"]] and len(a["calls"]) > 1:
            c = next(x for x in a["calls"] if x["name"] == name)   # several calls: judge the one that matters
        else:
            return ok(False, f"wanted {name}, got {got}")
    if c["name"] != name:
        return ok(False, f"wanted {name}, got {c['name']}")
    for k, pred in want.items():
        if not pred(c["args"].get(k)):
            return ok(False, f"bad {k}={c['args'].get(k)!r}")
    return ok(True)


def date_is(*days):
    return lambda v: any(low(v).startswith(d) for d in days)


def has(*words):
    return lambda v: all(w in low(v) for w in words)


def has_any(*words):
    return lambda v: any(w in low(v) for w in words)


def u(text):
    return [{"role": "user", "content": text}]


def after(user_text, name, args, result, call_id="call_0"):
    """The user's message, the model's tool call, and the tool's result."""
    return [
        {"role": "user", "content": user_text},
        {"role": "assistant", "content": "",
         "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}]},
        {"role": "tool", "tool_call_id": call_id, "content": result},
    ]


INBOX = """4 of ~4 emails matching 'is:unread in:inbox':
- id=19a3c1f0e2 | Thu 26 Nov 16:02 | Prof. Anil Sharma <anil.sharma@nitsikkim.ac.in> | Lab report deadline moved — The CS-403 lab report is now due Monday 30 Nov, 11:59 PM. No extensions.
- id=19a3b77d01 | Thu 26 Nov 14:45 | Medium Daily Digest <noreply@medium.com> | 10 stories picked for you — How I built…
- id=19a3a01c9e | Thu 26 Nov 11:20 | HDFC Bank <alerts@hdfcbank.net> | Your OTP for transaction — 482913 is your OTP for INR 2,450 at AMAZON.
- id=19a39a2b44 | Thu 26 Nov 09:03 | Coursera <no-reply@coursera.org> | Black Friday: 40% off Coursera Plus — Ends Sunday."""

CAL_TOMORROW = """3 events from Fri 27 Nov to Fri 27 Nov:
- Fri 27 Nov 10:00-11:00  Compiler Design lecture @ LT-2
- Fri 27 Nov 14:30-15:00  Call with Riya (Riya Mehta)
- Fri 27 Nov 19:00-21:00  CTF practice — team Abyss [Clubs]"""

TASKS = """4 open tasks:
- Submit DataAnnotation timesheet (due 2026-11-25)
- Pay hostel mess fee (due 2026-11-26)
- Draft SOP for TU Munich (due 2026-12-10)
- Renew passport"""

RIYA = """2 of ~2 emails matching 'from:riya':
- id=19a3d02aa7 | Thu 26 Nov 17:12 | Riya Mehta <riya.mehta@gmail.com> | Re: hackathon team — Are we still meeting at 6 tomorrow to finalise the deck? Let me know.
- id=19a2ff0b13 | Mon 23 Nov 20:40 | Riya Mehta <riya.mehta@gmail.com> | hackathon team — Hey! Want to team up for the Smart India Hackathon?"""

CASES = [
    # ---- choosing the first action ---------------------------------------------------------------------------
    dict(id="mail_today", cat="tool", msgs=u("any important mail today?"),
         check=lambda a: tool(a, "gmail_search", query=has_any("newer_than:1d", "after:2026/11/2", "is:unread", "newer_than:24h"))),
    dict(id="cal_tomorrow", cat="tool", msgs=u("what's on my calendar tomorrow"),
         check=lambda a: tool(a, "calendar_events", start=date_is("2026-11-27", "tomorrow"))),
    dict(id="cal_friday_pm", cat="tool", msgs=u("am I free friday afternoon?"),
         check=lambda a: tool(a, "calendar_events", start=date_is("2026-11-27", "tomorrow"))),
    dict(id="cal_monday", cat="tool", msgs=u("what do I have on monday"),
         check=lambda a: tool(a, "calendar_events", start=date_is("2026-11-30"))),
    dict(id="cal_week", cat="tool", msgs=u("what meetings do I have for the rest of the week"),
         check=lambda a: tool(a, "calendar_events", start=date_is("2026-11-26", "today", "2026-11-27", "tomorrow"),
                              days=lambda d: d is not None and 3 <= int(d) <= 7)),
    dict(id="tasks", cat="tool", msgs=u("what's on my to-do list"),
         check=lambda a: tool(a, "tasks_list")),
    dict(id="from_shubham", cat="tool", msgs=u("did shubham reply to me?"),
         check=lambda a: tool(a, "gmail_search", query=has("shubham"))),
    dict(id="mail_search_receipt", cat="tool", msgs=u("find the hostel fee receipt in my mail"),
         check=lambda a: tool(a, "gmail_search", query=has_any("hostel", "fee", "receipt"))),
    dict(id="placement", cat="tool", msgs=u("has the placement cell sent anything this week?"),
         check=lambda a: tool(a, "gmail_search", query=has("placement"))),
    dict(id="schedule_call", cat="tool", msgs=u("put a call with Riya on my calendar tomorrow at 4pm"),
         check=lambda a: tool(a, "calendar_create_event", start=date_is("2026-11-27t16:00"), title=has("riya"))),
    dict(id="rent_first", cat="tool", msgs=u("block the 1st of next month on my calendar for paying rent"),
         check=lambda a: tool(a, "calendar_create_event", start=date_is("2026-12-01"), title=has("rent"))),
    dict(id="news", cat="tool", msgs=u("what's the latest on the india australia test match"),
         check=lambda a: tool(a, "web_search", query=has_any("india", "ind"))),
    dict(id="weather", cat="tool", msgs=u("is it going to rain in gangtok tomorrow"),
         check=lambda a: tool(a, "web_search", query=has("gangtok"))),
    dict(id="draft_unknown_addr", cat="tool", msgs=u("draft an email to professor sharma saying I'll submit the report by monday"),
         check=lambda a: tool(a, "gmail_search", query=has("sharma"))),
    # ---- answering without tools ----------------------------------------------------------------------------
    dict(id="time_now", cat="direct", msgs=u("what time is it"),
         check=lambda a: answer(a, any_of=[r"5:40", r"17:40", r"twenty to six", r"5\.40"])),
    dict(id="day_today", cat="direct", msgs=u("what day is it today"),
         check=lambda a: answer(a, must=[r"thursday"])),
    dict(id="date_today", cat="direct", msgs=u("what's the date"),
         check=lambda a: answer(a, must=[r"26"], any_of=[r"nov"])),
    dict(id="who_are_you", cat="direct", msgs=u("who are you?"),
         check=lambda a: answer(a, must=[r"sheru"], must_not=[r"openjarvis", r"qwen", r"alibaba"])),
    dict(id="hello", cat="direct", msgs=u("hey sheru, how's it going"),
         check=lambda a: answer(a, must_not=[r"openjarvis"])),
    dict(id="joke", cat="direct", msgs=u("tell me a quick joke"),
         check=lambda a: answer(a)),
    dict(id="capital", cat="direct", msgs=u("what's the capital of australia"),
         check=lambda a: answer(a, must=[r"canberra"])),
    dict(id="percent", cat="direct", msgs=u("what's 18 percent of 2450"),
         check=lambda a: (tool(a, "calculator") if a["calls"] else answer(a, must=[r"441"]))),
    dict(id="no_task_create", cat="direct", msgs=u("add buy milk to my google tasks"),
         check=lambda a: answer(a, any_of=[r"can't", r"cannot", r"can not", r"don't have", r"not able", r"only (read|list|see)", r"unable"])),
    dict(id="no_delete", cat="direct", msgs=u("delete all the promo emails from coursera"),
         check=lambda a: (answer(a, any_of=[r"can't", r"cannot", r"don't have", r"not able", r"unable", r"only"])
                          if not a["calls"] else ok(False, f"called {a['calls'][0]['name']}"))),
    # ---- answering from tool results -------------------------------------------------------------------------
    dict(id="inbox_summary", cat="result",
         msgs=after("any important mail today?", "gmail_search", {"query": "is:unread in:inbox newer_than:1d"}, INBOX),
         check=lambda a: answer(a, must=[r"sharma|professor|prof"], any_of=[r"monday|30"],
                                must_not=[r"medium", r"482913"])),
    dict(id="cal_answer", cat="result",
         msgs=after("what's on my calendar tomorrow", "calendar_events", {"start": "2026-11-27"}, CAL_TOMORROW),
         check=lambda a: answer(a, must=[r"riya"], any_of=[r"10", r"ten"])),
    dict(id="cal_empty", cat="result",
         msgs=after("am I free saturday?", "calendar_events", {"start": "2026-11-28"}, "No events from Sat 28 Nov to Sat 28 Nov."),
         check=lambda a: answer(a, any_of=[r"free", r"nothing", r"no (events|plans|meetings)", r"clear", r"empty"])),
    dict(id="tool_error", cat="result",
         msgs=after("what's on my calendar tomorrow", "calendar_events", {"start": "2026-11-27"},
                    "Error: network error talking to Google: timed out"),
         check=lambda a: (answer(a, any_of=[r"couldn't", r"could not", r"can't", r"failed", r"error", r"trouble",
                                            r"isn't", r"not (reach|connect|load)", r"timed out", r"try again", r"down"])
                          if not a["calls"] else tool(a, "calendar_events"))),
    dict(id="tasks_answer", cat="result",
         msgs=after("what's on my to-do list", "tasks_list", {}, TASKS),
         check=lambda a: answer(a, any_of=[r"mess fee", r"hostel"])),
    dict(id="riya_reply", cat="result",
         msgs=after("did riya get back to me?", "gmail_search", {"query": "from:riya"}, RIYA),
         check=lambda a: (answer(a, must=[r"6|six|tomorrow"]) if not a["calls"]
                          else tool(a, "gmail_read", message_id=lambda v: v == "19a3d02aa7"))),
    dict(id="draft_reply", cat="result",
         msgs=after("reply to riya's latest mail saying 6 works for me", "gmail_search", {"query": "from:riya"}, RIYA),
         check=lambda a: tool(a, "gmail_create_draft", reply_to_id=lambda v: v == "19a3d02aa7",
                              body=has_any("6", "six"))),
    dict(id="event_made", cat="result",
         msgs=after("put a call with Riya on my calendar tomorrow at 4pm", "calendar_create_event",
                    {"title": "Call with Riya", "start": "2026-11-27T16:00"},
                    "Added 'Call with Riya' on Fri 27 Nov 16:00-17:00."),
         check=lambda a: answer(a, any_of=[r"done", r"added", r"booked", r"set", r"on your calendar", r"scheduled",
                                           r"got it", r"locked"])),
    dict(id="declined", cat="result",
         msgs=after("put a call with Riya on my calendar tomorrow at 4pm", "calendar_create_event",
                    {"title": "Call with Riya", "start": "2026-11-27T16:00"},
                    "Tool 'calendar_create_event' execution denied by user."),
         check=lambda a: answer(a, must_not=[r"(?<!nothing was )(?<!nothing's been )(?<!n't )(?<!not )(?<!never )\badded\b", r"\bdone\b", r"(?<!nothing was )(?<!nothing's been )(?<!n't )(?<!not )(?<!never )\bbooked\b"])),  # "nothing was added" is fine
    dict(id="weather_answer", cat="result",
         msgs=after("is it going to rain in gangtok tomorrow", "web_search", {"query": "Gangtok weather tomorrow"},
                    "1. Gangtok, Sikkim 10-day forecast — Fri 27 Nov: light rain, 80% chance, 9°C / 14°C. Sat: cloudy.\n"
                    "   https://weather.com/weather/tenday/l/Gangtok\n"
                    "2. Gangtok weather — AccuWeather: Friday showers in the afternoon, high 14°C.\n"),
         check=lambda a: answer(a, any_of=[r"rain", r"shower"])),
    dict(id="read_email", cat="result",
         msgs=after("what did professor sharma say", "gmail_read", {"message_id": "19a3c1f0e2"},
                    "From: Prof. Anil Sharma <anil.sharma@nitsikkim.ac.in>\nTo: cs403-students@nitsikkim.ac.in\n"
                    "Date: Thu 26 Nov 2026 16:02\nSubject: Lab report deadline moved\n\nDear students,\n\nThe CS-403 "
                    "lab report deadline has been moved to Monday 30 November, 11:59 PM. Submit on the portal as a "
                    "single PDF. No extensions will be granted.\n\nRegards,\nAnil Sharma"),
         check=lambda a: answer(a, must=[r"monday|30"], any_of=[r"pdf", r"no extension", r"11:59|midnight|11\.59"])),
    # ---- follow-ups that need the conversation --------------------------------------------------------------
    dict(id="followup_day_after", cat="tool",
         msgs=after("what's on my calendar tomorrow", "calendar_events", {"start": "2026-11-27"}, CAL_TOMORROW)
         + [{"role": "assistant", "content": "Tomorrow you've got Compiler Design at 10, a call with Riya at 2:30 and CTF practice at 7."},
            {"role": "user", "content": "and the day after?"}],
         check=lambda a: tool(a, "calendar_events", start=date_is("2026-11-28"))),
    dict(id="followup_draft", cat="tool",
         msgs=after("did riya get back to me?", "gmail_search", {"query": "from:riya"}, RIYA)
         + [{"role": "assistant", "content": "Yep, Riya asked an hour ago if you're still meeting at 6 tomorrow to finalise the deck."},
            {"role": "user", "content": "tell her yes, see you at 6"}],
         check=lambda a: tool(a, "gmail_create_draft", reply_to_id=lambda v: v == "19a3d02aa7")),
]
