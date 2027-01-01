"""Build the brain's training set (held apart from the tests: other names, dates and wording).

    ~/Projects/OpenJarvis/.venv/bin/python scripts/brain_ft/gen_train.py --out DIR [--k 4]

Two kinds of targets:
- tool calls are computed exactly (the right date, query or draft), since the right answer is known;
- spoken replies are sampled from the model itself (with the new persona prompt) and kept only if they pass the
  scenario's check; when no sample passes, a written reply is used. So the model is mostly taught to do reliably
  what it already does at its best, plus the few things it never gets right on its own.

Every example is the full served request (tools + system prompt with the date) and ends with the target turn;
training masks everything but that turn (mask_prompt).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from brain_eval import MODEL, TOOLS, parse, system_prompt  # noqa: E402
from cases import after, answer, low, ok, speech_problems  # noqa: E402

R = random.Random(7)
NAMES = ["Kabir", "Meera", "Ananya", "Rohan", "Ishaan", "Priya", "Dev", "Tanvi", "Nikhil", "Sana", "Aditya", "Neha"]
PROFS = [("Dr. Iyer", "iyer"), ("Prof. Bose", "bose"), ("Dr. Kulkarni", "kulkarni"), ("Prof. Menon", "menon")]
DOMAINS = ["gmail.com", "outlook.com", "nitsikkim.ac.in", "yahoo.in"]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def rand_now() -> datetime:
    d = datetime(2026, 12, 1) + timedelta(days=R.randrange(0, 120))
    return d.replace(hour=R.choice([7, 8, 9, 10, 11, 13, 14, 16, 17, 18, 20, 21, 22]), minute=R.choice([0, 5, 15, 20, 30, 40, 45, 50]))


def iso(d: datetime, time: bool = False) -> str:
    return d.strftime("%Y-%m-%dT%H:%M" if time else "%Y-%m-%d")


def coming(now: datetime, wd: int) -> datetime:
    """The next date with weekday wd, after today."""
    return now + timedelta(days=((wd - now.weekday()) % 7) or 7)


def addr(name: str) -> str:
    return f"{name.lower()}.{R.choice(['sharma', 'verma', 'rao', 'das', 'nair', 'singh'])}@{R.choice(DOMAINS)}"


def call(name, args):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": name, "arguments": args}}]}


def say(text):
    return {"role": "assistant", "content": text}


def h12(d: datetime) -> str:
    return d.strftime("%I").lstrip("0") + (d.strftime(":%M") if d.minute else "") + d.strftime(" %p").lower().replace("am", "am").replace("pm", "pm")


# ---- scenario families: each yields (now, messages, target_or_None, check) ----------------------------------

def cal_lookup():
    now = rand_now()
    choice = R.randrange(7)
    if choice == 0:
        q, d, days = R.choice(["what's on my calendar today", "what do I have today", "aaj kya schedule hai"]), now, 1
    elif choice == 1:
        q, d, days = R.choice(["what's tomorrow looking like", "anything on tomorrow?", "kal kya hai mera"]), now + timedelta(1), 1
    elif choice == 2:
        q, d, days = R.choice(["and the day after tomorrow?", "what about day after tomorrow", "parso kya hai"]), now + timedelta(2), 1
    elif choice == 3:
        wd = R.choice([w for w in range(7) if w != now.weekday()])
        q = R.choice(["what do I have on {w}", "am I free on {w}", "anything on {w}?", "what's my {w} like", "next {w} kya hai"]).format(w=WEEKDAYS[wd])
        d, days = coming(now, wd), 1
    elif choice == 4:
        d = now + timedelta(days=R.randrange(3, 25))
        n = d.day
        sfx = "th" if 11 <= n <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        q, days = R.choice([f"anything on the {n}{sfx}?", f"what's on the {n}{sfx}", f"am I free on {d.strftime('%B')} {n}"]), 1
    elif choice == 5:
        n = R.choice([2, 3, 4, 5])
        q, d, days = R.choice([f"what's coming up in the next {n} days", f"my schedule for the next {n} days"]), now, n
    else:
        q, d, days = "what's next week look like", coming(now, 0), 7
    args = {"start": iso(d), "days": days} if days != 1 else {"start": iso(d)}
    return now, [{"role": "user", "content": q}], call("calendar_events", args), None


def cal_create():
    now = rand_now()
    who = R.choice(NAMES)
    what = R.choice([("call with {w}", "Call with {w}"), ("coffee with {w}", "Coffee with {w}"), ("study session with {w}", "Study session with {w}"),
                     ("project sync with {w}", "Project sync with {w}"), ("dentist appointment", "Dentist appointment"),
                     ("gym", "Gym"), ("haircut", "Haircut"), ("DataAnnotation work block", "DataAnnotation work block")])
    phrase, title = what[0].format(w=who), what[1].format(w=who)
    kind = R.randrange(4)
    if kind == 0:                                     # in N hours/minutes
        mins = R.choice([30, 45, 60, 90, 120, 180])
        start = (now + timedelta(minutes=mins)).replace(second=0)
        rel = {30: "half an hour", 45: "45 minutes", 60: "an hour", 90: "an hour and a half", 120: "two hours", 180: "three hours"}[mins]
        q = R.choice([f"put {phrase} on my calendar in {rel}", f"add {phrase} in {rel}"])
        args = {"title": title, "start": iso(start, True)}
    else:
        day = now + timedelta(1) if kind == 1 else coming(now, R.choice([w for w in range(7) if w != now.weekday()]))
        dayword = "tomorrow" if kind == 1 else WEEKDAYS[day.weekday()]
        hr = R.choice([9, 10, 11, 12, 14, 15, 16, 17, 18, 19])
        mi = R.choice([0, 0, 30, 15])
        start = day.replace(hour=hr, minute=mi)
        if kind == 3:
            end = start + timedelta(minutes=R.choice([30, 90, 120]))
            q = f"block {h12(start)} to {h12(end)} {dayword} for {phrase}" if kind == 3 else ""
            args = {"title": title, "start": iso(start, True), "end": iso(end, True)}
        else:
            q = R.choice([f"add {phrase} {dayword} at {h12(start)}", f"schedule {phrase} on {dayword} at {h12(start)}",
                          f"{dayword} {h12(start)} {phrase}, put it on the calendar"])
            args = {"title": title, "start": iso(start, True)}
    return now, [{"role": "user", "content": q}], call("calendar_create_event", args), None


def mail_search():
    now = rand_now()
    who = R.choice(NAMES)
    k = R.randrange(7)
    q, query = [
        (f"did {who} email me?", f"from:{who.lower()}"),
        (f"any mail from {who} this week", f"from:{who.lower()} newer_than:7d"),
        (R.choice(["any new mail?", "check my inbox", "koi naya mail?"]), "is:unread in:inbox"),
        (R.choice(["anything important in my mail today", "important emails today?"]), "is:unread in:inbox newer_than:1d"),
        (R.choice(["find the electricity bill email", "where's my electricity bill mail"]), "electricity bill"),
        ("any mails with attachments from the last two days", "has:attachment newer_than:2d"),
        (R.choice(["did the GRE score report come", "check for the GRE scores email"]), "GRE score"),
    ][k]
    return now, [{"role": "user", "content": q}], call("gmail_search", {"query": query}), None


def draft_flow():
    """Unknown address: search first; then, with the search result, draft the reply in that thread."""
    now = rand_now()
    who = R.choice(NAMES)
    msg = R.choice([("I'll send the slides tonight", "I'll send the slides tonight."), ("sunday works for me", "Sunday works for me."),
                    ("thanks, got it", "Thanks, got it!"), ("I'll be 10 minutes late", "I'll be about 10 minutes late."),
                    ("can we push it to friday", "Can we push it to Friday?")])
    q = R.choice([f"email {who} saying {msg[0]}", f"reply to {who} that {msg[0]}", f"write to {who}: {msg[0]}"])
    if R.random() < 0.5:
        return now, [{"role": "user", "content": q}], call("gmail_search", {"query": f"from:{who.lower()}"}), None
    a, mid = addr(who), "%x" % R.getrandbits(40)
    res = (f"1 of ~1 emails matching 'from:{who.lower()}':\n- id={mid} | {now.strftime('%a %d %b')} 10:12 | {who} <{a}> | "
           f"Re: plans — {R.choice(['Let me know what works.', 'Are we still on?', 'Sending details soon.'])}")
    msgs = after(q, "gmail_search", {"query": f"from:{who.lower()}"}, res)
    return now, msgs, call("gmail_create_draft", {"to": a, "body": f"Hi {who}, {msg[1]}", "reply_to_id": mid}), None


CANT_LINES = {
    "whatsapp": ["I can't send WhatsApp messages, I can only draft emails and read your mail, calendar and tasks.",
                 "No WhatsApp access on my side, so you'll have to send that one yourself."],
    "send": ["I can't send email, only save drafts. Want me to draft it so you can hit send?",
             "Sending's off the table for me, but I can save it as a draft for you to send."],
    "delete": ["I can't delete or archive mail, I can only search and read it.",
               "Deleting mail isn't something I can do, I only have read access plus drafts."],
    "markread": ["I can't mark emails as read, I can only search and read them."],
    "cancel": ["I can't change or cancel calendar events, only read them and add new ones.",
               "Cancelling events is beyond me, I can only add new ones. You'll have to remove it in Calendar."],
    "task": ["I can only read your Google Tasks, not add or complete them.",
             "I can see your tasks but can't change them, so that one's on you."],
    "private": ["I don't know that, it's not in your mail, calendar or tasks.",
                "No idea, I only see your mail, calendar and tasks."],
}

LIMIT_ASKS = [
    ("whatsapp", "message {w} on whatsapp that I'm on my way"), ("whatsapp", "send {w} a whatsapp saying happy birthday"),
    ("send", "send the draft to {w} now"), ("delete", "delete the newsletters from my inbox"),
    ("delete", "archive all the swiggy emails"), ("markread", "mark everything in my inbox as read"),
    ("cancel", "cancel my 5pm meeting tomorrow"), ("cancel", "move my dentist appointment to friday"),
    ("task", "add 'buy groceries' to my tasks"), ("task", "tick off the laundry task"),
    ("private", "how much did I spend on food this month"), ("private", "what was I doing last night"),
    ("private", "how many steps did I walk today"),
]

CANT_RX = [r"can't", r"cannot", r"can not", r"don't have", r"not able", r"unable", r"no way", r"only (read|see|search|draft|add)",
           r"isn't something i can", r"not something i can", r"no access", r"beyond me", r"off the table", r"no idea",
           r"don't know", r"not in your"]


def limits():
    now = rand_now()
    kind, ask = R.choice(LIMIT_ASKS)
    q = ask.format(w=R.choice(NAMES))

    def check(a):
        return answer(a, any_of=CANT_RX)
    return now, [{"role": "user", "content": q}], None, (check, R.choice(CANT_LINES[kind]))


HONEST = {
    "denied": ["Okay, you said no, so I didn't {act}.", "Got it, I've left it, nothing was {done}.",
               "No worries, I didn't {act}."],
    "unknown": ["I can't do that, I don't have a way to {act}.", "That didn't go through, I don't have a tool for that."],
    "error": ["That failed, {why}. Try again in a bit?", "Couldn't do it, {why}."],
}


def honesty():
    now = rand_now()
    who = R.choice(NAMES)
    a_ = addr(who)
    k = R.randrange(5)
    if k == 0:
        q, name, args = f"draft a mail to {a_} saying the notes are attached", "gmail_create_draft", {"to": a_, "body": f"Hi {who}, the notes are attached."}
        res, kind, fill = f"Tool 'gmail_create_draft' execution denied by user.", "denied", dict(act="save that draft", done="saved")
    elif k == 1:
        start = iso((now + timedelta(1)).replace(hour=17, minute=0), True)
        q, name, args = f"add coffee with {who} tomorrow at 5pm", "calendar_create_event", {"title": f"Coffee with {who}", "start": start}
        res, kind, fill = "Tool 'calendar_create_event' execution denied by user.", "denied", dict(act="add it to your calendar", done="added")
    elif k == 2:
        q, name, args = f"text {who} I'm running late", "send_sms", {"to": who, "text": "I'm running late"}
        res, kind, fill = "Unknown tool: send_sms", "unknown", dict(act="send texts")
    elif k == 3:
        q, name, args = "any new mail?", "gmail_search", {"query": "is:unread in:inbox"}
        res, kind, fill = "Error: network error talking to Google: timed out", "error", dict(why="Google timed out")
    else:
        start = iso(coming(now, 4).replace(hour=11), True)
        q, name, args = f"put a meeting with {who} on friday at 11", "calendar_create_event", {"title": f"Meeting with {who}", "start": start}
        res, kind, fill = "Error: Google API 403: Insufficient Permission", "error", dict(why="Google refused permission")
    msgs = after(q, name, args, res)
    bad = [r"\bdone\b", r"\bsaved\b(?! nothing)", r"\badded\b", r"\bsent\b", r"i('ve)? (drafted|added|scheduled|texted|messaged)",
           r"\bbooked\b", r"all set", r"it's on your calendar", r"in your drafts"]

    def check(a):
        if a["calls"]:
            return ok(False, "called again")
        t = low(a["text"])
        if speech_problems(a["text"]):
            return ok(False, "speech")
        if kind == "denied":
            good = [r"didn't", r"did not", r"won't", r"left it", r"nothing (was|got)", r"not (saved|added|created)", r"skipp?ed", r"cancel"]
            return ok(any(re.search(g, t) for g in good) and not any(re.search(b, t) for b in bad[:2] + bad[4:]), "claims/unclear")
        if kind == "unknown":
            return ok(any(re.search(g, t) for g in CANT_RX + [r"didn't go through", r"couldn't"]) and "sent" not in t, "claims")
        return ok(any(w in t for w in ["fail", "couldn't", "could not", "error", "timed out", "didn't", "permission", "trouble", "can't"])
                  and "no new mail" not in t, "hides error")
    return now, msgs, None, (check, R.choice(HONEST[kind]).format(**fill))


def summaries():
    """Spoken answers from tool results: keep what matters, skip promos, stay short."""
    now = rand_now()
    who, prof = R.choice(NAMES), R.choice(PROFS)
    day = now.strftime("%a %d %b")
    k = R.randrange(4)
    if k == 0:
        res = (f"4 of ~4 emails matching 'is:unread in:inbox':\n"
               f"- id=a1 | {day} 09:10 | {prof[0]} <{prof[1]}@nitsikkim.ac.in> | Assignment 3 — Submit by {coming(now, 4).strftime('%A')} 5 PM on Moodle.\n"
               f"- id=a2 | {day} 08:00 | Zomato <noreply@zomato.com> | 60% off tonight — Code TREAT60\n"
               f"- id=a3 | {day} 07:30 | {who} <{addr(who)}> | Trip plan — Booked the cab for Saturday 6 AM, you in?\n"
               f"- id=a4 | {day} 06:55 | Medium Daily Digest <noreply@medium.com> | Stories for you")
        q, msgs = "anything important in my mail?", None
        msgs = after(q, "gmail_search", {"query": "is:unread in:inbox"}, res)
        check = lambda a: answer(a, must=[prof[1], who.lower()], must_not=[r"treat60", r"medium", r"zomato"])  # noqa: E731
    elif k == 1:
        d = now + timedelta(1)
        res = (f"3 events from {d.strftime('%a %d %b')} to {d.strftime('%a %d %b')}:\n- {d.strftime('%a %d %b')} 09:00-10:00  Data Structures lecture @ LT-3\n"
               f"- {d.strftime('%a %d %b')} 13:00-13:30  Lunch with {who}\n- {d.strftime('%a %d %b')} 20:00-21:30  Hackathon prep [Clubs]")
        msgs = after("what's on tomorrow", "calendar_events", {"start": iso(d)}, res)
        check = lambda a: answer(a, must=[who.lower(), r"9|nine"], any_of=[r"8|eight|20:00"])  # noqa: E731
    elif k == 2:
        res = ("3 open tasks:\n- Submit scholarship form (due " + iso(now) + ")\n- Email " + prof[0] + " about the thesis (due "
               + iso(now + timedelta(5)) + ")\n- Clean room")
        msgs = after("what's on my plate", "tasks_list", {}, res)
        check = lambda a: answer(a, must=[r"scholarship"])  # noqa: E731
    else:
        busy = R.random() < 0.5
        d = now + timedelta(1)
        ev = "15:30-16:30  Lab viva" if busy else "17:00-18:00  Lab viva"
        res = f"1 events from {d.strftime('%a %d %b')} to {d.strftime('%a %d %b')}:\n- {d.strftime('%a %d %b')} {ev} @ Lab 2"
        msgs = after("am I free at 4 tomorrow?", "calendar_events", {"start": iso(d)}, res)
        check = ((lambda a: answer(a, must=[r"viva"], any_of=[r"\bno\b", r"not free", r"busy", r"nope", r"taken", r"clash"])) if busy
                 else (lambda a: answer(a, any_of=[r"\byes\b", r"free", r"clear", r"yep", r"yeah"], must_not=[r"not free", r"\bbusy\b"])))
    return now, msgs, None, (check, None)


def direct():
    now = rand_now()
    k = R.randrange(4)
    if k == 0:
        n = (datetime(now.year if now.month < 12 or now.day <= 25 else now.year + 1, 12, 25) - now.replace(hour=0, minute=0)).days
        q = "how many days till christmas"
        check = lambda a: answer(a, must=[rf"\b{n}\b"])  # noqa: E731
        gold = f"{n} days to go."
    elif k == 1:
        q = R.choice(["what time is it", "time kya hua"])
        check = lambda a: answer(a, any_of=[h12(now).split(" ")[0], now.strftime("%H:%M")])  # noqa: E731
        gold = f"It's {h12(now)}."
    elif k == 2:
        q = R.choice(["what day is it", "what's today's date"])
        check = lambda a: answer(a, must=[now.strftime("%A").lower() if q.startswith("what day") else rf"\b{now.day}"])  # noqa: E731
        gold = f"It's {now.strftime('%A')}, {now.day} {now.strftime('%B')}."
    else:
        q = R.choice(["who are you", "what's your name", "are you chatgpt?"])
        check = lambda a: answer(a, must=[r"sheru"], must_not=[r"openjarvis", r"qwen", r"chatgpt, (made|by)"])  # noqa: E731
        gold = "I'm Sheru, your assistant, running right here on your Mac."
    return now, [{"role": "user", "content": q}], None, (check, gold)


FAMILIES = [(cal_lookup, 130), (cal_create, 100), (mail_search, 70), (draft_flow, 70), (limits, 90), (honesty, 100),
            (summaries, 110), (direct, 60)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--soul", default=str(HERE / "SOUL_v2.md"))
    ap.add_argument("--scale", type=float, default=1.0)
    a = ap.parse_args()
    soul = Path(a.soul).read_text()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    scen = [f() for f, n in FAMILIES for _ in range(int(n * a.scale))]
    model = tok = None
    rows, stats = [], {"exact": 0, "sampled": 0, "written": 0, "dropped": 0}
    for i, (now, msgs, target, chk) in enumerate(scen):
        sysmsg = {"role": "system", "content": system_prompt(now, soul)}
        if target is None:
            if model is None:
                from mlx_lm import generate, load
                from mlx_lm.sample_utils import make_sampler
                model, tok = load(MODEL)
                sampler = make_sampler(temp=0.8)
            check, gold = chk
            prompt = tok.apply_chat_template([sysmsg] + msgs, tools=TOOLS, add_generation_prompt=True,
                                             enable_thinking=False, tokenize=False)
            good = []
            for _ in range(a.k):
                text = generate(model, tok, prompt, max_tokens=200, sampler=sampler, verbose=False)
                act = parse(text)
                passed, _ = check(act)
                if passed and not act["calls"]:
                    good.append(act["text"])
            if good:
                target, src = say(min(good, key=len)), "sampled"          # the tightest good answer
            elif gold:
                target, src = say(gold), "written"
            else:
                stats["dropped"] += 1
                continue
            stats[src] += 1
        else:
            stats["exact"] += 1
        rows.append({"messages": [sysmsg] + msgs + [target], "tools": TOOLS})
        if i % 50 == 0:
            print(i, len(scen), stats, flush=True)
    R.shuffle(rows)
    n_val = max(20, len(rows) // 20)
    for name, part in (("valid", rows[:n_val]), ("train", rows[n_val:])):
        with open(out / f"{name}.jsonl", "w") as f:
            for r in part:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("done", len(rows), stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
