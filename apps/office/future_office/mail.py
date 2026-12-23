"""Future Mail: a three-pane email app (folders, messages, reading pane) over IMAP and SMTP."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime
from email.utils import parseaddr
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QObject, QRect, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QSplitter, QStyle, QStyledItemDelegate, QTextBrowser, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import mailcore as mc

ACCENT = "#00897b"
ICONS = {"inbox": "\U0001f4e5", "Starred": "\u2605", "Drafts": "\U0001f4dd", "Sent": "\U0001f4e4",
         "Archive": "\U0001f5c4", "All mail": "\U0001f4da", "Junk": "\u26a0", "Trash": "\U0001f5d1"}


def nice_date(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    now = datetime.now()
    if d.date() == now.date():
        return d.strftime("%H:%M")
    if (now - d).days < 7:
        return d.strftime("%a %H:%M")
    return d.strftime("%d %b %Y" if d.year != now.year else "%d %b")


def who(addr: str) -> str:
    name, a = parseaddr(addr)
    return name or a or addr


# ------------------------------------------------------------------ account dialog
class AccountDialog(QDialog):
    def __init__(self, parent, account: mc.Account | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add an email account" if account is None else "Account settings")
        self.setMinimumWidth(460)
        f = QFormLayout(self)
        self.name = QLineEdit(account.name if account else "")
        self.name.setPlaceholderText("Your name, as people will see it")
        self.addr = QLineEdit(account.email if account else "")
        self.addr.setPlaceholderText("you@example.com")
        self.pw = QLineEdit(echoMode=QLineEdit.Password)
        self.pw.setPlaceholderText("Password or app password" if account is None else "Leave empty to keep")
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#8a5a00; background:#fff6e0; border-radius:6px; padding:6px;")
        self.note.hide()
        f.addRow("Name", self.name)
        f.addRow("Email", self.addr)
        f.addRow("Password", self.pw)
        f.addRow(self.note)
        self.adv = QCheckBox("Show server settings")
        f.addRow(self.adv)
        box = QFrame()
        g = QFormLayout(box)
        g.setContentsMargins(0, 0, 0, 0)
        self.imap = QLineEdit()
        self.imap_port = QSpinBox(maximum=65535)
        self.smtp = QLineEdit()
        self.smtp_port = QSpinBox(maximum=65535)
        self.sec = QComboBox()
        self.sec.addItems(["ssl", "starttls"])
        self.user = QLineEdit()
        self.sig = QPlainTextEdit()
        self.sig.setFixedHeight(60)
        for label, w in (("Incoming (IMAP)", self.imap), ("Port", self.imap_port), ("Outgoing (SMTP)", self.smtp),
                         ("Port", self.smtp_port), ("Security", self.sec), ("User name", self.user),
                         ("Signature", self.sig)):
            g.addRow(label, w)
        box.setVisible(account is not None)
        self.adv.setChecked(account is not None)
        self.adv.toggled.connect(box.setVisible)
        f.addRow(box)
        if account:
            self.fill(account)
        self.addr.editingFinished.connect(self.guess)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.account = account

    def fill(self, a: mc.Account) -> None:
        self.imap.setText(a.imap_host)
        self.imap_port.setValue(a.imap_port)
        self.smtp.setText(a.smtp_host)
        self.smtp_port.setValue(a.smtp_port)
        self.sec.setCurrentText(a.smtp_security)
        self.user.setText(a.username)
        self.sig.setPlainText(a.signature)

    def guess(self) -> None:
        if "@" in self.addr.text() and not self.imap.text():
            a, note = mc.Account.guess(self.name.text(), self.addr.text().strip())
            self.fill(a)
            self.note.setText(note)
            self.note.setVisible(bool(note))

    def result_account(self) -> mc.Account:
        self.guess()
        a = mc.Account(self.name.text().strip() or self.addr.text().split("@")[0], self.addr.text().strip(),
                       self.imap.text().strip(), self.imap_port.value(), self.smtp.text().strip(),
                       self.smtp_port.value(), self.sec.currentText(), self.user.text().strip(),
                       self.sig.toPlainText(), self.account.id if self.account else "")
        return a


# ------------------------------------------------------------------ compose
class Compose(QMainWindow):
    sent = Signal(str)

    def __init__(self, app: "MailWindow", account: mc.Account | None = None, to: str = "", cc: str = "",
                 subject: str = "", text: str = "", reply_to=None, attachments: list[Path] | None = None) -> None:
        super().__init__(app)
        self.app, self.reply_to = app, reply_to
        self.setWindowTitle(subject or "New message")
        self.resize(760, 620)
        w = QWidget()
        v = QVBoxLayout(w)
        bar = QHBoxLayout()
        self.send_btn = QPushButton("Send")
        self.send_btn.setStyleSheet(f"background:{ACCENT}; color:white; font-weight:bold; padding:6px 18px; border-radius:6px;")
        self.send_btn.clicked.connect(self.send)
        att = QPushButton("\U0001f4ce Attach")
        att.clicked.connect(self.attach)
        bar.addWidget(self.send_btn)
        bar.addWidget(att)
        bar.addStretch()
        v.addLayout(bar)
        f = QFormLayout()
        self.frm = QComboBox()
        for a in app.accounts:
            self.frm.addItem(f"{a.name} <{a.email}>", a)
        if account in app.accounts:
            self.frm.setCurrentIndex(app.accounts.index(account))
        self.to, self.cc, self.bcc = QLineEdit(to), QLineEdit(cc), QLineEdit()
        self.subject = QLineEdit(subject)
        self.subject.textChanged.connect(lambda t: self.setWindowTitle(t or "New message"))
        f.addRow("From", self.frm)
        f.addRow("To", self.to)
        f.addRow("Cc", self.cc)
        f.addRow("Bcc", self.bcc)
        f.addRow("Subject", self.subject)
        v.addLayout(f)
        self.att_list = QListWidget()
        self.att_list.setMaximumHeight(60)
        self.att_list.setFlow(QListWidget.LeftToRight)
        self.att_list.setVisible(False)
        self.att_list.itemDoubleClicked.connect(lambda it: (self.att_list.takeItem(self.att_list.row(it)),
                                                            self.att_list.setVisible(self.att_list.count() > 0)))
        v.addWidget(self.att_list)
        self.body = QPlainTextEdit()
        self.body.setStyleSheet("font-size:14px;")
        sig = (self.frm.currentData().signature if self.frm.currentData() else "")
        self.body.setPlainText(text + (("\n\n-- \n" + sig) if sig and not text.strip().startswith("--") else ""))
        v.addWidget(self.body, 1)
        self.setCentralWidget(w)
        for p in attachments or []:
            self.add_attachment(Path(p))
        (self.body if to else self.to).setFocus()
        if to:
            c = self.body.textCursor()
            c.movePosition(c.MoveOperation.Start)
            self.body.setTextCursor(c)

    def attach(self) -> None:
        for p in QFileDialog.getOpenFileNames(self, "Attach files", str(Path.home()))[0]:
            self.add_attachment(Path(p))

    def add_attachment(self, p: Path) -> None:
        it = QListWidgetItem(f"\U0001f4ce {p.name} ({p.stat().st_size // 1024 + 1} KB)")
        it.setData(Qt.UserRole, str(p))
        it.setToolTip("Double-click to remove")
        self.att_list.addItem(it)
        self.att_list.setVisible(True)

    def message(self):
        acct = self.frm.currentData()
        atts = [Path(self.att_list.item(i).data(Qt.UserRole)) for i in range(self.att_list.count())]
        return acct, mc.build_message(acct, self.to.text().strip(), self.subject.text().strip(), self.body.toPlainText(),
                                      self.cc.text().strip(), self.bcc.text().strip(), atts, in_reply_to=self.reply_to)

    def send(self) -> bool:
        if not self.to.text().strip():
            QMessageBox.warning(self, "Future Mail", "Add someone to send this to.")
            return False
        if not self.subject.text().strip() and QMessageBox.question(self, "Future Mail", "Send without a subject?") != QMessageBox.Yes:
            return False
        acct, msg = self.message()
        ok, info = self.app.deliver(acct, msg)
        if ok:
            self.sent.emit(info)
            self.close()
        return ok


# ------------------------------------------------------------------ message list painting
class RowDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:
        return QSize(200, 68)

    def paint(self, p: QPainter, opt, index) -> None:
        s: mc.Summary = index.data(Qt.UserRole)
        if s is None:
            return super().paint(p, opt, index)
        p.save()
        r = opt.rect
        if opt.state & QStyle.State_Selected:
            p.fillRect(r, QColor(_look.col("#dff1ee")))
        elif not s.seen:
            p.fillRect(r, QColor(_look.col("#f7fbfa")))
        if not s.seen:
            p.fillRect(QRect(r.left(), r.top() + 6, 3, r.height() - 12), QColor(ACCENT))
        p.setPen(QPen(QColor(_look.col("#ececec"))))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        f = QFont(opt.font)
        f.setBold(not s.seen)
        f.setPointSizeF(10.5)
        p.setFont(f)
        p.setPen(QColor(_look.col("#1b1b1b", True)))
        date = nice_date(s.date)
        fm = p.fontMetrics()
        dw = fm.horizontalAdvance(date) + 8
        p.drawText(QRect(r.left() + 14, r.top() + 6, r.width() - 28 - dw, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(who(s.sender), Qt.ElideRight, r.width() - 40 - dw))
        f2 = QFont(f)
        f2.setBold(False)
        f2.setPointSizeF(9)
        p.setFont(f2)
        p.setPen(QColor(ACCENT if not s.seen else "#777"))
        p.drawText(QRect(r.right() - dw - 6, r.top() + 6, dw, 20), Qt.AlignRight | Qt.AlignVCenter, date)
        f3 = QFont(f)
        f3.setPointSizeF(9.5)
        p.setFont(f3)
        p.setPen(QColor(ACCENT if not s.seen else "#333"))
        marks = ("\u2605 " if s.flagged else "") + ("\U0001f4ce " if s.has_att else "")
        p.drawText(QRect(r.left() + 14, r.top() + 26, r.width() - 28, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(marks + s.subject, Qt.ElideRight, r.width() - 28))
        p.setFont(f2)
        p.setPen(QColor(_look.col("#888", True)))
        p.drawText(QRect(r.left() + 14, r.top() + 44, r.width() - 28, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(s.snippet, Qt.ElideRight, r.width() - 28))
        p.restore()


# ------------------------------------------------------------------ background sync
class SyncWorker(QObject):
    status = Signal(str)
    finished = Signal(str)

    def __init__(self, accounts, secrets, outbox) -> None:
        super().__init__()
        self.accounts, self.secrets, self.outbox = accounts, secrets, outbox

    def run(self) -> None:
        errors = []
        for a in self.accounts:
            pw = self.secrets.get(a.id)
            if pw is None:
                continue
            cache = mc.Cache(mc.data_dir() / f"{a.id}.db")
            con = mc.Connection(a, pw, cache)
            try:
                self.status.emit(f"Checking {a.email}\u2026")
                folders = con.list_folders()
                order = sorted(folders, key=lambda f: f[2] != "inbox")
                for name, label, role in order:
                    if role in ("All mail",):
                        continue
                    con.sync_folder(name, lambda i, n, l=label: self.status.emit(f"{a.email}: {l} {i} of {n}"))
                for p, aid, msg in self.outbox.items():
                    if aid == a.id:
                        mc.send(a, pw, msg)
                        sent = cache.role_folder("Sent")
                        if sent:
                            con.append(sent, msg)
                        p.unlink()
            except Exception as exc:          # one bad account must not stop the others
                errors.append(f"{a.email}: {exc}")
            finally:
                con.close()
                cache.close()
        self.finished.emit("; ".join(errors))


# ------------------------------------------------------------------ main window
class MailWindow(QMainWindow):
    def __init__(self, secrets: mc.Secrets | None = None, smtp_factory=None) -> None:
        super().__init__()
        self.secrets = secrets or mc.Secrets()
        self.smtp_factory = smtp_factory
        self.accounts = mc.load_accounts()
        self.outbox = mc.Outbox()
        self.caches: dict[str, mc.Cache] = {}
        self.current: tuple[mc.Account, str] | None = None
        self.msg = None
        self.msg_key = None
        self.thread = None
        self.build()
        self.fill_folders()
        self.timer = QTimer(self, interval=5 * 60_000)
        self.timer.timeout.connect(self.sync)
        self.timer.start()
        self.resize(1320, 820)

    # ----- layout -----
    def build(self) -> None:
        self.setWindowTitle("Future Mail")
        self.setStyleSheet(f"""
            #head {{ background:{ACCENT}; }}
            #head QLabel {{ color:white; }}
            #head QPushButton {{ color:white; background:transparent; border:1px solid rgba(255,255,255,.5);
                border-radius:6px; padding:5px 12px; font-weight:600; }}
            #head QPushButton:hover {{ background:rgba(255,255,255,.15); }}
            #compose {{ background:white !important; color:{ACCENT} !important; border:none !important; }}
            #side {{ background:#f3f6f6; }}
            QTreeWidget {{ background:transparent; border:none; font-size:13px; }}
            QTreeWidget::item {{ padding:5px 2px; }}
            QTreeWidget::item:selected {{ background:#d5ece8; color:#063; }}
            QListWidget#msgs {{ border:none; background:white; }}
            #reader QLabel#subj {{ font-size:20px; font-weight:600; color:#1b1b1b; }}
            #reader QToolButton {{ border:1px solid #d6dcdc; border-radius:6px; padding:4px 10px; background:white; }}
            #reader QToolButton:hover {{ background:#eef6f5; }}
            QLabel#warn {{ background:#fff4e5; color:#7a4a00; border-radius:6px; padding:6px 10px; }}
            QLabel#danger {{ background:#fdecea; color:#8a1c12; border-radius:6px; padding:6px 10px; }}
        """)
        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QFrame(objectName="head")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 8, 14, 8)
        logo = QLabel("\u2709")
        logo.setStyleSheet(f"background:white; color:{ACCENT}; font-size:18px; border-radius:6px; padding:0 6px;")
        name = QLabel("Future Mail")
        name.setStyleSheet("font-size:17px; font-weight:600;")
        compose = QPushButton("\u270f  New mail", objectName="compose")
        compose.clicked.connect(lambda: self.compose())
        self.sync_btn = QPushButton("\u21bb  Send / receive")
        self.sync_btn.clicked.connect(self.sync)
        self.search = QLineEdit(placeholderText="Search mail")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(320)
        self.search.setStyleSheet("QLineEdit { background:white; border:none; border-radius:14px; padding:5px 12px; }")
        self.search.textChanged.connect(lambda: self.fill_messages())
        self.all_folders = QCheckBox("All folders")
        self.all_folders.setStyleSheet("color:white;")
        self.all_folders.toggled.connect(lambda: self.fill_messages())
        for w_ in (logo, name):
            hl.addWidget(w_)
        hl.addSpacing(16)
        hl.addWidget(compose)
        hl.addWidget(self.sync_btn)
        hl.addStretch()
        hl.addWidget(self.search)
        hl.addWidget(self.all_folders)
        v.addWidget(head)

        split = QSplitter()
        split.setHandleWidth(1)
        side = QFrame(objectName="side")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(6, 8, 6, 8)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.setColumnWidth(1, 36)
        self.tree.itemSelectionChanged.connect(self.folder_chosen)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.account_menu)
        add = QToolButton(text="+  Add account")
        add.setStyleSheet(f"color:{ACCENT}; font-weight:bold; border:none; padding:6px;")
        add.clicked.connect(self.add_account)
        sl.addWidget(self.tree, 1)
        sl.addWidget(add)
        self.msgs = QListWidget(objectName="msgs")
        self.msgs.setItemDelegate(RowDelegate(self.msgs))
        self.msgs.setSelectionMode(QListWidget.ExtendedSelection)
        self.msgs.currentItemChanged.connect(lambda cur, _p: self.open_message(cur))
        self.msgs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.msgs.customContextMenuRequested.connect(self.message_menu)
        self.reader = self.build_reader()
        split.addWidget(side)
        split.addWidget(self.msgs)
        split.addWidget(self.reader)
        split.setSizes([230, 380, 710])
        split.setStretchFactor(2, 1)
        v.addWidget(split, 1)
        self.setCentralWidget(root)
        self.statusBar()
        for key, slot in (("Ctrl+N", lambda: self.compose()), ("Ctrl+R", lambda: self.reply(False)),
                          ("Ctrl+Shift+R", lambda: self.reply(True)), ("Ctrl+L", self.forward),
                          ("Delete", self.delete_selected), ("F5", self.sync), ("Ctrl+F", lambda: self.search.setFocus()),
                          ("Ctrl+U", lambda: self.mark_read(False)), ("Ctrl+Q", lambda: self.mark_read(True))):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(slot)
            self.addAction(a)

    def build_reader(self) -> QWidget:
        w = QWidget(objectName="reader")
        w.setStyleSheet("#reader { background:white; }")
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 14, 22, 10)
        tools = QHBoxLayout()
        self.reader_tools = []
        for text, slot in (("\u21a9 Reply", lambda: self.reply(False)), ("\u21a9\u21a9 Reply all", lambda: self.reply(True)),
                           ("\u21aa Forward", self.forward), ("\u2605 Star", self.toggle_star),
                           ("\u2709 Unread", lambda: self.mark_read(False)), ("\U0001f4c1 Move", self.move_menu),
                           ("\U0001f5d1 Delete", self.delete_selected)):
            b = QToolButton(text=text)
            b.clicked.connect(slot)
            tools.addWidget(b)
            self.reader_tools.append(b)
        tools.addStretch()
        v.addLayout(tools)
        self.subj = QLabel(objectName="subj")
        self.subj.setWordWrap(True)
        self.subj.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.meta = QLabel()
        self.meta.setTextFormat(Qt.RichText)
        self.meta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.meta.setStyleSheet("color:#555;")
        self.banner = QLabel(objectName="warn")
        self.banner.setWordWrap(True)
        self.banner.setTextFormat(Qt.RichText)
        self.danger = QLabel(objectName="danger")
        self.danger.setWordWrap(True)
        self.atts = QHBoxLayout()
        self.atts.addStretch()
        self.body = QTextBrowser()
        self.body.setOpenLinks(False)
        self.body.setFrameShape(QFrame.NoFrame)
        self.body.anchorClicked.connect(self.link_clicked)
        self.body.loadResource = self._load_resource
        self.empty = QLabel("Choose a message to read it here.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color:#999; font-size:15px;")
        for x in (self.subj, self.meta, self.danger, self.banner):
            v.addWidget(x)
        v.addLayout(self.atts)
        v.addWidget(self.body, 1)
        v.addWidget(self.empty, 1)
        self.show_reader(False)
        return w

    def show_reader(self, on: bool) -> None:
        for x in [self.subj, self.meta, self.body] + self.reader_tools:
            x.setVisible(on)
        self.empty.setVisible(not on)
        if not on:
            self.banner.hide()
            self.danger.hide()
            self.clear_atts()

    def _load_resource(self, kind, url: QUrl):
        s = url.toString()
        if s.startswith("cid:") and self.msg is not None:
            cid = "<" + s[4:] + ">"
            for part in self.msg.walk():
                if part.get("Content-ID") in (cid, s[4:]):
                    from PySide6.QtGui import QImage
                    img = QImage()
                    img.loadFromData(part.get_payload(decode=True) or b"")
                    return img
        return None          # never fetch anything from the internet here

    # ----- accounts and folders -----
    def cache(self, a: mc.Account) -> mc.Cache:
        if a.id not in self.caches:
            self.caches[a.id] = mc.Cache(mc.data_dir() / f"{a.id}.db")
        return self.caches[a.id]

    def fill_folders(self) -> None:
        keep = self.current
        self.tree.blockSignals(True)
        self.tree.clear()
        select = None
        for a in self.accounts:
            top = QTreeWidgetItem([a.email, ""])
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            top.setData(0, Qt.UserRole, (a, None))
            top.setFlags(Qt.ItemIsEnabled)
            self.tree.addTopLevelItem(top)
            for name, label, role, unread in self.cache(a).folders():
                it = QTreeWidgetItem([f"{ICONS.get(role, '\U0001f4c1')}  {label}", str(unread) if unread else ""])
                it.setData(0, Qt.UserRole, (a, name))
                it.setForeground(1, QColor(ACCENT))
                if unread:
                    bf = it.font(0)
                    bf.setBold(True)
                    it.setFont(0, bf)
                top.addChild(it)
                if (keep and keep[0].id == a.id and keep[1] == name) or (select is None and role == "inbox" and not keep):
                    select = it
            top.setExpanded(True)
        self.tree.blockSignals(False)
        if not self.accounts:
            it = QTreeWidgetItem(["No accounts yet", ""])
            it.setFlags(Qt.NoItemFlags)
            self.tree.addTopLevelItem(it)
        if select:
            self.tree.setCurrentItem(select)

    def folder_chosen(self) -> None:
        it = self.tree.currentItem()
        data = it.data(0, Qt.UserRole) if it else None
        if data and data[1]:
            self.current = data
            self.fill_messages()

    def fill_messages(self) -> None:
        self.msgs.blockSignals(True)
        self.msgs.clear()
        self.msgs.blockSignals(False)
        self.show_reader(False)
        if not self.current:
            return
        a, folder = self.current
        text = self.search.text().strip()
        rows = self.cache(a).search_all(text) if (text and self.all_folders.isChecked()) else self.cache(a).list(folder, text)
        for s in rows:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, s)
            self.msgs.addItem(it)
        if not rows:
            it = QListWidgetItem("Nothing here." if not text else "No messages match.")
            it.setFlags(Qt.NoItemFlags)
            it.setTextAlignment(Qt.AlignCenter)
            self.msgs.addItem(it)

    def add_account(self) -> mc.Account | None:
        dlg = AccountDialog(self)
        if dlg.exec() != QDialog.Accepted or "@" not in dlg.addr.text():
            return None
        return self.save_account(dlg.result_account(), dlg.pw.text())

    def save_account(self, a: mc.Account, password: str) -> mc.Account:
        others = [x for x in self.accounts if x.id != a.id]
        self.accounts = others + [a]
        mc.save_accounts(self.accounts)
        if password:
            self.secrets.set(a.id, password)
        self.fill_folders()
        self.sync()
        return a

    def account_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if not it or not it.data(0, Qt.UserRole):
            return
        a, _ = it.data(0, Qt.UserRole)
        m = QMenu(self)
        m.addAction("Account settings\u2026", lambda: self.edit_account(a))
        m.addAction("Remove account\u2026", lambda: self.remove_account(a))
        m.exec(self.tree.mapToGlobal(pos))

    def edit_account(self, a: mc.Account) -> None:
        dlg = AccountDialog(self, a)
        if dlg.exec() == QDialog.Accepted:
            self.save_account(dlg.result_account(), dlg.pw.text())

    def remove_account(self, a: mc.Account) -> None:
        if QMessageBox.question(self, "Remove account", f"Remove {a.email} from Future Mail? "
                                "Mail stays on the server; the copy on this PC is deleted.") != QMessageBox.Yes:
            return
        self.accounts = [x for x in self.accounts if x.id != a.id]
        mc.save_accounts(self.accounts)
        self.secrets.delete(a.id)
        c = self.caches.pop(a.id, None)
        if c:
            c.close()
        (mc.data_dir() / f"{a.id}.db").unlink(missing_ok=True)
        self.current = None
        self.fill_folders()
        self.fill_messages()

    # ----- sync -----
    def sync(self, blocking: bool = False) -> None:
        if self.thread is not None:
            return
        worker = SyncWorker(list(self.accounts), self.secrets, self.outbox)
        worker.status.connect(self.set_status)
        worker.finished.connect(self.sync_done)
        if blocking:
            worker.run()
            return
        self.sync_btn.setEnabled(False)
        self.thread = QThread(self)
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(self._thread_gone)
        self._worker = worker
        self.thread.start()

    def set_status(self, text: str) -> None:
        self.statusBar().showMessage(text)

    def _thread_gone(self) -> None:
        self.thread = None
        self._worker = None
        self.sync_btn.setEnabled(True)

    def sync_done(self, errors: str) -> None:
        sel = self.msgs.currentItem().data(Qt.UserRole) if self.msgs.currentItem() else None
        self.fill_folders()
        if sel:
            for i in range(self.msgs.count()):
                s = self.msgs.item(i).data(Qt.UserRole)
                if s and s.uid == sel.uid and s.folder == sel.folder:
                    self.msgs.setCurrentRow(i)
                    break
        self.statusBar().showMessage(f"Sync problem: {errors}" if errors else
                                     f"Up to date at {time.strftime('%H:%M')}", 0 if errors else 8000)

    def connection(self, a: mc.Account) -> mc.Connection | None:
        pw = self.secrets.get(a.id)
        if pw is None:
            QMessageBox.warning(self, "Future Mail", f"No password saved for {a.email}. Open Account settings.")
            return None
        return mc.Connection(a, pw, self.cache(a))

    def run_remote(self, fn, *args) -> bool:
        a = self.current[0]
        con = self.connection(a)
        if not con:
            return False
        try:
            fn(con, *args)
            return True
        except (mc.MailError, OSError, Exception) as exc:
            QMessageBox.warning(self, "Future Mail", f"That didn't work:\n{exc}")
            return False
        finally:
            con.close()

    # ----- reading -----
    def open_message(self, item: QListWidgetItem | None) -> None:
        s: mc.Summary | None = item.data(Qt.UserRole) if item else None
        if not s:
            self.show_reader(False)
            return
        a = self.current[0]
        raw = self.cache(a).raw(s.folder, s.uid)
        if raw is None:
            return
        key = (a.id, s.folder, s.uid)
        self.msg, self.msg_key, self.summary = mc.parse(raw), key, s
        m = self.msg
        self.show_reader(True)
        self.subj.setText(mc.decode_header(m.get("Subject")) or "(no subject)")
        esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
        sender = mc.decode_header(m.get("From"))
        when = datetime.fromtimestamp(s.date).strftime("%A %d %B %Y, %H:%M")
        to = mc.decode_header(m.get("To"))
        cc = mc.decode_header(m.get("Cc"))
        self.meta.setText(f"<b>{esc(sender)}</b><br>To: {esc(to)}" + (f"<br>Cc: {esc(cc)}" if cc else "") +
                          f"<br><span style='color:#888'>{when}</span>")
        body, is_html = mc.body_of(m)
        warnings = []
        if is_html:
            links = mc.suspicious_links(body)
            clean, blocked = mc.safe_html(body)
            self.body.setHtml(clean)
            if blocked:
                warnings.append(f"{blocked} picture(s) from the internet were blocked. Pictures in emails can tell "
                                "the sender when and where you opened them.")
            if links:
                shown, target = links[0]
                self.danger.setText(f"\u26a0 Be careful: a link that says \u201c{shown}\u201d really goes to {target}. "
                                    "This is a common trick in fake emails.")
        else:
            links = []
            self.body.setHtml(mc.text_to_html(body))
        self.danger.setVisible(bool(links))
        self.banner.setText("<br>".join(warnings))
        self.banner.setVisible(bool(warnings))
        self.clear_atts()
        for name, ctype, data in mc.attachments_of(m):
            b = QToolButton(text=f"\U0001f4ce {name}  ({len(data) // 1024 + 1} KB)")
            if mc.risky_attachment(name):
                b.setText("\u26a0 " + b.text())
                b.setStyleSheet("color:#8a1c12; border-color:#e6a39a;")
                b.setToolTip("This kind of file can run programs. Only open it if you were expecting it.")
            b.setPopupMode(QToolButton.InstantPopup)
            menu = QMenu(b)
            menu.addAction("Open (scans for viruses first)", lambda n=name, d=data: self.open_attachment(n, d))
            menu.addAction("Save as\u2026", lambda n=name, d=data: self.save_attachment(n, d))
            b.setMenu(menu)
            self.atts.insertWidget(self.atts.count() - 1, b)
        if not s.seen:
            QTimer.singleShot(1500, lambda k=key: self.auto_read(k))

    def auto_read(self, key) -> None:
        if key == self.msg_key and self.summary and not self.summary.seen:
            self.mark_read(True)

    def clear_atts(self) -> None:
        while self.atts.count() > 1:
            w = self.atts.takeAt(0).widget()
            if w:
                w.deleteLater()

    def link_clicked(self, url: QUrl) -> None:
        if url.scheme() == "mailto":
            self.compose(to=url.path())
            return
        if url.scheme() not in ("http", "https"):
            return
        if QMessageBox.question(self, "Open link", f"Open this website?\n\n{url.host()}\n\n{url.toString()[:200]}") == QMessageBox.Yes:
            QDesktopServices.openUrl(url)

    def save_attachment(self, name: str, data: bytes, path: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save attachment", str(Path.home() / "Downloads" / name))
        if path:
            Path(path).write_bytes(data)

    def open_attachment(self, name: str, data: bytes, launch: bool = True) -> tuple[bool, str]:
        d = Path(tempfile.mkdtemp(prefix="future-mail-"))
        p = d / mc.safe_name(name)
        p.write_bytes(data)
        os.chmod(p, 0o600)
        clean, info = mc.scan_file(p)
        if not clean:
            p.unlink()
            QMessageBox.critical(self, "Future Mail", f"{name} contains a threat ({info}) and was not opened.")
            return False, info
        if mc.risky_attachment(name) and launch:
            if QMessageBox.warning(self, "Future Mail", f"{name} is a program or script. Opening it could harm your PC "
                                   "if you weren't expecting it.\n\nOpen it anyway?",
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False, "cancelled"
        if launch:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        return True, info

    # ----- actions -----
    def selected(self) -> list[mc.Summary]:
        return [it.data(Qt.UserRole) for it in self.msgs.selectedItems() if it.data(Qt.UserRole)]

    def mark_read(self, on: bool) -> None:
        for s in self.selected():
            if self.run_remote(lambda c, s=s: c.set_flag(s.folder, s.uid, "\\Seen", on)):
                s.seen = on
        self.msgs.viewport().update()
        self.refresh_counts()

    def toggle_star(self) -> None:
        for s in self.selected():
            if self.run_remote(lambda c, s=s: c.set_flag(s.folder, s.uid, "\\Flagged", not s.flagged)):
                s.flagged = not s.flagged
        self.msgs.viewport().update()

    def refresh_counts(self) -> None:
        a = self.current[0] if self.current else None
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                it = top.child(j)
                acct, name = it.data(0, Qt.UserRole)
                if a and acct.id == a.id:
                    n = next((r[3] for r in self.cache(a).folders() if r[0] == name), 0)
                    it.setText(1, str(n) if n else "")
                    f = it.font(0)
                    f.setBold(bool(n))
                    it.setFont(0, f)

    def delete_selected(self) -> None:
        sel = self.selected()
        if not sel:
            return
        row = self.msgs.currentRow()
        by_folder: dict[str, list[int]] = {}
        for s in sel:
            by_folder.setdefault(s.folder, []).append(s.uid)
        for folder, uids in by_folder.items():
            self.run_remote(lambda c, f=folder, u=uids: c.delete(f, u))
        self.fill_folders()
        self.msgs.setCurrentRow(min(row, self.msgs.count() - 1))

    def move_menu(self) -> None:
        a = self.current[0]
        m = QMenu(self)
        for name, label, role, _ in self.cache(a).folders():
            if name != self.current[1]:
                m.addAction(f"{ICONS.get(role, '\U0001f4c1')}  {label}", lambda n=name: self.move_to(n))
        m.exec(self.cursor().pos())

    def move_to(self, target: str) -> None:
        sel = self.selected()
        for s in sel:
            self.run_remote(lambda c, s=s: c.move(s.folder, [s.uid], target))
        self.fill_folders()

    def message_menu(self, pos) -> None:
        if not self.selected():
            return
        m = QMenu(self)
        m.addAction("Reply", lambda: self.reply(False))
        m.addAction("Reply all", lambda: self.reply(True))
        m.addAction("Forward", self.forward)
        m.addSeparator()
        m.addAction("Mark as read", lambda: self.mark_read(True))
        m.addAction("Mark as unread", lambda: self.mark_read(False))
        m.addAction("Star / unstar", self.toggle_star)
        m.addAction("Move to\u2026", self.move_menu)
        m.addSeparator()
        m.addAction("Delete", self.delete_selected)
        m.exec(self.msgs.mapToGlobal(pos))

    # ----- writing -----
    def compose(self, **kw) -> Compose | None:
        if not self.accounts:
            if QMessageBox.question(self, "Future Mail", "Add an email account first?") == QMessageBox.Yes:
                self.add_account()
            if not self.accounts:
                return None
        acct = kw.pop("account", None) or (self.current[0] if self.current else self.accounts[0])
        c = Compose(self, acct, **kw)
        c.sent.connect(lambda info: self.statusBar().showMessage(info, 8000))
        if not getattr(self, "testing", False):
            c.show()
        return c

    def reply(self, everyone: bool) -> Compose | None:
        if self.msg is None:
            return None
        a = self.current[0]
        to, cc, subj = mc.reply_fields(self.msg, a.email, everyone)
        return self.compose(account=a, to=to, cc=cc, subject=subj, text=mc.quote(self.msg), reply_to=self.msg)

    def forward(self) -> Compose | None:
        if self.msg is None:
            return None
        d = Path(tempfile.mkdtemp(prefix="future-mail-fwd-"))
        files = []
        for name, _, data in mc.attachments_of(self.msg):
            p = d / name
            p.write_bytes(data)
            files.append(p)
        subj = mc.decode_header(self.msg.get("Subject"))
        body, is_html = mc.body_of(self.msg)
        head = ("\n\n---------- Forwarded message ----------\n"
                f"From: {mc.decode_header(self.msg.get('From'))}\nDate: {mc.decode_header(self.msg.get('Date'))}\n"
                f"Subject: {subj}\nTo: {mc.decode_header(self.msg.get('To'))}\n\n")
        text = mc.quote(self.msg).split(":\n", 1)[-1].replace("> ", "") if is_html else body
        return self.compose(account=self.current[0], subject=subj if subj.lower().startswith("fwd:") else "Fwd: " + subj,
                            text=head + text, attachments=files)

    def deliver(self, a: mc.Account, msg) -> tuple[bool, str]:
        pw = self.secrets.get(a.id)
        if pw is None:
            QMessageBox.warning(self, "Future Mail", f"No password saved for {a.email}.")
            return False, ""
        try:
            mc.send(a, pw, msg, smtp_factory=self.smtp_factory)
        except mc.MailError as exc:
            if "refused" in str(exc) or "recipient" in str(exc).lower():
                QMessageBox.warning(self, "Future Mail", str(exc))
                return False, ""
            self.outbox.add(a.id, msg)
            return True, "You're offline or the server is busy. The message is in the Outbox and will go next time."
        con = mc.Connection(a, pw, self.cache(a))
        try:
            sent = self.cache(a).role_folder("Sent")
            if sent and "gmail.com" not in a.imap_host:       # Gmail files sent mail itself
                con.append(sent, msg)
        except Exception:
            pass
        finally:
            con.close()
        return True, "Message sent."

    def closeEvent(self, e) -> None:
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(3000)
        for c in self.caches.values():
            c.close()
        super().closeEvent(e)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    _look.apply(app, ACCENT)
    app.setApplicationName("Future Mail")
    app.setDesktopFileName("future-mail")
    w = MailWindow()
    w.show()
    args = [a for a in sys.argv[1:] if a.startswith("mailto:")]
    if args:
        u = QUrl(args[0])
        w.compose(to=u.path(), subject=dict(x.split("=", 1) for x in u.query().split("&") if "=" in x).get("subject", ""))
    elif not w.accounts:
        QTimer.singleShot(300, w.add_account)
    else:
        QTimer.singleShot(500, w.sync)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
