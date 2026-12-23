"""Future Mail's engine: IMAP sync into an offline SQLite cache, SMTP sending, and safety checks.

Accounts live in ~/.config/future-office/mail-accounts.json (no passwords). Passwords go
to the desktop keyring (KWallet / GNOME Keyring through Secret Service) via `keyring`;
if no keyring is available they are kept in a 0600 file beside the accounts.
Messages are cached in ~/.local/share/future-office/mail/<account>.db, so mail can be
read offline. Raw messages are kept whole, so attachments open without the network.
"""
from __future__ import annotations

import email
import email.policy
import html as htmlmod
import imaplib
import json
import mimetypes
import os
import re
import shutil
import smtplib
import sqlite3
import ssl
import subprocess
import time
from dataclasses import asdict, dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid, parseaddr, parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

FIRST_SYNC = 300                  # newest messages fetched per folder on first sync
PROVIDERS = {
    # domain: (imap host, imap port, smtp host, smtp port, smtp security, note)
    "gmail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 465, "ssl",
                  "Gmail needs an app password: Google Account > Security > 2-Step Verification > App passwords."),
    "googlemail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 465, "ssl", "Gmail needs an app password."),
    "outlook.com": ("outlook.office365.com", 993, "smtp-mail.outlook.com", 587, "starttls",
                    "Outlook.com may need an app password if two-step sign-in is on."),
    "hotmail.com": ("outlook.office365.com", 993, "smtp-mail.outlook.com", 587, "starttls", ""),
    "hotmail.co.uk": ("outlook.office365.com", 993, "smtp-mail.outlook.com", 587, "starttls", ""),
    "live.com": ("outlook.office365.com", 993, "smtp-mail.outlook.com", 587, "starttls", ""),
    "icloud.com": ("imap.mail.me.com", 993, "smtp.mail.me.com", 587, "starttls",
                   "iCloud needs an app-specific password from appleid.apple.com."),
    "me.com": ("imap.mail.me.com", 993, "smtp.mail.me.com", 587, "starttls", ""),
    "yahoo.com": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465, "ssl",
                  "Yahoo needs an app password from Account Security."),
    "yahoo.co.uk": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465, "ssl", ""),
    "aol.com": ("imap.aol.com", 993, "smtp.aol.com", 465, "ssl", ""),
    "gmx.com": ("imap.gmx.com", 993, "mail.gmx.com", 587, "starttls", ""),
    "btinternet.com": ("mail.btinternet.com", 993, "mail.btinternet.com", 465, "ssl", ""),
}
SPECIAL = {"\\Sent": "Sent", "\\Drafts": "Drafts", "\\Trash": "Trash", "\\Junk": "Junk", "\\Archive": "Archive",
           "\\All": "All mail", "\\Flagged": "Starred"}
DANGEROUS_EXT = {".exe", ".scr", ".bat", ".cmd", ".com", ".pif", ".vbs", ".js", ".jse", ".wsf", ".msi", ".jar",
                 ".ps1", ".hta", ".lnk", ".iso", ".img", ".sh", ".desktop", ".appimage", ".deb", ".run"}


class MailError(Exception):
    pass


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "future-office"


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "future-office" / "mail"


# ------------------------------------------------------------------ accounts
@dataclass
class Account:
    name: str
    email: str
    imap_host: str = ""
    imap_port: int = 993
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_security: str = "ssl"          # ssl | starttls
    username: str = ""
    signature: str = ""
    id: str = ""

    def __post_init__(self) -> None:
        if not self.username:
            self.username = self.email
        if not self.id:
            self.id = re.sub(r"[^a-z0-9]+", "-", self.email.lower()).strip("-")

    @classmethod
    def guess(cls, name: str, address: str) -> tuple["Account", str]:
        domain = address.rpartition("@")[2].lower()
        p = PROVIDERS.get(domain)
        if p:
            return cls(name, address, p[0], p[1], p[2], p[3], p[4]), p[5]
        return cls(name, address, f"imap.{domain}", 993, f"smtp.{domain}", 465, "ssl"), \
            "Settings guessed from your address. Check them with your email provider if signing in fails."


def load_accounts() -> list[Account]:
    p = config_dir() / "mail-accounts.json"
    try:
        return [Account(**a) for a in json.loads(p.read_text())]
    except (OSError, ValueError, TypeError):
        return []


def save_accounts(accounts: list[Account]) -> None:
    p = config_dir() / "mail-accounts.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps([asdict(a) for a in accounts], indent=1))


