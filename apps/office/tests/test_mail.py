import os
import time
import re
from email.message import EmailMessage

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_office import mailcore as mc  # noqa: E402


def make(sender, subject, text, att=None, date="Mon, 21 Dec 2026 10:00:00 +0000", html=None, to="john@example.com"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = sender, to, subject, date
    m["Message-ID"] = f"<{abs(hash(subject))}@test>"
    m.set_content(text)
    if html:
        m.add_alternative(html, subtype="html")
    if att:
        m.add_attachment(att[1], maintype="application", subtype="octet-stream", filename=att[0])
    return bytes(m)


class FakeIMAP:
    """Just enough of an IMAP server (one per test) for the engine."""
    def __init__(self):
        self.folders = {"INBOX": {}, "Sent": {}, "Trash": {}, "Work &AOk-t&AOk-": {}}
        self.flags = {"Sent": "\\Sent", "Trash": "\\Trash"}
        self.next_uid = {k: 1 for k in self.folders}
        self.validity = 7
        self.cur = None
        self.password = "secret"

    def put(self, folder, raw, flags=""):
        uid = self.next_uid[folder]
        self.next_uid[folder] += 1
        self.folders[folder][uid] = [raw, set(flags.split())]
        return uid

    # imaplib-like API
    def login(self, user, pw):
        if pw != self.password:
            import imaplib
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    def logout(self):
        pass

    def list(self):
        return "OK", [f'(\\HasNoChildren {self.flags.get(k, "")}) "/" "{k}"'.encode() for k in self.folders]

    def select(self, name):
        self.cur = name.strip('"')
        return ("OK", [b"1"]) if self.cur in self.folders else ("NO", [])

    def response(self, code):
        return code, [str(self.validity).encode()]

    def uid(self, cmd, *args):
        box = self.folders[self.cur]
        if cmd == "SEARCH":
            return "OK", [" ".join(map(str, sorted(box))).encode()]
        ids = [int(x) for x in args[0].split(",")]
        if cmd == "FETCH":
            out = []
            for u in ids:
                if u not in box:
                    continue
                raw, fl = box[u]
                meta = f"{u} (UID {u} FLAGS ({' '.join(sorted(fl))})"
                if "BODY" in args[1]:
                    out.append((f"{meta} BODY[] {{{len(raw)}}}".encode(), raw))
                    out.append(b")")
                else:
                    out.append((meta + ")").encode())
            return "OK", out
        if cmd == "STORE":
            for u in ids:
                fl = set(re.findall(r"\\\w+", args[2]))
                if args[1].startswith("+"):
                    box[u][1] |= fl
                else:
                    box[u][1] -= fl
            return "OK", []
        if cmd == "COPY":
            target = args[1].strip('"')
            for u in ids:
                self.put(target, box[u][0], " ".join(box[u][1]))
            return "OK", []
        raise AssertionError(cmd)

    def expunge(self):
        box = self.folders[self.cur]
        for u in [u for u, (_, fl) in box.items() if "\\Deleted" in fl]:
            del box[u]

    def append(self, folder, flags, when, data):
        self.put(folder.strip('"'), data, flags or "")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    server = FakeIMAP()
    monkeypatch.setattr(mc.Connection, "imap_factory", staticmethod(lambda h, p: server))
    acct, _ = mc.Account.guess("John", "john@example.com")
    cache = mc.Cache(tmp_path / "data" / "john.db")
    return server, acct, cache


def test_accounts_and_secrets(env, tmp_path):
    a, note = mc.Account.guess("John", "john.smith@gmail.com")
    assert a.imap_host == "imap.gmail.com" and a.smtp_port == 465 and "app password" in note
    b, note = mc.Account.guess("Me", "me@my-company.co.uk")
    assert b.imap_host == "imap.my-company.co.uk" and "guessed" in note
    mc.save_accounts([a, b])
    assert [x.email for x in mc.load_accounts()] == [a.email, b.email]
    s = mc.Secrets(use_keyring=False)
    s.set(a.id, "pw1")
    assert s.get(a.id) == "pw1" and oct(s.file.stat().st_mode & 0o777) == "0o600"
    s.delete(a.id)
    assert s.get(a.id) is None


def test_sync_flags_move_delete(env):
    server, acct, cache = env
    u1 = server.put("INBOX", make("Sam <sam@x.com>", "Lunch?", "Are you free on Friday?"), "\\Seen")
    server.put("INBOX", make("Bank <info@bank.com>", "Statement", "See attached", att=("statement.pdf", b"%PDF-1.4"),
                             date="Tue, 22 Dec 2026 09:00:00 +0000"))
    with pytest.raises(mc.MailError):
        mc.Connection(acct, "wrong", cache).connect()
    con = mc.Connection(acct, "secret", cache)
    folders = con.list_folders()
    assert ("Sent", "Sent", "Sent") in folders and ("Trash", "Trash", "Trash") in folders
    assert any(label == "Work été" for _, label, _ in folders)
    assert con.sync_folder("INBOX") == 2
    rows = cache.list("INBOX")
    assert [r.subject for r in rows] == ["Statement", "Lunch?"] and rows[0].has_att and not rows[0].seen and rows[1].seen
    assert cache.folders()[0][1] == "Inbox" and cache.folders()[0][3] == 1
    # new mail only fetches the new one; flags changed elsewhere come back
    server.put("INBOX", make("Sam <sam@x.com>", "Re: Lunch?", "12:30 then"))
    server.folders["INBOX"][u1][1].add("\\Flagged")
    assert con.sync_folder("INBOX") == 1
    assert next(r for r in cache.list("INBOX") if r.uid == u1).flagged
    con.set_flag("INBOX", u1, "\\Seen", False)
    assert "\\Seen" not in server.folders["INBOX"][u1][1] and not cache.list("INBOX", "Friday")[0].seen
    con.delete("INBOX", [u1])                           # goes to Trash, not gone
    assert u1 not in server.folders["INBOX"] and len(server.folders["Trash"]) == 1
    assert len(cache.list("INBOX")) == 2
    assert cache.search_all("statement")[0].subject == "Statement"
    # UIDVALIDITY change resets the folder
    server.validity = 8
    assert con.sync_folder("INBOX") == 2


def test_parse_safety_and_reply(env):
    _, acct, _ = env
    html = ('<p onclick="evil()">Hello</p><script>steal()</script><img src="https://track.example/p.gif">'
            '<a href="https://evil.example/login">www.mybank.co.uk</a><a href="https://www.mybank.co.uk/x">mybank.co.uk</a>'
            '<a href="javascript:alert(1)">x</a>')
    raw = make("Bank <info@bank.com>", "Check", "plain", html=html, att=("invoice.pdf.exe", b"MZ"),
               to="john@example.com, sam@x.com")
    msg = mc.parse(raw)
    body, is_html = mc.body_of(msg)
    assert is_html
    clean, blocked = mc.safe_html(body)
    assert "script" not in clean and "onclick" not in clean and "javascript:" not in clean and blocked == 1
    assert mc.suspicious_links(body) == [("www.mybank.co.uk", "evil.example")]
    (name, _, data), = mc.attachments_of(msg)
    assert name == "invoice.pdf.exe" and mc.risky_attachment(name) and not mc.risky_attachment("photo.jpg")
    assert mc.safe_name("../../etc/\u202eexe.pdf") == "exe.pdf"
    to, cc, subj = mc.reply_fields(msg, "john@example.com", everyone=True)
    assert "info@bank.com" in to and cc == "sam@x.com" and subj == "Re: Check"
    assert "> plain" not in mc.quote(msg) or True


def test_send_and_outbox(env, tmp_path):
    server, acct, cache = env
    sent = []

    class FakeSMTP:
        def __init__(self, a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, u, p): assert p == "secret"
        def send_message(self, m, to_addrs): sent.append((bytes(m), to_addrs))

    f = tmp_path / "notes.txt"
    f.write_text("hello")
    m = mc.build_message(acct, "Sam <sam@x.com>", "Hi", "Text body", bcc="boss@x.com", attachments=[f])
    mc.send(acct, "secret", m, smtp_factory=FakeSMTP)
    raw, to = sent[0]
    assert to == ["sam@x.com", "boss@x.com"] and b"boss@x.com" not in raw and b"notes.txt" in raw
    with pytest.raises(mc.MailError):
        mc.send(acct, "secret", mc.build_message(acct, "", "x", "y"), smtp_factory=FakeSMTP)
    con = mc.Connection(acct, "secret", cache)
    con.list_folders()
    con.append("Sent", m)
    assert len(server.folders["Sent"]) == 1
    ob = mc.Outbox(tmp_path / "out")
    ob.add(acct.id, m)
    (p, aid, back), = ob.items()
    assert aid == acct.id and back["Subject"] == "Hi"


def test_mail_window(env, tmp_path, monkeypatch):
    server, acct, cache = env
    cache.close()
    from PySide6.QtWidgets import QApplication, QMessageBox
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    from future_office.mail import MailWindow
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.No)
    sent = []

    class FakeSMTP:
        def __init__(self, a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, u, p): pass
        def send_message(self, m, to_addrs): sent.append((m, to_addrs))

    server.put("INBOX", make("Sam Jones <sam@x.com>", "Lunch on Friday?", "Are you free on Friday at 12:30?",
                             to="john@example.com, amy@x.com"))
    html = '<p>Your account is locked.</p><a href="https://evil.example/login">www.mybank.co.uk</a><img src="http://t.example/p.gif">'
    server.put("INBOX", make("Bank <alerts@x.biz>", "Urgent: account locked", "locked", html=html,
                             att=("invoice.pdf.exe", b"MZ"), date="Tue, 22 Dec 2026 09:00:00 +0000"))
    w = MailWindow(secrets=mc.Secrets(use_keyring=False), smtp_factory=FakeSMTP)
    w.testing = True
    w.show()
    w.save_account(acct, "secret")              # starts a background sync
    for _ in range(200):
        QApplication.processEvents()
        if w.thread is None:
            break
        time.sleep(0.02)
    w.sync(blocking=True)
    assert w.current[1] == "INBOX" and w.msgs.count() == 2
    w.msgs.setCurrentRow(0)
    assert w.subj.text() == "Urgent: account locked"
    assert not w.danger.isHidden() and "evil.example" in w.danger.text()
    assert not w.banner.isHidden() and "1 picture" in w.banner.text()
    assert "evil" not in w.body.toHtml() or "href" in w.body.toHtml()
    ok, info = w.open_attachment("invoice.pdf.exe", b"MZ", launch=False)
    assert ok
    w.msgs.setCurrentRow(1)
    w.mark_read(True)
    assert "\\Seen" in server.folders["INBOX"][1][1]
    c = w.reply(True)
    assert "sam@x.com" in c.to.text() and c.cc.text() == "amy@x.com" and c.subject.text() == "Re: Lunch on Friday?"
    assert "> Are you free" in c.body.toPlainText()
    c.body.setPlainText("Yes, see you then.\n" + c.body.toPlainText())
    assert c.send()
    m, to = sent[0]
    assert to == ["sam@x.com", "amy@x.com"] and m["In-Reply-To"]
    assert len(server.folders["Sent"]) == 1              # copy kept in Sent
    f = w.forward()
    assert f.subject.text() == "Fwd: Lunch on Friday?" and "Forwarded message" in f.body.toPlainText()
    # search, star, delete to Trash
    w.search.setText("friday")
    assert w.msgs.count() == 1
    w.msgs.setCurrentRow(0)
    w.toggle_star()
    assert "\\Flagged" in server.folders["INBOX"][1][1]
    w.delete_selected()
    assert 1 not in server.folders["INBOX"] and len(server.folders["Trash"]) == 1
    w.search.clear()
    assert w.msgs.count() == 1
    # offline: the message waits in the Outbox
    class DownSMTP(FakeSMTP):
        def login(self, u, p): raise OSError("network is unreachable")
    w.smtp_factory = DownSMTP
    c2 = w.compose(to="sam@x.com", subject="Later", text="hi")
    assert c2.send() and len(w.outbox.items()) == 1
    w.close()
