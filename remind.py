import csv
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tbilisi")
TOPIC = os.environ.get("NTFY_TOPIC", "")

# ----- SETTINGS: you can change these numbers -----
BUS = "301"
HOME_STOP = "1029"   # outside your home
UNI_STOP = "1386"    # where you get off (for information)
BACK_STOP = "1466"   # where you catch the bus home
RIDE_MIN = 25        # minutes on the bus, stop 1029 to 1386. CHECK THIS!
WALK_MIN = 7         # walk from stop 1386 to the classroom
EARLY_MIN = 5        # ideal: be in class this many minutes early
LATE_OK_MIN = 5      # acceptable: up to this many minutes late
RUN_SECONDS = 200    # how long one run keeps watching
POLL_SECONDS = 30    # how often it checks the buses
# --------------------------------------------------


def send(title, message, tags=""):
    if not TOPIC:
        print("No topic set, cannot send.")
        return
    headers = {"Title": title}
    if tags:
        headers["Tags"] = tags
    req = urllib.request.Request(
        "https://ntfy.sh/" + TOPIC,
        data=message.encode("utf-8"),
        headers=headers,
    )
    urllib.request.urlopen(req, timeout=20)
    print("Sent:", title, "-", message)


def recently_sent(tag, minutes=12):
    # Looks at your own recent messages so we never send the same alert twice.
    try:
        url = f"https://ntfy.sh/{TOPIC}/json?poll=1&since={minutes}m"
        with urllib.request.urlopen(url, timeout=20) as r:
            for line in r.read().decode("utf-8").splitlines():
                if not line.strip():
                    continue
                data = json.loads(line)
                if data.get("event") == "message" and tag in (data.get("tags") or []):
                    return True
    except Exception as e:
        print("Could not check history:", e)
    return False


def to_minutes(t):
    h, m = t.strip().split(":")
    return int(h) * 60 + int(m)


def hhmm(m):
    m = int(round(m))
    return f"{m // 60:02d}:{m % 60:02d}"


def get_buses(stop, debug=False):
    try:
        r = subprocess.run(
            ["node", "arrivals.mjs", stop],
            capture_output=True, text=True, timeout=40,
        )
    except Exception as e:
        print("Bus lookup crashed:", e)
        return None
    if debug:
        print("RAW stop", stop, ":", r.stdout[:1500], r.stderr[:500])
    if r.returncode != 0:
        print("Bus lookup failed:", r.stderr.strip()[:300])
        return None
    try:
        data = json.loads(r.stdout)
    except Exception:
        print("Bus data could not be read.")
        return None
    buses = []
    for a in data:
        if str(a.get("shortName", "")).strip() != BUS:
            continue
        m = a.get("realtimeArrivalMinutes")
        if m is None:
            m = a.get("scheduledArrivalMinutes")
        if m is None:
            continue
        buses.append({"min": float(m), "live": bool(a.get("realtime"))})
    buses.sort(key=lambda b: b["min"])
    return buses


def run_test():
    lines = []
    for stop in (HOME_STOP, BACK_STOP):
        b = get_buses(stop, debug=True)
        if b is None:
            lines.append(f"Stop {stop}: could not read bus data")
        elif not b:
            lines.append(f"Stop {stop}: no bus {BUS} listed right now")
        else:
            parts = []
            for x in b[:3]:
                parts.append(f"{int(x['min'])} min" + ("" if x["live"] else " (timetable)"))
            lines.append(f"Stop {stop}: bus {BUS} in " + ", ".join(parts))
    send("Test", "It works! Reminder system connected.\n" + "\n".join(lines))


