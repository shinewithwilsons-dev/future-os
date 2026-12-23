"""Future Calendar's engine: calendars of events stored as standard iCalendar (.ics) files.

Each calendar is one .ics file in ~/.local/share/future-office/calendars/ with
X-WR-CALNAME and X-FUTURE-COLOUR. Events support all-day, repeats (RRULE with FREQ
DAILY/WEEKLY/MONTHLY/YEARLY, INTERVAL, COUNT, UNTIL, BYDAY for weekly), EXDATE,
a reminder (VALARM TRIGGER), location and notes. UK bank holidays are computed.
"""
from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
FREQS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
COLOURS = ["#1e88e5", "#43a047", "#e53935", "#8e24aa", "#fb8c00", "#00897b", "#6d4c41", "#3949ab"]


def data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "future-office" / "calendars"


# ----- iCalendar text helpers -----
def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _unesc(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), s)


def _fold(line: str) -> str:
    out, b = [], line.encode()
    while len(b) > 75:
        cut = 75 if not out else 74
        while cut and (b[cut] & 0xC0) == 0x80:      # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode())
        b = b[cut:]
    out.append(b.decode())
    return "\r\n ".join(out)


def _unfold(text: str) -> list[str]:
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _parse_dt(value: str, params: dict) -> tuple[datetime, bool]:
    """Returns (local naive datetime, all_day)."""
    v = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
        return datetime.strptime(v[:8], "%Y%m%d"), True
    utc = v.endswith("Z")
    dt = datetime.strptime(v.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if utc:
        dt = dt.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    return dt, False


def _fmt_dt(dt: datetime, all_day: bool) -> str:
    return dt.strftime("%Y%m%d") if all_day else dt.strftime("%Y%m%dT%H%M%S")


def _parse_line(line: str) -> tuple[str, dict, str]:
    m = re.match(r'^([^:;]+)((?:;[^:;=]+=(?:"[^"]*"|[^:;]*))*):(.*)$', line)
    if not m:
        return "", {}, ""
    params = {}
    for p in re.findall(r';([^=;]+)=("[^"]*"|[^;:]*)', m.group(2)):
        params[p[0].upper()] = p[1].strip('"')
    return m.group(1).upper(), params, m.group(3)


@dataclass
class Repeat:
    freq: str = "WEEKLY"
    interval: int = 1
    count: int | None = None
    until: date | None = None
    byday: list[str] = field(default_factory=list)

    def to_rrule(self) -> str:
        parts = [f"FREQ={self.freq}"]
        if self.interval > 1:
            parts.append(f"INTERVAL={self.interval}")
        if self.byday:
            parts.append("BYDAY=" + ",".join(self.byday))
        if self.count:
            parts.append(f"COUNT={self.count}")
        elif self.until:
            parts.append(f"UNTIL={self.until.strftime('%Y%m%d')}")
        return ";".join(parts)

    @classmethod
    def from_rrule(cls, text: str) -> "Repeat | None":
        kv = dict(p.split("=", 1) for p in text.split(";") if "=" in p)
        freq = kv.get("FREQ", "").upper()
        if freq not in FREQS:
            return None
        r = cls(freq, max(1, int(kv.get("INTERVAL", "1") or 1)))
        if kv.get("COUNT", "").isdigit():
            r.count = int(kv["COUNT"])
        if kv.get("UNTIL"):
            r.until = datetime.strptime(kv["UNTIL"][:8], "%Y%m%d").date()
        if kv.get("BYDAY"):
            r.byday = [d[-2:] for d in kv["BYDAY"].split(",") if d[-2:] in DAYS]
        return r

    def describe(self) -> str:
        unit = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}[self.freq]
        s = f"Every {unit}" if self.interval == 1 else f"Every {self.interval} {unit}s"
        if self.byday and self.freq == "WEEKLY":
            names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            s += " on " + ", ".join(names[DAYS.index(d)] for d in self.byday)
        if self.count:
            s += f", {self.count} times"
        elif self.until:
            s += f", until {self.until.strftime('%d %b %Y')}"
        return s


