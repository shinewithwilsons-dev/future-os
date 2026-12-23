"""Future Calendar: month, week, day and agenda views over standard .ics calendars."""
from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QDate, QDateTime, QPoint, QRectF, QSettings, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCalendarWidget, QCheckBox, QColorDialog, QComboBox, QDateEdit,
                               QDateTimeEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                               QSpinBox, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .events import Calendar, Event, Occurrence, Repeat, Store

ACCENT = "#1e88e5"
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOUR_H = 48


def qdt(d: datetime) -> QDateTime:
    return QDateTime(QDate(d.year, d.month, d.day), QTime(d.hour, d.minute))


def pydt(q: QDateTime) -> datetime:
    d, t = q.date(), q.time()
    return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute())


def swatch(colour: str, size: int = 12) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(colour))
    p.setPen(Qt.NoPen)
    p.drawEllipse(0, 0, size, size)
    p.end()
    return QIcon(pm)


def tint(colour: str, amount: float = 0.22) -> QColor:
    c = QColor(colour)
    return QColor(*(round(255 + (v - 255) * amount) for v in (c.red(), c.green(), c.blue())))


def fmt_time(d: datetime) -> str:
    return d.strftime("%H:%M")


# ---------------------------------------------------------------- event dialog
REPEATS = [("Does not repeat", None), ("Every day", ("DAILY", 1, [])),
           ("Every weekday (Mon-Fri)", ("WEEKLY", 1, ["MO", "TU", "WE", "TH", "FR"])),
           ("Every week", ("WEEKLY", 1, [])), ("Every 2 weeks", ("WEEKLY", 2, [])),
           ("Every month", ("MONTHLY", 1, [])), ("Every year", ("YEARLY", 1, []))]
REMINDERS = [("No reminder", None), ("At the start", 0), ("5 minutes before", 5), ("15 minutes before", 15),
             ("30 minutes before", 30), ("1 hour before", 60), ("1 day before", 1440), ("1 week before", 10080)]