class Secrets:
    """Passwords: desktop keyring first, else a 0600 file."""
    SERVICE = "Future Mail"

    def __init__(self, use_keyring: bool = True) -> None:
        self.kr = None
        if use_keyring:
            try:
                import keyring
                from keyring.backends import fail
                if not isinstance(keyring.get_keyring(), fail.Keyring):
                    self.kr = keyring
            except Exception:
                self.kr = None
        self.file = config_dir() / "mail-secrets.json"

    def _read(self) -> dict:
        try:
            return json.loads(self.file.read_text())
        except (OSError, ValueError):
            return {}

    def set(self, account_id: str, password: str) -> None:
        if self.kr:
            try:
                self.kr.set_password(self.SERVICE, account_id, password)
                return
            except Exception:
                pass
        d = self._read()
        d[account_id] = password
        self.file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(d, fh)

    def get(self, account_id: str) -> str | None:
        if self.kr:
            try:
                v = self.kr.get_password(self.SERVICE, account_id)
                if v is not None:
                    return v
            except Exception:
                pass
        return self._read().get(account_id)

    def delete(self, account_id: str) -> None:
        if self.kr:
            try:
                self.kr.delete_password(self.SERVICE, account_id)
            except Exception:
                pass
        d = self._read()
        if d.pop(account_id, None) is not None:
            self.file.write_text(json.dumps(d))


# ------------------------------------------------------------------ messages
def decode_header(value) -> str:
    return str(value or "").replace("\r", "").replace("\n", " ").strip()


def parse(raw: bytes) -> EmailMessage:
    return email.message_from_bytes(raw, policy=email.policy.default)


def body_of(msg: EmailMessage) -> tuple[str, bool]:
    """(body, is_html). Prefers HTML, falls back to plain text."""
    part = msg.get_body(preferencelist=("html", "plain"))
    if part is None:
        return "", False
    try:
        text = part.get_content()
    except (LookupError, ValueError, AssertionError):
        payload = part.get_payload(decode=True) or b""
        text = payload.decode("utf-8", errors="replace")
    return text, part.get_content_subtype() == "html"


def attachments_of(msg: EmailMessage) -> list[tuple[str, str, bytes]]:
    out = []
    for part in msg.iter_attachments():
        name = part.get_filename() or "attachment" + (mimetypes.guess_extension(part.get_content_type()) or ".bin")
        out.append((safe_name(name), part.get_content_type(), part.get_payload(decode=True) or b""))
    return out


def safe_name(name: str) -> str:
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\u202a-\u202e\u2066-\u2069]", "", name).strip().lstrip(".")
    return name or "attachment"


def snippet(msg: EmailMessage, n: int = 140) -> str:
    body, is_html = body_of(msg)
    if is_html:
        body = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", body)
        body = htmlmod.unescape(re.sub(r"<[^>]+>", " ", body))
    return re.sub(r"\s+", " ", body).strip()[:n]


def text_to_html(text: str) -> str:
    esc = htmlmod.escape(text)
    esc = re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', esc)
    return "<div style='white-space:pre-wrap'>" + esc + "</div>"


def safe_html(body: str) -> tuple[str, int]:
    """Strip scripts, forms and remote resources. Returns (html, number of blocked remote pictures)."""
    body = re.sub(r"(?is)<(script|style|iframe|object|embed|form|title)\b[^>]*>.*?</\1\s*>", "", body)
    body = re.sub(r"(?is)</?(script|iframe|object|embed|form|meta|link|base|input|button)\b[^>]*>", "", body)
    body = re.sub(r"(?i)\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", body)
    body = re.sub(r"(?i)javascript:", "blocked:", body)
    blocked = 0

    def img(m):
        nonlocal blocked
        src = re.search(r"""(?is)\bsrc\s*=\s*["']?([^"'\s>]+)""", m.group(0))
        if src and re.match(r"(?i)(https?:)?//", src.group(1)):
            blocked += 1
            return ""
        return m.group(0)
    body = re.sub(r"(?is)<img\b[^>]*>", img, body)
    body = re.sub(r"(?i)url\(\s*['\"]?https?://[^)]*\)", "none", body)
    return body, blocked


