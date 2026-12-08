import csv
import hashlib
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tbilisi")
TOPIC = os.environ.get("NTFY_TOPIC", "")

BUS = "301"
HOME_STOP = os.environ.get("HOME_STOP") or "1029"
BACK_STOP = os.environ.get("BACK_STOP") or "1466"

BUS_WINDOW_MIN = 25   # "bus is 5 min away" alert: from 70 to 25 min before class
BUS_WINDOW_MAX = 70
TRIP_GAP_MIN = 60     # a class counts as a new trip if it starts 60+ min after the previous one ends
WATCH_SECONDS = 270
POLL_SECONDS = 30


def send(title, message, tag=""):
    if not TOPIC:
        print("No topic set.")
        return
    headers = {"Title": title}
    if tag:
        headers["Tags"] = tag
    req = urllib.request.Request(
        "https://ntfy.sh/" + TOPIC,
        data=message.encode("utf-8"),
        headers=headers,
    )
    urllib.request.urlopen(req, timeout=20)
    print("Sent:", title, "-", message)


def recent(tag, since="6h"):
    # True if we already sent this alert recently (prevents duplicates).
    try:
        url = f"https://ntfy.sh/{TOPIC}/json?poll=1&since={since}"
        with urllib.request.urlopen(url, timeout=20) as r:
            for line in r.read().decode("utf-8").splitlines():
                if line.strip():
                    d = json.loads(line)
                    if d.get("event") == "message" and tag in (d.get("tags") or []):
                        return True
    except Exception as e:
        print("Could not check history:", e)
    return False