class EventDialog(QDialog):
    def __init__(self, parent, store: Store, ev: Event | None = None, start: datetime | None = None,
                 all_day: bool = False, occurrence: Occurrence | None = None) -> None:
        super().__init__(parent)
        self.store, self.ev, self.occurrence = store, ev, occurrence
        self.result_action = None
        self.setWindowTitle("Edit event" if ev else "New event")
        self.setMinimumWidth(460)
        f = QFormLayout(self)
        self.title = QLineEdit(ev.title if ev else "")
        self.title.setPlaceholderText("Add a title")
        self.title.setStyleSheet("font-size:16px; padding:4px;")
        f.addRow(self.title)
        self.cal = QComboBox()
        for c in store.calendars:
            self.cal.addItem(swatch(c.colour), c.name, c)
        if ev and ev.calendar in store.calendars:
            self.cal.setCurrentIndex(store.calendars.index(ev.calendar))
        f.addRow("Calendar", self.cal)
        self.all_day = QCheckBox("All day")
        self.all_day.setChecked(ev.all_day if ev else all_day)
        f.addRow("", self.all_day)
        s = ev.start if ev else (start or datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        e = ev.end if ev else s + (timedelta(days=1) if self.all_day.isChecked() else timedelta(hours=1))
        if self.all_day.isChecked():
            e = e - timedelta(days=1)          # show the last day, not the exclusive end
        self.start = QDateTimeEdit(qdt(s))
        self.end = QDateTimeEdit(qdt(e))
        for w in (self.start, self.end):
            w.setCalendarPopup(True)
        self.start.dateTimeChanged.connect(self.start_moved)
        self._last_start = s
        f.addRow("Starts", self.start)
        f.addRow("Ends", self.end)
        self.all_day.toggled.connect(self.sync_all_day)
        self.sync_all_day(self.all_day.isChecked())
        self.repeat = QComboBox()
        for name, _ in REPEATS:
            self.repeat.addItem(name)
        self.repeat_end = QComboBox()
        self.repeat_end.addItems(["Forever", "After a number of times", "Until a date"])
        self.count = QSpinBox(minimum=1, maximum=999, value=10)
        self.until = QDateEdit(QDate.currentDate().addMonths(3), calendarPopup=True)
        rr = QHBoxLayout()
        rr.addWidget(self.repeat_end)
        rr.addWidget(self.count)
        rr.addWidget(self.until)
        f.addRow("Repeat", self.repeat)
        f.addRow("", rr)
        if ev and ev.repeat:
            r = ev.repeat
            idx = next((i for i, (_, v) in enumerate(REPEATS) if v and v[0] == r.freq and v[1] == r.interval
                        and sorted(v[2]) == sorted(r.byday)), None)
            if idx is None:
                self.repeat.addItem(r.describe())
                self._extra = (r.freq, r.interval, r.byday)
                idx = self.repeat.count() - 1
            self.repeat.setCurrentIndex(idx)
            if r.count:
                self.repeat_end.setCurrentIndex(1)
                self.count.setValue(r.count)
            elif r.until:
                self.repeat_end.setCurrentIndex(2)
                self.until.setDate(QDate(r.until.year, r.until.month, r.until.day))
        self.repeat.currentIndexChanged.connect(self.sync_repeat)
        self.repeat_end.currentIndexChanged.connect(self.sync_repeat)
        self.sync_repeat()
        self.reminder = QComboBox()
        for name, _ in REMINDERS:
            self.reminder.addItem(name)
        cur = ev.reminder if ev else 15
        idx = next((i for i, (_, v) in enumerate(REMINDERS) if v == cur), None)
        if idx is None:
            self.reminder.addItem(f"{cur} minutes before")
            idx = self.reminder.count() - 1
            self._extra_rem = cur
        self.reminder.setCurrentIndex(idx)
        f.addRow("Reminder", self.reminder)
        self.location = QLineEdit(ev.location if ev else "")
        self.location.setPlaceholderText("Add a place")
        f.addRow("Where", self.location)
        self.notes = QPlainTextEdit(ev.notes if ev else "")
        self.notes.setPlaceholderText("Notes")
        self.notes.setFixedHeight(90)
        f.addRow("Notes", self.notes)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        if ev:
            d = bb.addButton("Delete", QDialogButtonBox.DestructiveRole)
            d.clicked.connect(self.delete)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.title.setFocus()

    def sync_all_day(self, on: bool) -> None:
        fmt = "ddd d MMM yyyy" if on else "ddd d MMM yyyy  HH:mm"
        for w in (self.start, self.end):
            w.setDisplayFormat(fmt)

    def start_moved(self, q: QDateTime) -> None:
        new = pydt(q)
        delta = new - self._last_start
        self._last_start = new
        self.end.setDateTime(qdt(pydt(self.end.dateTime()) + delta))

    def sync_repeat(self) -> None:
        on = self.repeat.currentIndex() > 0
        self.repeat_end.setVisible(on)
        self.count.setVisible(on and self.repeat_end.currentIndex() == 1)
        self.until.setVisible(on and self.repeat_end.currentIndex() == 2)

    def build_repeat(self) -> Repeat | None:
        i = self.repeat.currentIndex()
        if i == 0:
            return None
        spec = REPEATS[i][1] if i < len(REPEATS) else self._extra
        r = Repeat(spec[0], spec[1], byday=list(spec[2]))
        if self.repeat_end.currentIndex() == 1:
            r.count = self.count.value()
        elif self.repeat_end.currentIndex() == 2:
            u = self.until.date()
            r.until = date(u.year(), u.month(), u.day())
        return r

    def save(self) -> None:
        s, e = pydt(self.start.dateTime()), pydt(self.end.dateTime())
        all_day = self.all_day.isChecked()
        if all_day:
            s = datetime.combine(s.date(), time())
            e = datetime.combine(e.date(), time()) + timedelta(days=1)
        if e < s:
            QMessageBox.warning(self, "Future Calendar", "The event ends before it starts.")
            return
        i = self.reminder.currentIndex()
        rem = REMINDERS[i][1] if i < len(REMINDERS) else self._extra_rem
        cal = self.cal.currentData()
        ev = self.ev or Event()
        old_cal = ev.calendar
        ev.title = self.title.text().strip() or "(No title)"
        ev.start, ev.end, ev.all_day = s, e, all_day
        ev.repeat, ev.reminder = self.build_repeat(), rem
        ev.location, ev.notes = self.location.text().strip(), self.notes.toPlainText().strip()
        if old_cal is not cal:
            if old_cal:
                old_cal.remove(ev)
                old_cal.save()
            cal.add(ev)
        cal.save()
        self.result_action = "saved"
        self.accept()

    def delete(self, only_this: bool | None = None) -> None:
        ev = self.ev
        if ev.repeat and self.occurrence:
            if only_this is None:
                box = QMessageBox(QMessageBox.Question, "Delete repeating event",
                                  f"Delete just {self.occurrence.start:%a %d %b}, or every \u201c{ev.title}\u201d?", parent=self)
                one = box.addButton("Just this one", QMessageBox.AcceptRole)
                box.addButton("All of them", QMessageBox.DestructiveRole)
                box.addButton(QMessageBox.Cancel)
                box.exec()
                if box.clickedButton() is None or box.standardButton(box.clickedButton()) == QMessageBox.Cancel:
                    return
                only_this = box.clickedButton() is one
            if only_this:
                ev.exdates.add(self.occurrence.start.date())
                ev.calendar.save()
                self.result_action = "deleted"
                self.accept()
                return
        cal = ev.calendar
        cal.remove(ev)
        cal.save()
        self.result_action = "deleted"
        self.accept()


# ---------------------------------------------------------------- views
class MonthView(QWidget):
    open_event = Signal(object)
    new_event = Signal(object, bool)
    pick_day = Signal(object)

    def __init__(self, win: "Planner") -> None:
        super().__init__()
        self.win = win
        self.setMouseTracking(True)
        self.chips: list[tuple[QRectF, Occurrence]] = []
        self.more: list[tuple[QRectF, date]] = []

    def grid_start(self) -> date:
        first = self.win.day.replace(day=1)
        return first - timedelta(days=first.weekday())

    def cell(self, i: int, j: int) -> QRectF:
        w, h = self.width() / 7, (self.height() - 28) / 6
        return QRectF(j * w, 28 + i * h, w, h)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(_look.col("white")))
        start = self.grid_start()
        occ = self.win.store.between(datetime.combine(start, time()), datetime.combine(start + timedelta(days=42), time()))
        by_day: dict[date, list[Occurrence]] = {}
        for o in occ:
            d = o.start.date()
            last = (o.end - timedelta(seconds=1)).date() if o.end > o.start else d
            while d <= last:
                by_day.setdefault(d, []).append(o)
                d += timedelta(days=1)
        self.chips, self.more = [], []
        f = QFont(self.font())
        f.setPointSizeF(9)
        p.setPen(QColor(_look.col("#666", True)))
        w = self.width() / 7
        for j, name in enumerate(WEEKDAYS):
            p.drawText(QRectF(j * w, 0, w, 28), Qt.AlignCenter, name.upper())
        today = date.today()
        for i in range(6):
            for j in range(7):
                d = start + timedelta(days=i * 7 + j)
                r = self.cell(i, j)
                if d.month != self.win.day.month:
                    p.fillRect(r, QColor(_look.col("#f7f8fa")))
                if d == self.win.day:
                    p.fillRect(r, QColor(_look.col("#eef5fd")))
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(_look.col("#e3e6ea")), 1))
                p.drawRect(r)
                num = QRectF(r.left() + 6, r.top() + 4, 26, 22)
                if d == today:
                    p.setBrush(QColor(ACCENT))
                    p.setPen(Qt.NoPen)
                    p.drawEllipse(num.adjusted(0, -1, 0, 1).center(), 12, 12)
                    p.setPen(QColor(_look.col("white", True)))
                else:
                    p.setPen(QColor(_look.col("#222" if d.month == self.win.day.month else "#aaa", True)))
                bf = QFont(self.font())
                bf.setBold(d == today)
                p.setFont(bf)
                p.drawText(num, Qt.AlignCenter, str(d.day))
                p.setFont(f)
                items = by_day.get(d, [])
                room = int((r.height() - 30) // 19)
                for k, o in enumerate(items):
                    if k >= room - (1 if len(items) > room else 0):
                        mr = QRectF(r.left() + 4, r.top() + 28 + k * 19, r.width() - 8, 17)
                        p.setPen(QColor(_look.col("#555", True)))
                        p.drawText(mr, Qt.AlignVCenter | Qt.AlignLeft, f"  +{len(items) - k} more")
                        self.more.append((mr, d))
                        break
                    cr = QRectF(r.left() + 4, r.top() + 28 + k * 19, r.width() - 8, 17)
                    col = QColor(o.colour)
                    if o.all_day or o.start.date() != o.end.date():
                        p.setBrush(col)
                        p.setPen(Qt.NoPen)
                        p.drawRoundedRect(cr, 4, 4)
                        p.setPen(QColor(_look.col("white", True)))
                        text = o.event.title
                    else:
                        p.setBrush(col)
                        p.setPen(Qt.NoPen)
                        p.drawEllipse(QRectF(cr.left() + 3, cr.center().y() - 3.5, 7, 7))
                        p.setPen(QColor(_look.col("#222", True)))
                        text = f"{fmt_time(o.start)} {o.event.title}"
                    p.drawText(cr.adjusted(12 if not (o.all_day or o.start.date() != o.end.date()) else 6, 0, -4, 0),
                               Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(text, Qt.ElideRight, int(cr.width() - 16)))
                    self.chips.append((cr, o))
        p.end()

    def day_at(self, pos) -> date | None:
        if pos.y() < 28:
            return None
        j = int(pos.x() // (self.width() / 7))
        i = int((pos.y() - 28) // ((self.height() - 28) / 6))
        if 0 <= i < 6 and 0 <= j < 7:
            return self.grid_start() + timedelta(days=i * 7 + j)
        return None

    def mousePressEvent(self, e) -> None:
        pos = e.position()
        for r, o in self.chips:
            if r.contains(pos):
                self.open_event.emit(o)
                return
        for r, d in self.more:
            if r.contains(pos):
                self.win.day = d
                self.win.set_view("Day")
                return
        d = self.day_at(pos)
        if d:
            self.pick_day.emit(d)

    def mouseDoubleClickEvent(self, e) -> None:
        d = self.day_at(e.position())
        if d and not any(r.contains(e.position()) for r, _ in self.chips):
            self.new_event.emit(datetime.combine(d, time(9)), True)


class TimeGrid(QWidget):
    """Hour grid for 1 or 7 days, with an all-day strip painted by the parent's header."""
    open_event = Signal(object)
    new_event = Signal(object, bool)

    def __init__(self, win: "Planner") -> None:
        super().__init__()
        self.win = win
        self.setMinimumHeight(24 * HOUR_H)
        self.blocks: list[tuple[QRectF, Occurrence]] = []
        self.days: list[date] = []

    def col_w(self) -> float:
        return (self.width() - 56) / max(1, len(self.days))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(_look.col("white")))
        cw = self.col_w()
        for h in range(24):
            y = h * HOUR_H
            p.setPen(QPen(QColor(_look.col("#e3e6ea")), 1))
            p.drawLine(56, y, self.width(), y)
            p.setPen(QPen(QColor(_look.col("#f1f3f5")), 1, Qt.DashLine))
            p.drawLine(56, y + HOUR_H // 2, self.width(), y + HOUR_H // 2)
            p.setPen(QColor(_look.col("#888", True)))
            if h:
                p.drawText(QRectF(0, y - 8, 50, 16), Qt.AlignRight | Qt.AlignVCenter, f"{h:02d}:00")
        today = date.today()
        for k, d in enumerate(self.days):
            x = 56 + k * cw
            if d == today:
                p.fillRect(QRectF(x, 0, cw, self.height()), QColor(_look.col("#f5f9fe")))
            p.setPen(QPen(QColor(_look.col("#e3e6ea")), 1))
            p.drawLine(int(x), 0, int(x), self.height())
        self.blocks = []
        if not self.days:
            return
        a = datetime.combine(self.days[0], time())
        b = datetime.combine(self.days[-1] + timedelta(days=1), time())
        occ = [o for o in self.win.store.between(a, b) if not o.all_day]
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        p.setFont(f)
        for k, d in enumerate(self.days):
            day0 = datetime.combine(d, time())
            todays = []
            for o in occ:
                s, e = max(o.start, day0), min(o.end, day0 + timedelta(days=1))
                if e > s or (o.start == o.end and day0 <= o.start < day0 + timedelta(days=1)):
                    todays.append((s, max(e, s + timedelta(minutes=20)), o))
            # side-by-side columns for overlaps
            todays.sort(key=lambda t: (t[0], -(t[1] - t[0]).total_seconds()))
            cols: list[datetime] = []
            placed = []
            for s, e, o in todays:
                for ci, end in enumerate(cols):
                    if end <= s:
                        cols[ci] = e
                        placed.append((s, e, o, ci))
                        break
                else:
                    cols.append(e)
                    placed.append((s, e, o, len(cols) - 1))
            n = max(1, len(cols))
            for s, e, o, ci in placed:
                x = 56 + k * cw + 2 + ci * (cw - 6) / n
                y1 = (s - day0).total_seconds() / 3600 * HOUR_H
                y2 = (e - day0).total_seconds() / 3600 * HOUR_H
                r = QRectF(x, y1 + 1, (cw - 6) / n - 2, max(18, y2 - y1 - 2))
                col = QColor(o.colour)
                p.setBrush(tint(o.colour))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(r, 5, 5)
                p.setBrush(col)
                p.drawRoundedRect(QRectF(r.left(), r.top(), 4, r.height()), 2, 2)
                p.setPen(col.darker(160))
                bold = QFont(f)
                bold.setBold(True)
                p.setFont(bold)
                p.drawText(r.adjusted(8, 3, -3, 0), Qt.AlignLeft | Qt.AlignTop,
                           p.fontMetrics().elidedText(o.event.title, Qt.ElideRight, int(r.width() - 10)))
                p.setFont(f)
                if r.height() > 32:
                    sub = f"{fmt_time(o.start)} - {fmt_time(o.end)}" + (f"  {o.event.location}" if o.event.location else "")
                    p.drawText(r.adjusted(8, 18, -3, 0), Qt.AlignLeft | Qt.AlignTop,
                               p.fontMetrics().elidedText(sub, Qt.ElideRight, int(r.width() - 10)))
                self.blocks.append((r, o))
        now = datetime.now()
        if now.date() in self.days:
            k = self.days.index(now.date())
            y = (now.hour + now.minute / 60) * HOUR_H
            p.setPen(QPen(QColor(_look.col("#e53935")), 2))
            p.drawLine(int(56 + k * cw), int(y), int(56 + (k + 1) * cw), int(y))
            p.setBrush(QColor("#e53935"))
            p.drawEllipse(QPoint(int(56 + k * cw), int(y)), 4, 4)
        p.end()

    def time_at(self, pos) -> datetime | None:
        if pos.x() < 56:
            return None
        k = int((pos.x() - 56) // self.col_w())
        if not 0 <= k < len(self.days):
            return None
        minutes = int(pos.y() / HOUR_H * 60) // 30 * 30
        return datetime.combine(self.days[k], time()) + timedelta(minutes=minutes)

    def mousePressEvent(self, e) -> None:
        for r, o in self.blocks:
            if r.contains(e.position()):
                self.open_event.emit(o)
                return

    def mouseDoubleClickEvent(self, e) -> None:
        if any(r.contains(e.position()) for r, _ in self.blocks):
            return
        t = self.time_at(e.position())
        if t:
            self.new_event.emit(t, False)


class DayHeader(QWidget):
    """Day names and the all-day events above the time grid."""
    open_event = Signal(object)

    def __init__(self, grid: TimeGrid) -> None:
        super().__init__()
        self.grid = grid
        self.chips: list[tuple[QRectF, Occurrence]] = []

    def all_day(self) -> list[Occurrence]:
        d = self.grid.days
        if not d:
            return []
        return [o for o in self.grid.win.store.between(datetime.combine(d[0], time()),
                                                        datetime.combine(d[-1] + timedelta(days=1), time()))
                if o.all_day or o.end - o.start >= timedelta(hours=24)]

    def sizeHint(self) -> QSize:
        rows = 0
        for d in self.grid.days:
            rows = max(rows, sum(1 for o in self.all_day() if o.start.date() <= d < max(o.end.date(), o.start.date() + timedelta(days=1))))
        return QSize(100, 52 + rows * 20 + 6)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(_look.col("white")))
        days = self.grid.days
        cw = self.grid.col_w()
        today = date.today()
        for k, d in enumerate(days):
            x = 56 + k * cw
            p.setPen(QColor(ACCENT if d == today else "#666"))
            f = QFont(self.font())
            f.setPointSizeF(9)
            p.setFont(f)
            p.drawText(QRectF(x, 4, cw, 16), Qt.AlignCenter, WEEKDAYS[d.weekday()].upper())
            f.setPointSizeF(16)
            f.setBold(d == today)
            p.setFont(f)
            p.drawText(QRectF(x, 18, cw, 28), Qt.AlignCenter, str(d.day))
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        p.setFont(f)
        self.chips = []
        rows: dict[date, int] = {}
        for o in self.all_day():
            first = max(o.start.date(), days[0])
            last = min(max(o.end.date() - timedelta(days=1), o.start.date()), days[-1])
            k0, k1 = days.index(first), days.index(last)
            row = max(rows.get(days[k], 0) for k in range(k0, k1 + 1))
            for k in range(k0, k1 + 1):
                rows[days[k]] = row + 1
            r = QRectF(56 + k0 * cw + 2, 50 + row * 20, (k1 - k0 + 1) * cw - 4, 18)
            p.setBrush(QColor(o.colour))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QColor(_look.col("white", True)))
            p.drawText(r.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(o.event.title, Qt.ElideRight, int(r.width() - 10)))
            self.chips.append((r, o))
        p.setPen(QPen(QColor(_look.col("#e3e6ea")), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        p.end()

    def mousePressEvent(self, e) -> None:
        for r, o in self.chips:
            if r.contains(e.position()):
                self.open_event.emit(o)
                return


class WeekView(QWidget):
    def __init__(self, win: "Planner") -> None:
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.grid = TimeGrid(win)
        self.header = DayHeader(self.grid)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.grid)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        v.addWidget(self.header)
        v.addWidget(self.scroll, 1)

    def show_days(self, days: list[date]) -> None:
        self.grid.days = days
        self.header.setFixedHeight(self.header.sizeHint().height())
        self.header.setContentsMargins(0, 0, self.scroll.verticalScrollBar().sizeHint().width(), 0)
        self.grid.update()
        self.header.update()

    def scroll_to_morning(self) -> None:
        self.scroll.verticalScrollBar().setValue(7 * HOUR_H)


# ---------------------------------------------------------------- main window
class Planner(QMainWindow):
    def __init__(self, folder: Path | None = None) -> None:
        super().__init__()
        self.settings = QSettings("Future OS", "Future Calendar")
        self.store = Store(folder)
        hidden = set(self.settings.value("hidden", []) or [])
        for c in self.store.all(True):
            c.visible = c.name not in hidden
        self.day = date.today()
        self.view = self.settings.value("view", "Week")
        self.notified: list[str] = []
        self.last_check = datetime.now()
        self.build()
        self.set_view(self.view)
        self.timer = QTimer(self, interval=30_000)
        self.timer.timeout.connect(lambda: self.check_reminders())
        self.timer.start()
        self.resize(1280, 800)

    def build(self) -> None:
        self.setWindowTitle("Future Calendar")
        self.setStyleSheet(f"""
            QMainWindow {{ background:white; }}
            #head {{ background:{ACCENT}; }}
            #head QLabel {{ color:white; }}
            #head QToolButton, #head QPushButton {{ color:white; background:transparent; border:1px solid rgba(255,255,255,0.45);
                border-radius:6px; padding:5px 12px; font-weight:600; }}
            #head QToolButton:hover, #head QPushButton:hover {{ background:rgba(255,255,255,0.15); }}
            #head QPushButton:checked {{ background:white; color:{ACCENT}; }}
            #new {{ background:white !important; color:{ACCENT} !important; }}
            #side {{ background:#f4f7fb; }}
            #side QListWidget {{ background:transparent; border:none; }}
            #side QListWidget::item {{ padding:3px; }}
            #side QListWidget::indicator {{ width:13px; height:13px; border-radius:3px; }}
            #side QListWidget::indicator:unchecked {{ border:1px solid #9aa7b5; background:white; }}
            #side QListWidget::indicator:checked {{ border:1px solid {ACCENT}; background:{ACCENT}; }}
            #side QLabel {{ color:#5b6b7e; font-size:11px; font-weight:bold; }}
            QCalendarWidget QWidget#qt_calendar_navigationbar {{ background:#f4f7fb; }}
            QCalendarWidget QToolButton {{ color:#222; font-weight:600; }}
            QCalendarWidget QAbstractItemView {{ selection-background-color:{ACCENT}; background:#f4f7fb; }}
        """)
        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QFrame(objectName="head")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 8, 14, 8)
        logo = QLabel()
        logo.setFixedSize(30, 30)
        logo.setPixmap(self.logo_pixmap())
        name = QLabel("Future Calendar")
        name.setStyleSheet("font-size:17px; font-weight:600;")
        hl.addWidget(logo)
        hl.addWidget(name)
        hl.addSpacing(18)
        today = QToolButton(text="Today")
        today.clicked.connect(self.go_today)
        prev = QToolButton(text="\u2039")
        nxt = QToolButton(text="\u203a")
        prev.clicked.connect(lambda: self.step(-1))
        nxt.clicked.connect(lambda: self.step(1))
        self.period = QLabel()
        self.period.setStyleSheet("font-size:17px;")
        for w in (today, prev, nxt):
            hl.addWidget(w)
        hl.addSpacing(10)
        hl.addWidget(self.period)
        hl.addStretch()
        self.view_buttons = {}
        for name_ in ("Day", "Week", "Month", "Agenda"):
            b = QPushButton(name_, checkable=True)
            b.clicked.connect(lambda _=False, n=name_: self.set_view(n))
            hl.addWidget(b)
            self.view_buttons[name_] = b
        hl.addSpacing(10)
        self.search = QLineEdit(placeholderText="Search events")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(200)
        self.search.setStyleSheet("QLineEdit { background:white; border:none; border-radius:14px; padding:5px 12px; }")
        self.search.returnPressed.connect(self.run_search)
        hl.addWidget(self.search)
        new = QPushButton("+ New event", objectName="new")
        new.setStyleSheet(f"QPushButton {{ background:white; color:{ACCENT}; border:none; }}")
        new.clicked.connect(lambda: self.new_event(None, False))
        hl.addWidget(new)
        v.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(0)
        side = QFrame(objectName="side")
        side.setFixedWidth(260)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 10, 10, 10)
        self.mini = QCalendarWidget()
        self.mini.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.mini.setFirstDayOfWeek(Qt.Monday)
        self.mini.setGridVisible(False)
        self.mini.clicked.connect(lambda q: self.go(date(q.year(), q.month(), q.day())))
        sl.addWidget(self.mini)
        sl.addSpacing(10)
        sl.addWidget(QLabel("MY CALENDARS"))
        self.cal_list = QListWidget()
        self.cal_list.itemChanged.connect(self.toggle_calendar)
        self.cal_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cal_list.customContextMenuRequested.connect(self.calendar_menu)
        sl.addWidget(self.cal_list, 1)
        for text, slot in (("+  Add calendar", self.add_calendar), ("Import .ics file\u2026", self.import_ics),
                           ("Export a calendar\u2026", self.export_ics)):
            b = QToolButton(text=text)
            b.setStyleSheet(f"QToolButton {{ color:{ACCENT}; font-weight:600; border:none; padding:4px; }}")
            b.clicked.connect(slot)
            sl.addWidget(b)
        self.upnext = QLabel()
        self.upnext.setWordWrap(True)
        self.upnext.setStyleSheet("color:#33475b; font-size:12px; font-weight:normal; background:white;"
                                  " border-radius:8px; padding:8px;")
        sl.addWidget(self.upnext)
        body.addWidget(side)
        self.stack = QStackedWidget()
        self.month = MonthView(self)
        self.week = WeekView(self)
        self.agenda = QListWidget()
        self.agenda.setStyleSheet("QListWidget { border:none; font-size:13px; } QListWidget::item { padding:6px 14px; }")
        self.agenda.itemActivated.connect(lambda it: it.data(Qt.UserRole) and self.edit(it.data(Qt.UserRole)))
        self.agenda.itemClicked.connect(lambda it: it.data(Qt.UserRole) and self.edit(it.data(Qt.UserRole)))
        for w in (self.month, self.week, self.agenda):
            self.stack.addWidget(w)
        self.month.open_event.connect(self.edit)
        self.month.new_event.connect(self.new_event)
        self.month.pick_day.connect(self.pick_day)
        self.week.grid.open_event.connect(self.edit)
        self.week.grid.new_event.connect(self.new_event)
        self.week.header.open_event.connect(self.edit)
        body.addWidget(self.stack, 1)
        v.addLayout(body, 1)
        self.setCentralWidget(root)
        self.fill_calendars()
        for key, slot in (("Ctrl+N", lambda: self.new_event(None, False)), ("T", self.go_today),
                          ("Left", lambda: self.step(-1)), ("Right", lambda: self.step(1)),
                          ("D", lambda: self.set_view("Day")), ("W", lambda: self.set_view("Week")),
                          ("M", lambda: self.set_view("Month")), ("A", lambda: self.set_view("Agenda")),
                          ("Ctrl+F", lambda: self.search.setFocus())):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(slot)
            self.addAction(a)

    def logo_pixmap(self) -> QPixmap:
        pm = QPixmap(30, 30)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("white"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(1, 3, 28, 26, 5, 5)
        p.setBrush(QColor("#e53935"))
        p.drawRoundedRect(1, 3, 28, 8, 4, 4)
        p.setPen(QColor(ACCENT))
        f = QFont()
        f.setBold(True)
        f.setPointSize(10)
        p.setFont(f)
        p.drawText(QRectF(1, 11, 28, 18), Qt.AlignCenter, str(date.today().day))
        p.end()
        return pm

    # ----- calendars -----
    def fill_calendars(self) -> None:
        self.cal_list.blockSignals(True)
        self.cal_list.clear()
        for c in self.store.all(True):
            it = QListWidgetItem(swatch(c.colour, 14), c.name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if c.visible else Qt.Unchecked)
            it.setData(Qt.UserRole, c)
            self.cal_list.addItem(it)
        self.cal_list.blockSignals(False)

    def toggle_calendar(self, it: QListWidgetItem) -> None:
        c: Calendar = it.data(Qt.UserRole)
        c.visible = it.checkState() == Qt.Checked
        self.settings.setValue("hidden", [x.name for x in self.store.all(True) if not x.visible])
        self.refresh()

    def calendar_menu(self, pos) -> None:
        it = self.cal_list.itemAt(pos)
        if not it:
            return
        c: Calendar = it.data(Qt.UserRole)
        if c.read_only:
            return
        m = QMenu(self)
        m.addAction("Rename\u2026", lambda: self.rename_calendar(c))
        m.addAction("Colour\u2026", lambda: self.recolour(c))
        m.addAction("Delete calendar\u2026", lambda: self.delete_calendar(c))
        m.exec(self.cal_list.mapToGlobal(pos))

    def add_calendar(self) -> None:
        name, ok = QInputDialog.getText(self, "Add calendar", "Name:")
        if ok and name.strip():
            self.store.new_calendar(name.strip())
            self.fill_calendars()

    def rename_calendar(self, c: Calendar) -> None:
        name, ok = QInputDialog.getText(self, "Rename calendar", "Name:", text=c.name)
        if ok and name.strip():
            c.name = name.strip()
            c.save()
            self.fill_calendars()

    def recolour(self, c: Calendar) -> None:
        col = QColorDialog.getColor(QColor(c.colour), self)
        if col.isValid():
            c.colour = col.name()
            c.save()
            self.fill_calendars()
            self.refresh()

    def delete_calendar(self, c: Calendar) -> None:
        if len(self.store.calendars) <= 1:
            QMessageBox.information(self, "Future Calendar", "You need at least one calendar.")
            return
        if QMessageBox.question(self, "Delete calendar",
                                f"Delete \u201c{c.name}\u201d and its {len(c.events)} event(s)?") == QMessageBox.Yes:
            self.store.delete_calendar(c)
            self.fill_calendars()
            self.refresh()

    def import_ics(self, path: str | None = None) -> int:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Import calendar", str(Path.home() / "Downloads"),
                                                  "Calendar files (*.ics)")
        if not path:
            return 0
        try:
            src = Calendar.load(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Future Calendar", f"Could not read that file:\n{exc}")
            return 0
        cal = next((c for c in self.store.calendars if c.name == src.name), None)
        if cal is None:
            cal = self.store.new_calendar(src.name if src.name != Path(path).stem else Path(path).stem.title())
        have = {e.uid for e in cal.events}
        n = 0
        for e in src.events:
            if e.uid not in have:
                cal.add(e)
                n += 1
        cal.save()
        self.fill_calendars()
        self.refresh()
        self.statusBar().showMessage(f"Imported {n} event(s) into {cal.name}", 5000)
        return n

    def export_ics(self, cal: Calendar | None = None, path: str | None = None) -> None:
        if cal is None:
            names = [c.name for c in self.store.calendars]
            name, ok = QInputDialog.getItem(self, "Export calendar", "Calendar:", names, 0, False)
            if not ok:
                return
            cal = self.store.calendars[names.index(name)]
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Export calendar", str(Path.home() / "Documents" / f"{cal.name}.ics"),
                                                  "Calendar files (*.ics)")
        if path:
            Path(path).write_text(cal.to_ics(), encoding="utf-8", newline="")

    # ----- navigation -----
    def set_view(self, name: str) -> None:
        self.view = name
        self.settings.setValue("view", name)
        for n, b in self.view_buttons.items():
            b.setChecked(n == name)
        self.stack.setCurrentWidget({"Month": self.month, "Agenda": self.agenda}.get(name, self.week))
        self.refresh()
        if name in ("Day", "Week"):
            QTimer.singleShot(0, self.week.scroll_to_morning)

    def go(self, d: date) -> None:
        self.day = d
        self.refresh()

    def go_today(self) -> None:
        self.go(date.today())

    def pick_day(self, d: date) -> None:
        self.go(d)

    def step(self, n: int) -> None:
        if self.view == "Day":
            self.day += timedelta(days=n)
        elif self.view == "Week":
            self.day += timedelta(weeks=n)
        elif self.view == "Month":
            m = self.day.month - 1 + n
            y, m = self.day.year + m // 12, m % 12 + 1
            self.day = self.day.replace(year=y, month=m, day=min(self.day.day, 28))
        else:
            self.day += timedelta(days=30 * n)
        self.refresh()

    def refresh(self) -> None:
        self.mini.blockSignals(True)
        self.mini.setSelectedDate(QDate(self.day.year, self.day.month, self.day.day))
        self.mini.blockSignals(False)
        if self.view == "Month":
            self.period.setText(self.day.strftime("%B %Y"))
            self.month.update()
        elif self.view in ("Week", "Day"):
            if self.view == "Week":
                start = self.day - timedelta(days=self.day.weekday())
                days = [start + timedelta(days=i) for i in range(7)]
                end = days[-1]
                if start.month == end.month:
                    self.period.setText(f"{start.day} - {end.day} {end:%B %Y}")
                else:
                    self.period.setText(f"{start:%d %b} - {end:%d %b %Y}")
            else:
                days = [self.day]
                self.period.setText(self.day.strftime("%A %d %B %Y"))
            self.week.show_days(days)
        else:
            self.fill_agenda(self.day, self.day + timedelta(days=60))
            self.period.setText(f"From {self.day:%d %B %Y}")
        self.update_upnext()

    def fill_agenda(self, a: date, b: date, items: list[Occurrence] | None = None) -> None:
        self.agenda.clear()
        occ = items if items is not None else self.store.between(datetime.combine(a, time()), datetime.combine(b, time()))
        last = None
        for o in occ:
            d = o.start.date()
            if d != last:
                h = QListWidgetItem(d.strftime("%A %d %B %Y") + ("   \u2022 Today" if d == date.today() else ""))
                f = h.font()
                f.setBold(True)
                h.setFont(f)
                h.setForeground(QColor(ACCENT))
                h.setFlags(Qt.ItemIsEnabled)
                self.agenda.addItem(h)
                last = d
            when = "All day" if o.all_day else f"{fmt_time(o.start)} - {fmt_time(o.end)}"
            extra = f"   \u00b7 {o.event.location}" if o.event.location else ""
            rep = "   \u21bb" if o.event.repeat else ""
            it = QListWidgetItem(swatch(o.colour), f"{when:<16}{o.event.title}{extra}{rep}")
            it.setData(Qt.UserRole, o)
            self.agenda.addItem(it)
        if not occ:
            it = QListWidgetItem("Nothing planned.")
            it.setFlags(Qt.NoItemFlags)
            self.agenda.addItem(it)

    def update_upnext(self) -> None:
        now = datetime.now()
        occ = [o for o in self.store.between(now, now + timedelta(days=14)) if o.start >= now or o.all_day][:3]
        if not occ:
            self.upnext.setText("<b>Up next</b><br>Nothing in the next two weeks.")
            return
        rows = []
        for o in occ:
            day = "Today" if o.start.date() == now.date() else o.start.strftime("%a %d %b")
            when = day if o.all_day else f"{day}, {fmt_time(o.start)}"
            rows.append(f"<span style='color:{o.colour}'>\u25cf</span> {o.event.title}<br>"
                        f"<span style='color:#7a8899'>{when}</span>")
        self.upnext.setText("<b>Up next</b><br>" + "<br>".join(rows))

    def run_search(self) -> None:
        text = self.search.text()
        if not text.strip():
            self.set_view(self.view)
            return
        evs = self.store.search(text)
        occ = []
        for e in evs:
            nxt = e.occurrences(datetime.now() - timedelta(days=365), datetime.now() + timedelta(days=730))
            occ += nxt[:5] or [Occurrence(e, e.start, e.end)]
        occ.sort(key=lambda o: o.start)
        self.view = "Agenda"
        for n, b in self.view_buttons.items():
            b.setChecked(n == "Agenda")
        self.stack.setCurrentWidget(self.agenda)
        self.fill_agenda(date.today(), date.today(), occ)
        self.period.setText(f"{len(evs)} event(s) matching \u201c{text}\u201d")

    # ----- events -----
    def new_event(self, start: datetime | None, all_day: bool) -> EventDialog:
        if start is None:
            base = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            start = datetime.combine(self.day, base.time())
        dlg = EventDialog(self, self.store, start=start, all_day=all_day)
        if not getattr(self, "testing", False):
            dlg.exec()
            self.refresh()
        return dlg

    def edit(self, o: Occurrence) -> EventDialog | None:
        if o.event.calendar and o.event.calendar.read_only:
            QMessageBox.information(self, o.event.title, f"{o.event.title}\n{o.start:%A %d %B %Y}\n\n"
                                    f"From the {o.event.calendar.name} calendar.")
            return None
        dlg = EventDialog(self, self.store, o.event, occurrence=o)
        if not getattr(self, "testing", False):
            dlg.exec()
            self.refresh()
        return dlg

    def check_reminders(self, now: datetime | None = None) -> list[Occurrence]:
        now = now or datetime.now()
        due = [o for o in self.store.due_reminders(now, self.last_check)
               if f"{o.event.uid}{o.start}" not in self.notified]
        self.last_check = now
        for o in due:
            self.notified.append(f"{o.event.uid}{o.start}")
            when = "all day" if o.all_day else f"at {fmt_time(o.start)}"
            body = f"{o.start:%a %d %b} {when}" + (f", {o.event.location}" if o.event.location else "")
            if shutil.which("notify-send") and not getattr(self, "testing", False):
                subprocess.Popen(["notify-send", "-a", "Future Calendar", "-i", "x-office-calendar",
                                  o.event.title, body])
            self.statusBar().showMessage(f"Reminder: {o.event.title}, {body}", 30_000)
        return due


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    _look.apply(app, ACCENT)
    app.setApplicationName("Future Calendar")
    app.setDesktopFileName("future-calendar")
    w = Planner()
    for a in sys.argv[1:]:
        if a.lower().endswith(".ics") and Path(a).exists():
            w.import_ics(a)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