def suspicious_links(body: str) -> list[tuple[str, str]]:
    """Links whose visible text names one website but which go to another: a common phishing trick."""
    out = []
    for href, text in re.findall(r'(?is)<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', body):
        shown = htmlmod.unescape(re.sub(r"<[^>]+>", "", text)).strip()
        m = re.search(r"((?:[a-z0-9-]+\.)+[a-z]{2,})", shown.lower())
        target = (urlparse(href.strip()).hostname or "").lower()
        if m and target:
            shown_host = m.group(1)
            if not (target == shown_host or target.endswith("." + shown_host) or shown_host.endswith("." + target)):
                out.append((shown, target))
    return out


def risky_attachment(name: str) -> bool:
    lower = name.lower()
    ext = Path(lower).suffix
    return ext in DANGEROUS_EXT or bool(re.search(r"\.(pdf|docx?|xlsx?|jpe?g|png|txt)\s*\.\w+$", lower))


def scan_file(path: Path) -> tuple[bool, str]:
    """(clean, message) using ClamAV (clamdscan if the daemon runs, else clamscan)."""
    for tool, args in (("clamdscan", ["--fdpass", "--no-summary"]), ("clamscan", ["--no-summary"])):
        exe = shutil.which(tool)
        if not exe:
            continue
        try:
            r = subprocess.run([exe, *args, str(path)], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0:
            return True, "No threats found"
        if r.returncode == 1:
            m = re.search(r":\s*(.+?)\s+FOUND", r.stdout)
            return False, m.group(1) if m else "Threat found"
    return True, "Not scanned (antivirus not installed)"


def build_message(account: Account, to: str, subject: str, text: str, cc: str = "", bcc: str = "",
                  attachments: list[Path] | None = None, html: str | None = None,
                  in_reply_to: EmailMessage | None = None) -> EmailMessage:
    m = EmailMessage()
    m["From"] = formataddr((account.name, account.email))
    m["To"] = to
    if cc:
        m["Cc"] = cc
    if bcc:
        m["Bcc"] = bcc
    m["Subject"] = subject
    m["Date"] = email.utils.formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=account.email.rpartition("@")[2] or "future-os")
    m["User-Agent"] = "Future Mail"
    if in_reply_to is not None and in_reply_to.get("Message-ID"):
        m["In-Reply-To"] = in_reply_to["Message-ID"]
        m["References"] = ((in_reply_to.get("References") or "") + " " + in_reply_to["Message-ID"]).strip()
    m.set_content(text)
    if html:
        m.add_alternative(html, subtype="html")
    for p in attachments or []:
        p = Path(p)
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        main, sub = ctype.split("/", 1)
        m.add_attachment(p.read_bytes(), maintype=main, subtype=sub, filename=p.name)
    return m


def recipients(m: EmailMessage) -> list[str]:
    heads = [str(m.get(h)) for h in ("To", "Cc", "Bcc") if m.get(h)]
    return [a for _, a in getaddresses(heads) if a] if heads else []


def reply_fields(msg: EmailMessage, me: str, everyone: bool) -> tuple[str, str, str]:
    """(to, cc, subject) for a reply."""
    sender = msg.get("Reply-To") or msg.get("From") or ""
    to = str(sender)
    cc = ""
    if everyone:
        mine = me.lower()
        sender_addr = parseaddr(str(sender))[1].lower()
        heads = [str(msg.get(h)) for h in ("To", "Cc") if msg.get(h)]
        others = [formataddr((n, a)) for n, a in (getaddresses(heads) if heads else [])
                  if a and a.lower() not in (mine, sender_addr)]
        cc = ", ".join(dict.fromkeys(others))
    subj = decode_header(msg.get("Subject"))
    if not re.match(r"(?i)re:", subj):
        subj = "Re: " + subj
    return to, cc, subj


def quote(msg: EmailMessage) -> str:
    body, is_html = body_of(msg)
    if is_html:
        body = htmlmod.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br\s*/?>|</p>", "\n", body)))
    who = decode_header(msg.get("From"))
    when = decode_header(msg.get("Date"))
    return f"\n\nOn {when}, {who} wrote:\n" + "\n".join("> " + line for line in body.strip().splitlines())


