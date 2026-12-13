"""Builds an iCalendar (.ics) feed of the family calendar, so phone
calendar apps can subscribe to it (read-only, one-way).

Times are written as "floating" local times (no timezone), which calendar
apps show as-is in the phone's own timezone -- matching how the app stores them.
"""
from datetime import datetime, timedelta, timezone

RRULE_FREQ = {"daily": "DAILY", "weekly": "WEEKLY", "monthly": "MONTHLY", "yearly": "YEARLY"}


def _escape(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line):
    """RFC 5545: lines longer than 75 octets continue on the next line after a space."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, chunk = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(chunk) + len(b) > (75 if not parts else 74):
            parts.append(chunk.decode("utf-8"))
            chunk = b""
        chunk += b
    parts.append(chunk.decode("utf-8"))
    return "\r\n ".join(parts)


def _dt(value):
    return datetime.fromisoformat(value).strftime("%Y%m%dT%H%M%S")


def _d(value):
    return value.strftime("%Y%m%d")


def build_calendar(events, name="Home CRM"):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//home-crm//family calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(name)}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT15M",
        "X-PUBLISHED-TTL:PT15M",
    ]
    for e in events:
        start = datetime.fromisoformat(e["starts_at"])
        end = datetime.fromisoformat(e["ends_at"]) if e.get("ends_at") else None
        title = e["title"]
        if e.get("assigned_to_name"):
            title += f" ({e['assigned_to_name']})"

        lines += ["BEGIN:VEVENT", f"UID:event-{e['id']}@home-crm", f"DTSTAMP:{stamp}",
                  f"SUMMARY:{_escape(title)}"]
        if e.get("all_day"):
            last_day = end.date() if end and end.date() >= start.date() else start.date()
            lines += [f"DTSTART;VALUE=DATE:{_d(start.date())}",
                      f"DTEND;VALUE=DATE:{_d(last_day + timedelta(days=1))}"]  # DTEND is exclusive
        else:
            if not end or end <= start:
                end = start + timedelta(hours=1)
            lines += [f"DTSTART:{_dt(start.isoformat())}", f"DTEND:{_dt(end.isoformat())}"]

        freq = RRULE_FREQ.get(e.get("recurrence"))
        if freq:
            rule = f"RRULE:FREQ={freq}"
            if freq == "MONTHLY" and start.day == 31:
                # match the app: "the 31st" means the last day of shorter months
                rule += ";BYMONTHDAY=-1"
            if e.get("recur_until"):
                rule += f";UNTIL={e['recur_until'][:10].replace('-', '')}" + (
                    "" if e.get("all_day") else "T235959")
            lines.append(rule)

        if e.get("location"):
            lines.append(f"LOCATION:{_escape(e['location'])}")
        notes = e.get("notes") or ""
        source = "Google Calendar" if e.get("source") == "google" else f"{e['created_by_name']} in Home CRM"
        notes = (notes + "\n" if notes else "") + f"Added by {source}"
        lines.append(f"DESCRIPTION:{_escape(notes)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"