@dataclass
class Event:
    title: str = "New event"
    start: datetime = field(default_factory=lambda: datetime.now().replace(minute=0, second=0, microsecond=0))
    end: datetime | None = None
    all_day: bool = False
    location: str = ""
    notes: str = ""
    repeat: Repeat | None = None
    reminder: int | None = 15          # minutes before; None = no reminder
    exdates: set[date] = field(default_factory=set)
    uid: str = field(default_factory=lambda: secrets.token_hex(8) + "@future-os")
    calendar: "Calendar | None" = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.end is None:
            self.end = self.start + (timedelta(days=1) if self.all_day else timedelta(hours=1))

    @property
    def duration(self) -> timedelta:
        return max(self.end - self.start, timedelta(0))

    def occurrences(self, a: datetime, b: datetime) -> list["Occurrence"]:
        """Every occurrence overlapping [a, b)."""
        out = []
        for s in self._starts(b):
            e = s + self.duration
            if s.date() in self.exdates:
                continue
            if e > a or (e == s and s >= a):
                if s < b:
                    out.append(Occurrence(self, s, e))
        return out

    def _starts(self, before: datetime):
        r = self.repeat
        s0 = self.start
        if not r:
            yield s0
            return
        n = 0
        limit = datetime.combine(r.until, time(23, 59, 59)) if r.until else None
        if r.freq == "WEEKLY" and r.byday:
            week0 = s0 - timedelta(days=s0.weekday())
            k = 0
            while True:
                wk = week0 + timedelta(weeks=k * r.interval)
                for d in sorted(DAYS.index(x) for x in r.byday):
                    s = wk + timedelta(days=d)
                    if s < s0:
                        continue
                    if s >= before or (limit and s > limit) or (r.count and n >= r.count):
                        return
                    n += 1
                    yield s
                k += 1
                if k > 5000:
                    return
        i = 0
        while i < 20000:
            if r.freq == "DAILY":
                s = s0 + timedelta(days=i * r.interval)
            elif r.freq == "WEEKLY":
                s = s0 + timedelta(weeks=i * r.interval)
            elif r.freq == "MONTHLY":
                m = s0.month - 1 + i * r.interval
                y, m = s0.year + m // 12, m % 12 + 1
                try:
                    s = s0.replace(year=y, month=m)
                except ValueError:          # 31st in a short month: skip, like most calendars
                    i += 1
                    continue
            else:
                try:
                    s = s0.replace(year=s0.year + i * r.interval)
                except ValueError:          # 29 Feb
                    i += 1
                    continue
            if s >= before or (limit and s > limit) or (r.count and n >= r.count):
                return
            n += 1
            i += 1
            yield s

    # ----- iCalendar -----
    def to_ics(self) -> list[str]:
        L = ["BEGIN:VEVENT", f"UID:{self.uid}",
             f"DTSTAMP:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"]
        if self.all_day:
            L += [f"DTSTART;VALUE=DATE:{_fmt_dt(self.start, True)}", f"DTEND;VALUE=DATE:{_fmt_dt(self.end, True)}"]
        else:
            L += [f"DTSTART:{_fmt_dt(self.start, False)}", f"DTEND:{_fmt_dt(self.end, False)}"]
        L.append(f"SUMMARY:{_esc(self.title)}")
        if self.location:
            L.append(f"LOCATION:{_esc(self.location)}")
        if self.notes:
            L.append(f"DESCRIPTION:{_esc(self.notes)}")
        if self.repeat:
            L.append(f"RRULE:{self.repeat.to_rrule()}")
        for d in sorted(self.exdates):
            L.append(f"EXDATE;VALUE=DATE:{d.strftime('%Y%m%d')}")
        if self.reminder is not None:
            L += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(self.title)}",
                  f"TRIGGER:-PT{self.reminder}M", "END:VALARM"]
        L.append("END:VEVENT")
        return L