# ------------------------------------------------------------------ local cache
SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (name TEXT PRIMARY KEY, label TEXT, role TEXT, uidvalidity INTEGER,
                                    last_uid INTEGER DEFAULT 0, unread INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages (folder TEXT, uid INTEGER, msgid TEXT, sender TEXT, recipients TEXT,
    subject TEXT, date REAL, seen INTEGER, flagged INTEGER, has_att INTEGER, snippet TEXT, raw BLOB,
    PRIMARY KEY (folder, uid));
CREATE INDEX IF NOT EXISTS by_date ON messages(folder, date DESC);
"""


@dataclass
class Summary:
    folder: str
    uid: int
    sender: str
    subject: str
    date: float
    seen: bool
    flagged: bool
    has_att: bool
    snippet: str
    recipients: str = ""


class Cache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        os.chmod(path, 0o600)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def set_folders(self, folders: list[tuple[str, str, str]]) -> None:
        names = {f[0] for f in folders}
        for name, label, role in folders:
            self.db.execute("INSERT INTO folders(name,label,role) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE "
                            "SET label=excluded.label, role=excluded.role", (name, label, role))
        for (name,) in self.db.execute("SELECT name FROM folders").fetchall():
            if name not in names:
                self.db.execute("DELETE FROM folders WHERE name=?", (name,))
                self.db.execute("DELETE FROM messages WHERE folder=?", (name,))
        self.db.commit()

    def folders(self) -> list[tuple[str, str, str, int]]:
        order = {"inbox": 0, "Starred": 1, "Drafts": 2, "Sent": 3, "Archive": 4, "All mail": 5, "Junk": 6, "Trash": 7}
        rows = self.db.execute("SELECT f.name, f.label, f.role, (SELECT COUNT(*) FROM messages m WHERE m.folder=f.name "
                               "AND m.seen=0) FROM folders f").fetchall()
        return sorted(rows, key=lambda r: (order.get(r[2] or "", 50), r[1].lower()))

    def folder_state(self, name: str) -> tuple[int | None, int]:
        r = self.db.execute("SELECT uidvalidity, last_uid FROM folders WHERE name=?", (name,)).fetchone()
        return (r[0], r[1] or 0) if r else (None, 0)

    def set_folder_state(self, name: str, uidvalidity: int, last_uid: int) -> None:
        self.db.execute("UPDATE folders SET uidvalidity=?, last_uid=? WHERE name=?", (uidvalidity, last_uid, name))
        self.db.commit()

    def reset_folder(self, name: str) -> None:
        self.db.execute("DELETE FROM messages WHERE folder=?", (name,))
        self.db.execute("UPDATE folders SET last_uid=0 WHERE name=?", (name,))
        self.db.commit()

    def add(self, folder: str, uid: int, raw: bytes, seen: bool, flagged: bool) -> None:
        msg = parse(raw)
        try:
            when = parsedate_to_datetime(str(msg.get("Date"))).timestamp()
        except (TypeError, ValueError, IndexError):
            when = time.time()
        has_att = any(True for _ in msg.iter_attachments()) if msg.is_multipart() else False
        self.db.execute("INSERT OR REPLACE INTO messages VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (folder, uid, str(msg.get("Message-ID", "")), decode_header(msg.get("From")),
                         ", ".join(recipients(msg)), decode_header(msg.get("Subject")) or "(no subject)", when,
                         int(seen), int(flagged), int(has_att), snippet(msg), raw))
        self.db.commit()

    def list(self, folder: str, search: str = "", limit: int = 500) -> list[Summary]:
        q = "SELECT folder, uid, sender, subject, date, seen, flagged, has_att, snippet, recipients FROM messages WHERE folder=?"
        args: list = [folder]
        if search:
            q += " AND (sender LIKE ? OR subject LIKE ? OR snippet LIKE ? OR recipients LIKE ?)"
            args += [f"%{search}%"] * 4
        q += " ORDER BY date DESC LIMIT ?"
        args.append(limit)
        return [Summary(r[0], r[1], r[2], r[3], r[4], bool(r[5]), bool(r[6]), bool(r[7]), r[8], r[9])
                for r in self.db.execute(q, args)]

    def search_all(self, text: str, limit: int = 300) -> list[Summary]:
        rows = self.db.execute("SELECT folder, uid, sender, subject, date, seen, flagged, has_att, snippet, recipients "
                               "FROM messages WHERE sender LIKE ? OR subject LIKE ? OR snippet LIKE ? OR recipients LIKE ? "
                               "ORDER BY date DESC LIMIT ?", [f"%{text}%"] * 4 + [limit])
        return [Summary(r[0], r[1], r[2], r[3], r[4], bool(r[5]), bool(r[6]), bool(r[7]), r[8], r[9]) for r in rows]

    def raw(self, folder: str, uid: int) -> bytes | None:
        r = self.db.execute("SELECT raw FROM messages WHERE folder=? AND uid=?", (folder, uid)).fetchone()
        return r[0] if r else None

    def set_flags(self, folder: str, uid: int, seen: bool | None = None, flagged: bool | None = None) -> None:
        if seen is not None:
            self.db.execute("UPDATE messages SET seen=? WHERE folder=? AND uid=?", (int(seen), folder, uid))
        if flagged is not None:
            self.db.execute("UPDATE messages SET flagged=? WHERE folder=? AND uid=?", (int(flagged), folder, uid))
        self.db.commit()

    def remove(self, folder: str, uids: list[int]) -> None:
        self.db.executemany("DELETE FROM messages WHERE folder=? AND uid=?", [(folder, u) for u in uids])
        self.db.commit()

    def uids(self, folder: str) -> set[int]:
        return {r[0] for r in self.db.execute("SELECT uid FROM messages WHERE folder=?", (folder,))}

    def role_folder(self, role: str) -> str | None:
        r = self.db.execute("SELECT name FROM folders WHERE role=?", (role,)).fetchone()
        return r[0] if r else None


# ------------------------------------------------------------------ IMAP / SMTP
_LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)')


def _imap_quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _decode_folder(name: str) -> str:
    """IMAP modified UTF-7 to text."""
    def dec(m):
        s = m.group(1)
        if not s:
            return "&"
        b64 = s.replace(",", "/")
        b64 += "=" * (-len(b64) % 4)
        import base64
        return base64.b64decode(b64).decode("utf-16-be", errors="replace")
    return re.sub(r"&([^-]*)-", dec, name)


class Connection:
    """One account's connection. `imap_factory` / `smtp_factory` are swappable for tests."""
    imap_factory = staticmethod(lambda host, port: imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=30))

    def __init__(self, account: Account, password: str, cache: Cache) -> None:
        self.account, self.password, self.cache = account, password, cache
        self.imap = None

    def connect(self):
        if self.imap is None:
            try:
                self.imap = self.imap_factory(self.account.imap_host, self.account.imap_port)
                self.imap.login(self.account.username, self.password)
            except imaplib.IMAP4.error as exc:
                self.imap = None
                raise MailError(f"Sign-in was refused: {exc}") from exc
            except OSError as exc:
                self.imap = None
                raise MailError(f"Could not reach {self.account.imap_host}: {exc}") from exc
        return self.imap

    def close(self) -> None:
        if self.imap is not None:
            try:
                self.imap.logout()
            except Exception:
                pass
            self.imap = None

    def list_folders(self) -> list[tuple[str, str, str]]:
        typ, data = self.connect().list()
        out = []
        for line in data or []:
            if isinstance(line, bytes):
                line = line.decode(errors="replace")
            m = _LIST_RE.match(line or "")
            if not m:
                continue
            flags = m.group("flags")
            if "\\Noselect" in flags or "\\NonExistent" in flags:
                continue
            name = m.group("name").strip()
            if name.startswith('"'):
                name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            role = "inbox" if name.upper() == "INBOX" else next((v for k, v in SPECIAL.items() if k in flags), "")
            if not role:
                low = name.lower().rsplit("/", 1)[-1].rsplit(".", 1)[-1]
                role = {"sent": "Sent", "sent items": "Sent", "sent mail": "Sent", "drafts": "Drafts", "trash": "Trash",
                        "deleted items": "Trash", "bin": "Trash", "junk": "Junk", "spam": "Junk",
                        "archive": "Archive"}.get(low, "")
            label = "Inbox" if role == "inbox" else (role if role else _decode_folder(name).rsplit("/", 1)[-1])
            out.append((name, label, role))
        self.cache.set_folders(out)
        return out

    def sync_folder(self, folder: str, progress=None) -> int:
        """Fetch new messages and refresh flags. Returns the number of new messages."""
        im = self.connect()
        typ, _ = im.select(_imap_quote(folder))
        if typ != "OK":
            raise MailError(f"Could not open {folder}")
        validity = int((im.response("UIDVALIDITY")[1] or [b"0"])[0] or 0)
        old_validity, last = self.cache.folder_state(folder)
        if old_validity is not None and old_validity != validity:
            self.cache.reset_folder(folder)
            last = 0
        typ, data = im.uid("SEARCH", None, "ALL")
        server = [int(x) for x in (data[0] or b"").split()] if typ == "OK" else []
        gone = self.cache.uids(folder) - set(server)
        if gone:
            self.cache.remove(folder, list(gone))
        new = [u for u in server if u > last]
        if last == 0:
            new = new[-FIRST_SYNC:]
        for i, uid in enumerate(new):
            typ, data = im.uid("FETCH", str(uid), "(FLAGS BODY.PEEK[])")
            if typ != "OK":
                continue
            for item in data:
                if isinstance(item, tuple):
                    meta = item[0].decode(errors="replace")
                    self.cache.add(folder, uid, item[1], "\\Seen" in meta, "\\Flagged" in meta)
            if progress:
                progress(i + 1, len(new))
        # flags of messages already here
        known = sorted(self.cache.uids(folder) - set(new))
        if known:
            for chunk in (known[i:i + 500] for i in range(0, len(known), 500)):
                typ, data = im.uid("FETCH", ",".join(map(str, chunk)), "(FLAGS)")
                for item in data or []:
                    line = item[0] if isinstance(item, tuple) else item
                    if not isinstance(line, bytes):
                        continue
                    s = line.decode(errors="replace")
                    m = re.search(r"UID (\d+)", s)
                    if m:
                        self.cache.set_flags(folder, int(m.group(1)), "\\Seen" in s, "\\Flagged" in s)
        self.cache.set_folder_state(folder, validity, max(server + [last]))
        return len(new)

    def set_flag(self, folder: str, uid: int, flag: str, on: bool) -> None:
        im = self.connect()
        im.select(_imap_quote(folder))
        im.uid("STORE", str(uid), "+FLAGS" if on else "-FLAGS", f"({flag})")
        if flag == "\\Seen":
            self.cache.set_flags(folder, uid, seen=on)
        elif flag == "\\Flagged":
            self.cache.set_flags(folder, uid, flagged=on)

    def move(self, folder: str, uids: list[int], target: str) -> None:
        im = self.connect()
        im.select(_imap_quote(folder))
        ids = ",".join(map(str, uids))
        typ, _ = im.uid("COPY", ids, _imap_quote(target))
        if typ != "OK":
            raise MailError(f"Could not move to {target}")
        im.uid("STORE", ids, "+FLAGS", "(\\Deleted)")
        im.expunge()
        self.cache.remove(folder, uids)

    def delete(self, folder: str, uids: list[int]) -> None:
        trash = self.cache.role_folder("Trash")
        if trash and trash != folder:
            self.move(folder, uids, trash)
            return
        im = self.connect()
        im.select(_imap_quote(folder))
        im.uid("STORE", ",".join(map(str, uids)), "+FLAGS", "(\\Deleted)")
        im.expunge()
        self.cache.remove(folder, uids)

    def append(self, folder: str, msg: EmailMessage, seen: bool = True) -> None:
        im = self.connect()
        data = msg.as_bytes(policy=email.policy.SMTP)
        im.append(_imap_quote(folder), "(\\Seen)" if seen else None, imaplib.Time2Internaldate(time.time()), data)


