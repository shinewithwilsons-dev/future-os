"""The Future Shield vault: a quarantine for infected files.

A file put in the vault is moved out of the user's folders and scrambled (XOR with a random
key), so it can neither run nor be opened by accident. It can be restored to where it came
from, or deleted for good. On Future OS the vault lives in /var/lib/future-shield/vault and is
only touched by the root helper (future_shield.helper); every item records the user it belongs to.

Layout:
    <root>/items/<id>/data       scrambled contents (0600)
    <root>/items/<id>/meta.json  where it came from, threat name, hashes, owner, mode, key
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import secrets
import shutil
import stat
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_FILE_BYTES = 4 * 1024 ** 3          # 4 GB: bigger "files" are refused (use delete instead)
CHUNK = 1024 * 1024


class VaultError(Exception):
    """A vault action could not be done; the message is shown to the user."""


@dataclass
class VaultItem:
    id: str
    original_path: str
    threat: str
    added: float
    size: int
    sha256: str
    owner_uid: int = -1
    owner_gid: int = -1
    mode: int = 0o600
    key: str = ""                        # hex; never shown in the UI
    note: str = ""
    extra: dict = field(default_factory=dict)

    def public(self) -> dict:
        d = asdict(self)
        d.pop("key", None)
        return d


def _xor_stream(src, dst, key: bytes) -> str:
    """Copy src→dst XOR-ing with key; return sha256 of the *plain* data."""
    h = hashlib.sha256()
    klen = len(key)
    offset = 0
    while True:
        buf = src.read(CHUNK)
        if not buf:
            break
        if dst is not None:
            k = (key * (len(buf) // klen + 2))[offset % klen: offset % klen + len(buf)]
            out = bytes(a ^ b for a, b in zip(buf, k)) if len(buf) < 4096 else \
                (int.from_bytes(buf, "little") ^ int.from_bytes(k, "little")).to_bytes(len(buf), "little")
            dst.write(out)
        offset += len(buf)
        h.update(buf)
    return h.hexdigest()


def _unxor_stream(src, dst, key: bytes) -> str:
    """Inverse of _xor_stream; returns sha256 of the restored plain data."""
    h = hashlib.sha256()
    klen = len(key)
    offset = 0
    while True:
        buf = src.read(CHUNK)
        if not buf:
            break
        k = (key * (len(buf) // klen + 2))[offset % klen: offset % klen + len(buf)]
        plain = bytes(a ^ b for a, b in zip(buf, k)) if len(buf) < 4096 else \
            (int.from_bytes(buf, "little") ^ int.from_bytes(k, "little")).to_bytes(len(buf), "little")
        h.update(plain)
        if dst is not None:
            dst.write(plain)
        offset += len(buf)
    return h.hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for buf in iter(lambda: f.read(CHUNK), b""):
            h.update(buf)
    return h.hexdigest()


class Vault:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.items_dir = self.root / "items"

    # ----------------------------------------------------------------- setup
    def ensure(self) -> None:
        self.items_dir.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(self.root, 0o700)
            os.chmod(self.items_dir, 0o700)

    # ----------------------------------------------------------------- queries
    def items(self, owner_uid: int | None = None) -> list[VaultItem]:
        out = []
        if not self.items_dir.is_dir():
            return out
        for d in sorted(self.items_dir.iterdir()):
            try:
                item = self._load(d.name)
            except VaultError:
                continue
            if owner_uid is None or item.owner_uid == owner_uid:
                out.append(item)
        out.sort(key=lambda i: i.added, reverse=True)
        return out

    def get(self, item_id: str, owner_uid: int | None = None) -> VaultItem:
        item = self._load(item_id)
        if owner_uid is not None and owner_uid != 0 and item.owner_uid != owner_uid:
            raise VaultError("That item belongs to another user.")
        return item

    def _dir(self, item_id: str) -> Path:
        try:
            uuid.UUID(item_id)
        except ValueError:
            raise VaultError("Unknown vault item.") from None
        return self.items_dir / item_id

    def _load(self, item_id: str) -> VaultItem:
        d = self._dir(item_id)
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            return VaultItem(**meta)
        except (OSError, ValueError, TypeError) as exc:
            raise VaultError("Unknown or damaged vault item.") from exc

    # ----------------------------------------------------------------- actions
    def add(self, path: Path, threat: str, owner_uid: int | None = None, note: str = "") -> VaultItem:
        """Move one regular file into the vault. Symlinks, folders and devices are refused."""
        path = Path(os.path.abspath(path))
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            raise VaultError(f"{path} no longer exists.") from None
        if stat.S_ISLNK(st.st_mode):
            raise VaultError(f"{path} is a shortcut (symlink); remove it instead.")
        if not stat.S_ISREG(st.st_mode):
            raise VaultError(f"{path} is not a regular file.")
        if st.st_size > MAX_FILE_BYTES:
            raise VaultError(f"{path} is too large for the vault; delete it instead.")
        if owner_uid is not None and owner_uid != 0 and getattr(st, "st_uid", owner_uid) != owner_uid:
            raise VaultError(f"{path} belongs to another user.")
        self.ensure()
        item_id = str(uuid.uuid4())
        d = self.items_dir / item_id
        d.mkdir(mode=0o700)
        key = secrets.token_bytes(32)
        data = d / "data"
        try:
            fd = os.open(data, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with open(path, "rb", buffering=0) as src, os.fdopen(fd, "wb") as dst:
                digest = _xor_stream(src, dst, key)
                dst.flush()
                os.fsync(dst.fileno())
        except PermissionError as exc:
            shutil.rmtree(d, ignore_errors=True)
            if exc.errno in (errno.EPERM, errno.EACCES):
                raise VaultError(f"{path} is being blocked by real-time protection or permissions. "
                                 "Use Delete instead.") from None
            raise
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise
        item = VaultItem(id=item_id, original_path=str(path), threat=threat or "Unknown", added=time.time(),
                         size=st.st_size, sha256=digest,
                         owner_uid=getattr(st, "st_uid", -1) if owner_uid is None else owner_uid,
                         owner_gid=getattr(st, "st_gid", -1), mode=stat.S_IMODE(st.st_mode),
                         key=key.hex(), note=note)
        self._write_meta(d, item)
        try:
            os.unlink(path)
        except OSError as exc:
            shutil.rmtree(d, ignore_errors=True)
            raise VaultError(f"Could not remove {path} from its folder: {exc.strerror}") from None
        return item

    def restore(self, item_id: str, owner_uid: int | None = None, dest: Path | None = None,
                overwrite: bool = False) -> Path:
        item = self.get(item_id, owner_uid)
        target = Path(os.path.abspath(dest or item.original_path))
        if os.path.lexists(target) and not overwrite:
            raise VaultError(f"{target} already exists. Choose another place to restore it.")
        if not target.parent.is_dir():
            raise VaultError(f"The folder {target.parent} no longer exists.")
        tmp = target.with_name(f".{target.name}.future-shield-restore")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            with open(self._dir(item_id) / "data", "rb") as src, os.fdopen(fd, "wb") as dst:
                digest = _unxor_stream(src, dst, bytes.fromhex(item.key))
            if digest != item.sha256:
                raise VaultError("The vault copy is damaged; it was not restored.")
            if os.name == "posix":
                if item.owner_uid >= 0:
                    os.chown(tmp, item.owner_uid, item.owner_gid if item.owner_gid >= 0 else -1)
                os.chmod(tmp, item.mode & 0o777 & ~0o111)   # never restore the "executable" bit
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        shutil.rmtree(self._dir(item_id))
        return target

    def delete(self, item_id: str, owner_uid: int | None = None) -> None:
        self.get(item_id, owner_uid)
        shutil.rmtree(self._dir(item_id))

    def plain_bytes(self, item_id: str, owner_uid: int | None = None, limit: int = 64 * 1024) -> bytes:
        """First `limit` bytes of the original contents (used to rescan small items)."""
        item = self.get(item_id, owner_uid)
        key = bytes.fromhex(item.key)
        with open(self._dir(item_id) / "data", "rb") as f:
            buf = f.read(limit)
        return bytes(a ^ key[i % len(key)] for i, a in enumerate(buf))

    def total_size(self, owner_uid: int | None = None) -> int:
        return sum(i.size for i in self.items(owner_uid))

    @staticmethod
    def _write_meta(d: Path, item: VaultItem) -> None:
        tmp = d / "meta.json.tmp"
        tmp.write_text(json.dumps(asdict(item), indent=1), encoding="utf-8")
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, d / "meta.json")