def make_tag(*parts):
    return "t" + hashlib.md5("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


def to_min(t):
    h, m = t.strip().split(":")
    return int(h) * 60 + int(m)


def load_rows():
    try:
        with open("schedule.csv", newline="", encoding="utf-8") as f:
            return [r for r in csv.DictReader(f) if (r.get("start") or "").strip()]
    except Exception as e:
        print("Could not read schedule:", e)
        return []


def is_online(r):
    return (r.get("room") or "").strip().lower() == "online"


def where(r):
    room = (r.get("room") or "").strip()
    if not room:
        return "room not specified"
    return "online" if room.lower() == "online" else "room " + room


def describe(r):
    return f"{r['start'].strip()}-{(r.get('end') or '').strip()}  {r['class'].strip()}, {where(r)}"


def get_buses(stop):
    # Returns a sorted list of LIVE arrival minutes, or None if the lookup failed.
    try:
        res = subprocess.run(["node", "arrivals.mjs", stop],
                             capture_output=True, text=True, timeout=40)
    except Exception as e:
        print("Bus lookup crashed:", e)
        return None
    if res.returncode != 0:
        print("Bus lookup failed:", res.stderr.strip()[:300])
        return None
    try:
        data = json.loads(res.stdout)
    except Exception:
        print("Bus data could not be read.")
        return None
    mins = []
    for a in data:
        if str(a.get("shortName", "")).strip() != BUS:
            continue
        m = a.get("realtimeArrivalMinutes")
        if a.get("realtime") and m is not None:
            mins.append(float(m))
    return sorted(mins)


def run_test(now, rows, todays):
    msg = "It works! Your class reminders are connected.\n"
    msg += f"Time now: {now.strftime('%A %H:%M')}\n"
    msg += f"Classes in schedule: {len(rows)}\nClasses today: {len(todays)}\n"
    for stop in (HOME_STOP, BACK_STOP):
        b = get_buses(stop)
        if b is None:
            msg += f"Stop {stop}: could not read bus data\n"
        elif not b:
            msg += f"Stop {stop}: no live bus {BUS} right now\n"
        else:
            msg += f"Stop {stop}: live bus {BUS} in " + ", ".join(str(int(x)) + " min" for x in b[:3]) + "\n"
    send("Test", msg.strip())


def watch_bus(trip, date):
    # Checks every 30 seconds and alerts once when a live bus is about 5 min away.
    tag = make_tag("busnow", date, trip["start"])
    stop_at = time.time() + WATCH_SECONDS
    while True:
        now = datetime.now(TZ)
        now_min = now.hour * 60 + now.minute + now.second / 60
        until = to_min(trip["start"]) - now_min
        if not (BUS_WINDOW_MIN <= until <= BUS_WINDOW_MAX):
            return
        if recent(tag, "3h"):
            return
        buses = get_buses(HOME_STOP)
        cand = [m for m in (buses or []) if 4 <= m <= 6]
        if cand:
            send("Leave now",
                 f"Bus {BUS} arrives in {int(round(cand[0]))} min.\n"
                 f"{trip['class'].strip()} at {trip['start'].strip()}, {where(trip)}.",
                 tag)
            return
        if time.time() + POLL_SECONDS > stop_at:
            return
        time.sleep(POLL_SECONDS)


def main():
    now = datetime.now(TZ)
    date = now.date()
    now_min = now.hour * 60 + now.minute
    today_name = now.strftime("%A")
    tomorrow_name = (now + timedelta(days=1)).strftime("%A")

    rows = load_rows()

    def for_day(name):
        return sorted([r for r in rows if (r.get("day") or "").strip().lower() == name.lower()],
                      key=lambda r: to_min(r["start"]))

    todays = for_day(today_name)
    print("Now:", now.strftime("%A %H:%M"), "| classes:", len(rows), "| today:", len(todays))

    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        run_test(now, rows, todays)
        return

    # 1) Night before, 21:00 to 21:40
    if 21 * 60 <= now_min <= 21 * 60 + 40:
        tomorrow = for_day(tomorrow_name)
        tag = make_tag("night", date)
        if tomorrow and not recent(tag):
            send("Tomorrow: " + tomorrow_name,
                 "\n".join(describe(r) for r in tomorrow), tag)

    # 2) Morning, 09:00 to 09:40
    if 9 * 60 <= now_min <= 9 * 60 + 40:
        tag = make_tag("morning", date)
        if todays and not recent(tag):
            send("Today: " + today_name,
                 "\n".join(describe(r) for r in todays), tag)

    # 3) One hour before each class (window: 45 to 65 minutes before)
    for r in todays:
        until = to_min(r["start"]) - now_min
        print("Class", r["start"], r["class"], "in", until, "min")
        if 45 <= until <= 65:
            tag = make_tag("hour", date, r["start"], r["class"])
            if not recent(tag):
                send("Class in 1 hour",
                     f"{r['class'].strip()} at {r['start'].strip()}, {where(r)}.\n"
                     f"Starts in {until} min.", tag)

    in_person = [r for r in todays if not is_online(r)]
    if not in_person:
        return

    # A "trip" is a class you travel to: the first one, or one that starts 60+ min after the previous one ends.
    trips = []
    prev_end = None
    for r in in_person:
        s = to_min(r["start"])
        if prev_end is None or s - prev_end >= TRIP_GAP_MIN:
            trips.append(r)
        prev_end = to_min(r["end"]) if (r.get("end") or "").strip() else s + 60

    # 4) Bus 301 heads-up, 29 to 38 minutes before each trip
    for trip in trips:
        until = to_min(trip["start"]) - now_min
        if 29 <= until <= 38:
            tag = make_tag("bus", date, trip["start"])
            if recent(tag):
                continue
            buses = get_buses(HOME_STOP)
            if buses:
                text = f"Bus {BUS} arrives at your stop in {int(buses[0])} min"
                if len(buses) > 1:
                    text += f" (next: {int(buses[1])} min)"
                text += f".\n{trip['class'].strip()} at {trip['start'].strip()}, {where(trip)}."
                send("Bus " + BUS, text, tag)
            elif until <= 31:
                send("Bus " + BUS,
                     f"No live bus {BUS} found right now. Check the Tbilisi app.\n"
                     f"{trip['class'].strip()} at {trip['start'].strip()}.", tag)

    # 5) Going home: bus 301 from the university stop
    last_end = max(to_min(r["end"]) for r in in_person if (r.get("end") or "").strip())
    if last_end - 10 <= now_min <= last_end + 30:
        buses = get_buses(BACK_STOP)
        cand = [m for m in (buses or []) if 2 <= m <= 7]
        if cand and not recent("homebus", "12m"):
            send("Bus home",
                 f"Bus {BUS} arrives at stop {BACK_STOP} in {int(cand[0])} min.", "homebus")

    # 6) "Bus is 5 min away" alert for the trip whose window is open now
    for trip in trips:
        until = to_min(trip["start"]) - now_min
        if BUS_WINDOW_MIN <= until <= BUS_WINDOW_MAX:
            watch_bus(trip, date)
            break


main()