def send(account: Account, password: str, msg: EmailMessage, smtp_factory=None) -> None:
    to = recipients(msg)
    if not to:
        raise MailError("Add at least one recipient.")
    bcc = msg.get("Bcc")
    if bcc:
        del msg["Bcc"]                      # never show Bcc to the other recipients
    ctx = ssl.create_default_context()
    try:
        if smtp_factory:
            s = smtp_factory(account)
        elif account.smtp_security == "ssl":
            s = smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, context=ctx, timeout=30)
        else:
            s = smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=30)
            s.starttls(context=ctx)
        with s:
            s.login(account.username, password)
            s.send_message(msg, to_addrs=to)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("The mail server refused the password.") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"Could not send: {exc}") from exc
    finally:
        if bcc:
            msg["Bcc"] = bcc


# ------------------------------------------------------------------ outbox (mail written offline)
class Outbox:
    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder or data_dir() / "outbox")

    def add(self, account_id: str, msg: EmailMessage) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        os.chmod(self.folder, 0o700)
        p = self.folder / f"{int(time.time() * 1000)}-{account_id}.eml"
        p.write_bytes(bytes(msg))
        return p

    def items(self) -> list[tuple[Path, str, EmailMessage]]:
        out = []
        for p in sorted(self.folder.glob("*.eml")) if self.folder.is_dir() else []:
            acct = p.stem.split("-", 1)[1] if "-" in p.stem else ""
            out.append((p, acct, parse(p.read_bytes())))
        return out


@dataclass
class Draft:
    to: str = ""
    cc: str = ""
    bcc: str = ""
    subject: str = ""
    text: str = ""
    attachments: list[str] = field(default_factory=list)
