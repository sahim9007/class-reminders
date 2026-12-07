import csv
import os
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tbilisi")
TOPIC = os.environ.get("NTFY_TOPIC", "")


def send(title, message):
    if not TOPIC:
        print("No topic set, cannot send.")
        return
    req = urllib.request.Request(
        "https://ntfy.sh/" + TOPIC,
        data=message.encode("utf-8"),
        headers={"Title": title},
    )
    urllib.request.urlopen(req, timeout=20)
    print("Sent:", title, "-", message)


def to_minutes(t):
    h, m = t.strip().split(":")
    return int(h) * 60 + int(m)


def get_bus_info():
    # Placeholder. Live bus times will be added here later.
    return None


def main():
    now = datetime.now(TZ)

    # Manual test button in GitHub
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        send("Test", "It works! Your reminder system is connected.")
        return

    today = now.strftime("%A")
    now_min = now.hour * 60 + now.minute

    with open("schedule.csv", newline="", encoding="utf-8") as f:
        classes = [r for r in csv.DictReader(f) if r["day"].strip() == today]
    classes.sort(key=lambda r: to_minutes(r["start"]))

    prev_end = None
    for c in classes:
        start = to_minutes(c["start"])
        until = start - now_min
        back_to_back = prev_end is not None and start - prev_end <= 20
        prev_end = to_minutes(c["end"])

        room = c["room"].strip()
        online = room.lower() == "online"
        where = "online" if online else "room " + room
        name = c["class"].strip()

        if back_to_back or online:
            # Short reminder, about 10 minutes before
            if 5 < until <= 15:
                send("Next class", f"{name} at {c['start']}, {where}. Starts in {until} min.")
        else:
            # Full reminder, about 35 minutes before
            if 30 < until <= 40:
                msg = f"{name} at {c['start']}, {where}. Starts in {until} min."
                bus = get_bus_info()
                if bus:
                    msg += " " + bus
                send("Class reminder", msg)


main()
