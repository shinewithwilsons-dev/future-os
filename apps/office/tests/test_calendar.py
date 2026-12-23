import os
from datetime import date, datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_office.events import (Calendar, Event, Repeat, Store, easter,  # noqa: E402
                                  uk_bank_holidays)

D = datetime


def test_repeats():
    weekly = Event("Gym", D(2026, 12, 1, 18), D(2026, 12, 1, 19), repeat=Repeat("WEEKLY", byday=["TU", "TH"], count=4))
    occ = weekly.occurrences(D(2026, 11, 1), D(2027, 2, 1))
    assert [o.start.day for o in occ] == [1, 3, 8, 10]
    monthly = Event("Rent", D(2026, 1, 31, 9), repeat=Repeat("MONTHLY"))
    days = [o.start.date() for o in monthly.occurrences(D(2026, 1, 1), D(2026, 6, 1))]
    assert days == [date(2026, 1, 31), date(2026, 3, 31), date(2026, 5, 31)]   # short months skipped
    daily = Event("Pills", D(2026, 12, 20, 8), repeat=Repeat("DAILY", interval=2, until=date(2026, 12, 28)),
                  exdates={date(2026, 12, 24)})
    assert [o.start.day for o in daily.occurrences(D(2026, 12, 1), D(2027, 1, 1))] == [20, 22, 26, 28]
    bday = Event("Birthday", D(2000, 3, 4), all_day=True, repeat=Repeat("YEARLY"))
    assert bday.occurrences(D(2026, 3, 4), D(2026, 3, 5))[0].start == D(2026, 3, 4)
    assert "Tue, Thu" in weekly.repeat.describe()


def test_ics_round_trip(tmp_path):
    cal = Calendar("Work", "#43a047")
    cal.add(Event("Team; review, \"Q4\"", D(2026, 12, 22, 10, 30), D(2026, 12, 22, 11, 45), location="Room 2",
                  notes="Bring the slides\nand coffee " + "x" * 120, repeat=Repeat("WEEKLY", 2, count=5),
                  reminder=30, exdates={date(2027, 1, 5)}))
    cal.add(Event("Holiday", D(2026, 12, 24), D(2026, 12, 27), all_day=True, reminder=None))
    cal.save(tmp_path / "work.ics")
    text = (tmp_path / "work.ics").read_bytes().decode()
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    back = Calendar.load(tmp_path / "work.ics")
    assert back.name == "Work" and back.colour == "#43a047" and len(back.events) == 2
    e, h = back.events
    assert e.title == "Team; review, \"Q4\"" and e.location == "Room 2" and e.notes.startswith("Bring the slides\nand")
    assert e.start == D(2026, 12, 22, 10, 30) and e.end == D(2026, 12, 22, 11, 45)
    assert e.repeat.interval == 2 and e.repeat.count == 5 and e.reminder == 30 and date(2027, 1, 5) in e.exdates
    assert h.all_day and h.reminder is None and h.duration == timedelta(days=3)


def test_import_foreign_ics():
    text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:abc\r\nDTSTART:20261223T090000Z\r\nDURATION:PT1H30M\r\n"
            "SUMMARY:Call with a very long title that is folded\r\n  onto two lines\r\nRRULE:FREQ=DAILY;COUNT=2\r\n"
            "BEGIN:VALARM\r\nTRIGGER:-PT1H\r\nEND:VALARM\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    cal = Calendar.from_ics(text)
    e = cal.events[0]
    assert e.title.endswith("folded onto two lines") and e.duration == timedelta(minutes=90)
    assert e.reminder == 60 and len(e.occurrences(D(2026, 12, 1), D(2027, 1, 1))) == 2