def morning_step(job, now_min):
    S, D = job["start"], job["latest"]
    name, room = job["name"], job["room"]
    limit = S + LATE_OK_MIN
    ideal = S - EARLY_MIN - WALK_MIN - RIDE_MIN

    if not recently_sent("headsup", 90):
        send("Class today",
             f"{name} at {hhmm(S)}, room {room}. I will alert you when bus {BUS} "
             f"is 5 min away. Best bus: around {hhmm(ideal)}. Latest: around {hhmm(D)}.",
             "headsup")

    buses = get_buses(HOME_STOP)
    if buses is None:
        if not recently_sent("busfail", 60):
            send("Bus data problem",
                 f"Could not read live bus data. For {name} at {hhmm(S)}, "
                 f"try to be on the bus at home between {hhmm(ideal)} and {hhmm(D)}.",
                 "busfail")
        return

    candidates = [b for b in buses if 2 <= b["min"] <= 6]
    if not candidates or recently_sent("morningbus", 12):
        return
    c = candidates[0]
    reach = now_min + c["min"] + RIDE_MIN + WALK_MIN
    live_note = "" if c["live"] else " (timetable time, not live)"

    if reach <= limit:
        send("Leave now",
             f"Bus {BUS} arrives in {int(c['min'])} min{live_note}. {name} at {hhmm(S)}, "
             f"room {room}. You should be in class around {hhmm(reach)}.",
             "morningbus")
    else:
        late = int(reach - S)
        send("You may be late",
             f"Bus {BUS} arrives in {int(c['min'])} min{live_note}, but you would reach "
             f"{name} about {late} min after it starts. Go anyway!",
             "morningbus")


def home_step(job, now_min):
    buses = get_buses(BACK_STOP)
    if buses is None:
        return
    candidates = [b for b in buses if 2 <= b["min"] <= 6]
    if not candidates or recently_sent("homebus", 12):
        return
    c = candidates[0]
    live_note = "" if c["live"] else " (timetable time, not live)"
    send("Bus home",
         f"Bus {BUS} arrives at stop {BACK_STOP} in {int(c['min'])} min{live_note}. Time to go home.",
         "homebus")


def watch(job):
    stop_at = time.time() + RUN_SECONDS
    while True:
        now = datetime.now(TZ)
        now_min = now.hour * 60 + now.minute + now.second / 60
        if now_min > job["to"]:
            break
        if job["kind"] == "morning":
            morning_step(job, now_min)
        else:
            home_step(job, now_min)
        if time.time() + POLL_SECONDS > stop_at:
            break
        time.sleep(POLL_SECONDS)


def main():
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        run_test()
        return

    now = datetime.now(TZ)
    today = now.strftime("%A")
    now_min = now.hour * 60 + now.minute

    with open("schedule.csv", newline="", encoding="utf-8") as f:
        classes = [r for r in csv.DictReader(f) if r["day"].strip() == today]
    classes.sort(key=lambda r: to_minutes(r["start"]))
    if not classes:
        return

    # Short reminders for every class except the first of the day
    prev_end = None
    for i, c in enumerate(classes):
        start = to_minutes(c["start"])
        until = start - now_min
        back_to_back = prev_end is not None and start - prev_end <= 20
        prev_end = to_minutes(c["end"])
        if i == 0:
            continue
        room = c["room"].strip()
        online = room.lower() == "online"
        where = "online" if online else "room " + room
        name = c["class"].strip()
        if back_to_back or online:
            if 5 < until <= 15:
                send("Next class", f"{name} at {c['start']}, {where}. Starts in {until} min.")
        elif 30 < until <= 40:
            send("Class reminder", f"{name} at {c['start']}, {where}. Starts in {until} min.")

    # Bus watching jobs
    jobs = []
    first = classes[0]
    if first["room"].strip().lower() != "online":
        S = to_minutes(first["start"])
        ideal = S - EARLY_MIN - WALK_MIN - RIDE_MIN
        D = S + LATE_OK_MIN - WALK_MIN - RIDE_MIN
        jobs.append({"kind": "morning", "from": ideal - 15, "to": D + 10, "start": S,
                     "latest": D, "name": first["class"].strip(), "room": first["room"].strip()})
    last = classes[-1]
    if last["room"].strip().lower() != "online":
        E = to_minutes(last["end"])
        jobs.append({"kind": "home", "from": E - 10, "to": E + 30})

    for job in jobs:
        if job["from"] <= now_min <= job["to"]:
            watch(job)


main()