@dataclass
class Occurrence:
    event: Event
    start: datetime
    end: datetime

    @property
    def all_day(self) -> bool:
        return self.event.all_day

    @property
    def colour(self) -> str:
        return self.event.calendar.colour if self.event.calendar else COLOURS[0]


@dataclass
class Calendar:
    name: str = "Personal"
    colour: str = COLOURS[0]
    events: list[Event] = field(default_factory=list)
    path: Path | None = None
    visible: bool = True
    read_only: bool = False

    def add(self, ev: Event) -> Event:
        ev.calendar = self
        self.events.append(ev)
        return ev

    def remove(self, ev: Event) -> None:
        self.events.remove(ev)

    def to_ics(self) -> str:
        L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Future OS//Future Calendar//EN",
             f"X-WR-CALNAME:{_esc(self.name)}", f"X-FUTURE-COLOUR:{self.colour}"]
        for e in self.events:
            L += e.to_ics()
        L.append("END:VCALENDAR")
        return "\r\n".join(_fold(x) for x in L) + "\r\n"

    def save(self, path: Path | None = None) -> None:
        path = Path(path or self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(self.to_ics(), encoding="utf-8")
        tmp.replace(path)
        self.path = path

    @classmethod
    def from_ics(cls, text: str, name: str = "Imported") -> "Calendar":
        cal = cls(name)
        ev: Event | None = None
        in_alarm = False
        for line in _unfold(text):
            key, params, value = _parse_line(line)
            if key == "BEGIN" and value.upper() == "VEVENT":
                ev = Event.__new__(Event)
                ev.__dict__.update(title="", start=None, end=None, all_day=False, location="", notes="",
                                   repeat=None, reminder=None, exdates=set(), uid="", calendar=None)
            elif key == "END" and value.upper() == "VEVENT" and ev is not None:
                if ev.start is not None:
                    if not ev.uid:
                        ev.uid = secrets.token_hex(8) + "@future-os"
                    if ev.end is None or ev.end < ev.start:
                        ev.end = ev.start + (timedelta(days=1) if ev.all_day else timedelta(hours=1))
                    cal.add(ev)
                ev = None
            elif key == "BEGIN" and value.upper() == "VALARM":
                in_alarm = True
            elif key == "END" and value.upper() == "VALARM":
                in_alarm = False
            elif ev is None:
                if key == "X-WR-CALNAME":
                    cal.name = _unesc(value)
                elif key == "X-FUTURE-COLOUR" and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                    cal.colour = value
            elif in_alarm:
                if key == "TRIGGER":
                    m = re.fullmatch(r"-P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?", value.strip())
                    if m:
                        d, h, mi = (int(x or 0) for x in m.groups())
                        ev.reminder = d * 1440 + h * 60 + mi
            elif key == "SUMMARY":
                ev.title = _unesc(value)
            elif key == "LOCATION":
                ev.location = _unesc(value)
            elif key == "DESCRIPTION":
                ev.notes = _unesc(value)
            elif key == "UID":
                ev.uid = value.strip()
            elif key in ("DTSTART", "DTEND"):
                try:
                    dt, allday = _parse_dt(value, params)
                except ValueError:
                    continue
                if key == "DTSTART":
                    ev.start, ev.all_day = dt, allday
                else:
                    ev.end = dt
            elif key == "DURATION" and ev.start:
                m = re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", value.strip())
                if m:
                    w, d, h, mi = (int(x or 0) for x in m.groups())
                    ev.end = ev.start + timedelta(weeks=w, days=d, hours=h, minutes=mi)
            elif key == "RRULE":
                ev.repeat = Repeat.from_rrule(value)
            elif key == "EXDATE":
                for v in value.split(","):
                    try:
                        ev.exdates.add(_parse_dt(v, params)[0].date())
                    except ValueError:
                        pass
        return cal

    @classmethod
    def load(cls, path: Path) -> "Calendar":
        cal = cls.from_ics(Path(path).read_text(encoding="utf-8", errors="replace"), Path(path).stem)
        cal.path = Path(path)
        return cal


# ----- UK bank holidays (England and Wales) -----
def easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def uk_bank_holidays(year: int) -> list[tuple[date, str]]:
    def first_monday(m):
        d = date(year, m, 1)
        return d + timedelta(days=(7 - d.weekday()) % 7)

    def last_monday(m):
        d = date(year + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
        return d - timedelta(days=d.weekday())

    out = []
    ny = date(year, 1, 1)
    out.append((ny + timedelta(days={5: 2, 6: 1}.get(ny.weekday(), 0)), "New Year's Day"))
    e = easter(year)
    out += [(e - timedelta(days=2), "Good Friday"), (e + timedelta(days=1), "Easter Monday"),
            (first_monday(5), "Early May bank holiday"), (last_monday(5), "Spring bank holiday"),
            (last_monday(8), "Summer bank holiday")]
    xmas, boxing = date(year, 12, 25), date(year, 12, 26)
    if xmas.weekday() == 5:
        xmas, boxing = xmas + timedelta(days=2), boxing + timedelta(days=2)
    elif xmas.weekday() == 6:
        xmas, boxing = xmas + timedelta(days=2), boxing
    elif xmas.weekday() == 4:
        boxing = boxing + timedelta(days=2)
    out += [(xmas, "Christmas Day"), (boxing, "Boxing Day")]
    return sorted(out)


def holiday_calendar(years) -> Calendar:
    cal = Calendar("UK bank holidays", "#00897b", read_only=True)
    for y in years:
        for d, name in uk_bank_holidays(y):
            st = datetime.combine(d, time())
            cal.add(Event(name, st, st + timedelta(days=1), True, reminder=None, uid=f"ukbh-{d.isoformat()}"))
    return cal


class Store:
    """All calendars on disk, plus the computed bank holidays."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder or data_dir())
        self.calendars: list[Calendar] = []
        self.load()

    def load(self) -> None:
        self.calendars = []
        if self.folder.is_dir():
            for p in sorted(self.folder.glob("*.ics")):
                try:
                    self.calendars.append(Calendar.load(p))
                except OSError:
                    pass
        if not self.calendars:
            self.new_calendar("Personal", COLOURS[0])
            self.new_calendar("Work", COLOURS[1])
        y = date.today().year
        self.holidays = holiday_calendar(range(y - 1, y + 3))

    def new_calendar(self, name: str, colour: str | None = None) -> Calendar:
        cal = Calendar(name, colour or COLOURS[len(self.calendars) % len(COLOURS)])
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "calendar"
        path, n = self.folder / f"{slug}.ics", 1
        while path.exists():
            n += 1
            path = self.folder / f"{slug}-{n}.ics"
        cal.save(path)
        self.calendars.append(cal)
        return cal

    def delete_calendar(self, cal: Calendar) -> None:
        self.calendars.remove(cal)
        if cal.path and cal.path.exists():
            cal.path.unlink()

    def all(self, include_hidden: bool = False) -> list[Calendar]:
        cals = self.calendars + [self.holidays]
        return cals if include_hidden else [c for c in cals if c.visible]

    def between(self, a: datetime, b: datetime) -> list[Occurrence]:
        occ = [o for c in self.all() for e in c.events for o in e.occurrences(a, b)]
        return sorted(occ, key=lambda o: (o.start.date(), not o.all_day, o.start, o.event.title))

    def search(self, text: str) -> list[Event]:
        t = text.lower().strip()
        return [e for c in self.all(True) for e in c.events
                if t and (t in e.title.lower() or t in e.location.lower() or t in e.notes.lower())]

    def due_reminders(self, now: datetime, since: datetime) -> list[Occurrence]:
        """Occurrences whose reminder time falls in (since, now]."""
        out = []
        for c in self.calendars:
            for e in c.events:
                if e.reminder is None:
                    continue
                lead = timedelta(minutes=e.reminder)
                for o in e.occurrences(since, now + lead + timedelta(seconds=1)):
                    when = o.start - lead
                    if since < when <= now:
                        out.append(o)
        return out