def test_bank_holidays_and_store(tmp_path):
    assert easter(2026) == date(2026, 4, 5) and easter(2027) == date(2027, 3, 28)
    hol = dict(uk_bank_holidays(2026))
    assert hol[date(2026, 12, 28)] == "Boxing Day"            # 26th is a Saturday: substitute Monday
    assert hol[date(2026, 5, 25)] == "Spring bank holiday" and hol[date(2026, 8, 31)] == "Summer bank holiday"
    assert dict(uk_bank_holidays(2027))[date(2027, 12, 27)] == "Christmas Day"
    s = Store(tmp_path / "cals")
    assert [c.name for c in s.calendars] == ["Personal", "Work"]
    ev = s.calendars[0].add(Event("Dentist", D(2026, 12, 22, 14), reminder=15))
    s.calendars[0].save()
    s2 = Store(tmp_path / "cals")
    occ = s2.between(D(2026, 12, 21), D(2026, 12, 29))
    titles = [o.event.title for o in occ]
    assert "Dentist" in titles and "Christmas Day" in titles
    assert [o.event.title for o in s2.due_reminders(D(2026, 12, 22, 13, 45), D(2026, 12, 22, 13, 40))] == ["Dentist"]
    assert s2.due_reminders(D(2026, 12, 22, 13, 50), D(2026, 12, 22, 13, 46)) == []
    assert s2.search("dent")[0].uid == ev.uid


def test_planner_window(tmp_path, monkeypatch):
    from PySide6.QtCore import QDateTime, QDate, QTime
    from PySide6.QtWidgets import QApplication
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    from future_office.planner import Planner
    w = Planner(tmp_path / "cals")
    w.testing = True
    w.show()
    w.day = date(2026, 12, 21)
    for v in ("Month", "Week", "Day", "Agenda"):
        w.set_view(v)
    dlg = w.new_event(D(2026, 12, 22, 10), False)
    dlg.title.setText("Dentist")
    dlg.location.setText("High Street")
    dlg.repeat.setCurrentIndex(3)               # every week
    dlg.repeat_end.setCurrentIndex(1)
    dlg.count.setValue(3)
    dlg.save()
    ev = w.store.calendars[0].events[0]
    assert ev.title == "Dentist" and ev.end == D(2026, 12, 22, 11) and ev.repeat.count == 3 and ev.reminder == 15
    # moving the start keeps the length
    dlg = w.edit(ev.occurrences(D(2026, 12, 1), D(2027, 2, 1))[1])
    dlg.start.setDateTime(QDateTime(QDate(2026, 12, 22), QTime(14, 0)))
    assert dlg.end.dateTime().time() == QTime(15, 0)
    dlg.cal.setCurrentIndex(1)                  # move to Work
    dlg.save()
    assert not w.store.calendars[0].events and w.store.calendars[1].events[0].start.hour == 14
    occ = ev.occurrences(D(2026, 12, 1), D(2027, 2, 1))
    w.edit(occ[1]).delete(only_this=True)        # skip one week
    assert len(ev.occurrences(D(2026, 12, 1), D(2027, 2, 1))) == 2
    # all-day event shows in the month grid
    dlg = w.new_event(D(2026, 12, 24, 9), True)
    dlg.title.setText("Family visit")
    dlg.end.setDateTime(QDateTime(QDate(2026, 12, 26), QTime(0, 0)))
    dlg.save()
    fam = w.store.calendars[0].events[0]
    assert fam.all_day and fam.start == D(2026, 12, 24) and fam.end == D(2026, 12, 27)
    w.set_view("Month")
    QApplication.processEvents()
    w.month.grab()
    titles = {o.event.title for _, o in w.month.chips}
    assert {"Dentist", "Family visit", "Christmas Day"} <= titles
    w.set_view("Week")
    w.week.grid.grab()
    w.week.header.grab()
    assert any(o.event.title == "Dentist" for _, o in w.week.grid.blocks)
    assert any(o.event.title == "Family visit" for _, o in w.week.header.chips)
    # reminders fire once
    due = w.check_reminders(D(2026, 12, 22, 13, 46))
    assert [o.event.title for o in due] == ["Dentist"] and w.check_reminders(D(2026, 12, 22, 13, 47)) == []
    # export and import
    w.export_ics(w.store.calendars[1], str(tmp_path / "work.ics"))
    other = Planner(tmp_path / "cals2")
    other.testing = True
    assert other.import_ics(str(tmp_path / "work.ics")) == 1
    assert other.import_ics(str(tmp_path / "work.ics")) == 0      # no duplicates
    w.search.setText("dentist")
    w.run_search()
    assert w.agenda.count() >= 2
    w.close()
    other.close()
