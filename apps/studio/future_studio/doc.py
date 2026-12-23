"""Future Photo image model: layers, blend modes, selections and file formats.

.myphoto is a ZIP archive:
  mimetype          "application/x-future-myphoto" (stored first, uncompressed)
  meta.json         {"format": "myphoto", "version": 1, "width", "height", "created", "modified"}
  stack.json        {"layers": [{"name", "file", "opacity", "visible", "blend", "mask"?, "mask_on"?,
                                 "adjust"?}, ...]}  bottom to top
  layers/<n>.png    one full-canvas PNG per layer
  masks/<n>.png     optional greyscale layer mask (white shows the layer, black hides it)

An adjustment layer has "adjust": {"name": <adjustment>, "values": {...}}; it changes everything below it,
limited by its mask and opacity. OpenRaster can't store masks or adjustment layers, so .ora files get them baked
into plain layers.
  preview.png       the flattened picture, so file managers and other apps can show it

OpenRaster (.ora) is also read and written, so pictures open in GIMP, Krita and MyPaint.
"""
from __future__ import annotations

import json
import os
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath, QTransform

MIMETYPE = "application/x-future-myphoto"
VERSION = 1
MAX_MEMBER = 400 * 1024 * 1024
MAX_PIXELS = 20000 * 20000
FMT = QImage.Format_ARGB32_Premultiplied

BLEND_MODES = {  # name: (QPainter mode, OpenRaster composite-op)
    "Normal": (QPainter.CompositionMode_SourceOver, "svg:src-over"),
    "Multiply": (QPainter.CompositionMode_Multiply, "svg:multiply"),
    "Screen": (QPainter.CompositionMode_Screen, "svg:screen"),
    "Overlay": (QPainter.CompositionMode_Overlay, "svg:overlay"),
    "Darken": (QPainter.CompositionMode_Darken, "svg:darken"),
    "Lighten": (QPainter.CompositionMode_Lighten, "svg:lighten"),
    "Colour Dodge": (QPainter.CompositionMode_ColorDodge, "svg:color-dodge"),
    "Colour Burn": (QPainter.CompositionMode_ColorBurn, "svg:color-burn"),
    "Hard Light": (QPainter.CompositionMode_HardLight, "svg:hard-light"),
    "Soft Light": (QPainter.CompositionMode_SoftLight, "svg:soft-light"),
    "Difference": (QPainter.CompositionMode_Difference, "svg:difference"),
    "Add": (QPainter.CompositionMode_Plus, "svg:plus"),
}
ORA_TO_BLEND = {v[1]: k for k, v in BLEND_MODES.items()}


class PhotoError(Exception):
    pass


def blank(w: int, h: int, colour: QColor | None = None) -> QImage:
    img = QImage(w, h, FMT)
    img.fill(colour if colour is not None else Qt.transparent)
    return img


def png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def read_image(data: bytes) -> QImage:
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.ReadOnly)
    r = QImageReader(buf)
    r.setAutoTransform(True)
    size = r.size()
    if size.isValid() and size.width() * size.height() > MAX_PIXELS:
        raise PhotoError("That picture is too large")
    img = r.read()
    if img.isNull():
        raise PhotoError(f"Could not read the picture: {r.errorString()}")
    return img.convertToFormat(FMT)


@dataclass
class Layer:
    name: str
    image: QImage
    opacity: float = 1.0
    visible: bool = True
    blend: str = "Normal"
    dx: int = 0          # temporary offset while the Move tool drags
    dy: int = 0
    mask: QImage | None = None        # Grayscale8, canvas size: white shows, black hides
    mask_on: bool = True
    adjust: dict | None = None        # adjustment layer: {"name": ..., "values": {...}}

    def copy(self) -> "Layer":
        return Layer(self.name, self.image.copy(), self.opacity, self.visible, self.blend, 0, 0,
                     self.mask.copy() if self.mask is not None else None, self.mask_on,
                     {"name": self.adjust["name"], "values": dict(self.adjust["values"])} if self.adjust else None)

    @property
    def has_mask(self) -> bool:
        return self.mask is not None and self.mask_on


def gray_mask(w: int, h: int, value: int = 255) -> QImage:
    m = QImage(w, h, QImage.Format_Grayscale8)
    m.fill(QColor(value, value, value))
    return m


def mask_from_path(w: int, h: int, path: QPainterPath | None) -> QImage:
    """White inside the selection, black outside (all white when nothing is selected)."""
    if path is None:
        return gray_mask(w, h, 255)
    m = gray_mask(w, h, 0)
    p = QPainter(m)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillPath(path, QColor(255, 255, 255))
    p.end()
    return m


def _gray_array(m: QImage) -> np.ndarray:
    m = m.convertToFormat(QImage.Format_Grayscale8)
    w, h, bpl = m.width(), m.height(), m.bytesPerLine()
    return np.frombuffer(m.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w]


def apply_mask(img: QImage, mask: QImage | None) -> QImage:
    """The image with its alpha multiplied by the mask (premultiplied, so every channel is scaled)."""
    if mask is None:
        return img
    im = img.convertToFormat(FMT)
    w, h, bpl = im.width(), im.height(), im.bytesPerLine()
    a = np.frombuffer(im.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w * 4].reshape(h, w, 4)
    mh, mw = min(h, mask.height()), min(w, mask.width())
    m = np.zeros((h, w), np.uint16)
    m[:mh, :mw] = _gray_array(mask)[:mh, :mw]
    out = (a.astype(np.uint16) * m[..., None] + 127) // 255
    out = np.ascontiguousarray(out.astype(np.uint8))
    return QImage(out.data, w, h, w * 4, FMT).copy()


def invert_mask(m: QImage) -> QImage:
    a = 255 - _gray_array(m)
    a = np.ascontiguousarray(a)
    return QImage(a.data, a.shape[1], a.shape[0], a.shape[1], QImage.Format_Grayscale8).copy()


@dataclass
class Photo:
    width: int
    height: int
    layers: list[Layer] = field(default_factory=list)
    active: int = 0
    selection: QPainterPath | None = None      # None = everything
    meta: dict = field(default_factory=dict)

    @classmethod
    def new(cls, w: int, h: int, background: QColor | None = QColor("white")) -> "Photo":
        p = cls(w, h)
        p.layers.append(Layer("Background", blank(w, h, background)))
        return p

    @classmethod
    def from_image(cls, img: QImage, name: str = "Background") -> "Photo":
        img = img.convertToFormat(FMT)
        p = cls(img.width(), img.height())
        p.layers.append(Layer(name, img))
        return p

    @property
    def layer(self) -> Layer:
        return self.layers[self.active]

    def rect(self) -> QRectF:
        return QRectF(0, 0, self.width, self.height)

    # ---- compositing -----------------------------------------------------
    def layer_content(self, i: int, below: QImage | None) -> QImage | None:
        """What layer i adds to the picture: its pixels (or, for an adjustment layer, the adjusted picture
        below it), with the mask applied. None when it adds nothing."""
        L = self.layers[i]
        if L.adjust:
            if below is None:
                return None
            from . import filters as F
            entry = F.ADJUSTMENTS.get(L.adjust["name"])
            if entry is None:
                return None
            img = F.apply(below, entry[0], None, **L.adjust.get("values", {}))
        else:
            img = L.image
        return apply_mask(img, L.mask) if L.has_mask else img

    def composite(self, extra: tuple[int, QImage, float, QPainter.CompositionMode] | None = None,
                  background: QColor | None = None, upto: int | None = None) -> QImage:
        """Flatten the visible layers (all, or those below `upto`). `extra` = (index, image, opacity, mode) is
        drawn just above layer `index`, used to preview a brush stroke before it is committed."""
        out = blank(self.width, self.height, background)
        for i, L in enumerate(self.layers if upto is None else self.layers[:upto]):
            if L.visible and L.opacity > 0:
                content = self.layer_content(i, out if L.adjust else None)
                if content is not None:
                    if L.adjust:
                        content = content.copy()
                    p = QPainter(out)
                    p.setOpacity(L.opacity)
                    p.setCompositionMode(BLEND_MODES.get(L.blend, BLEND_MODES["Normal"])[0])
                    p.drawImage(L.dx, L.dy, content)
                    p.end()
            if extra and extra[0] == i and L.visible:
                if extra[3] == QPainter.CompositionMode_DestinationOut:
                    continue          # erasing is previewed on a copy of the layer instead
                p = QPainter(out)
                p.setOpacity(extra[2] * L.opacity)
                p.setCompositionMode(extra[3])
                p.drawImage(0, 0, extra[1])
                p.end()
        return out

    def flatten_image(self, background: QColor | None = None) -> QImage:
        return self.composite(background=background)

    # ---- layers ------------------------------------------------------------
    def add_layer(self, name: str | None = None, img: QImage | None = None, above: int | None = None) -> Layer:
        L = Layer(name or f"Layer {len(self.layers)}", img if img is not None else blank(self.width, self.height))
        at = (self.active if above is None else above) + 1
        self.layers.insert(at, L)
        self.active = at
        return L

    def duplicate_layer(self) -> None:
        L = self.layer.copy()
        L.name += " copy"
        self.layers.insert(self.active + 1, L)
        self.active += 1

    def delete_layer(self) -> None:
        if len(self.layers) > 1:
            del self.layers[self.active]
            self.active = max(0, self.active - 1)

    def move_layer(self, step: int) -> None:
        j = self.active + step
        if 0 <= j < len(self.layers):
            self.layers[self.active], self.layers[j] = self.layers[j], self.layers[self.active]
            self.active = j

    def merge_down(self) -> None:
        if self.active == 0:
            return
        top, below = self.layers[self.active], self.layers[self.active - 1]
        if below.adjust:
            return                    # nothing to merge into; use Flatten instead
        img = apply_mask(below.image, below.mask) if below.has_mask else below.image.copy()
        below.mask = None
        content = self.layer_content(self.active, img) if top.visible else None
        if content is not None:
            content = content.copy()
            p = QPainter(img)
            p.setOpacity(top.opacity)
            p.setCompositionMode(BLEND_MODES.get(top.blend, BLEND_MODES["Normal"])[0])
            p.drawImage(0, 0, content)
            p.end()
        below.image = img
        del self.layers[self.active]
        self.active -= 1

    def flatten(self) -> None:
        img = self.composite()
        self.layers = [Layer("Background", img)]
        self.active = 0

    # ---- selections ---------------------------------------------------------
    def mask(self) -> QImage | None:
        """8-bit mask of the selection (255 = selected), or None when nothing is selected."""
        if self.selection is None:
            return None
        m = QImage(self.width, self.height, QImage.Format_Grayscale8)
        m.fill(0)
        p = QPainter(m)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillPath(self.selection, QColor(255, 255, 255))
        p.end()
        return m

    def clip(self, p: QPainter) -> None:
        if self.selection is not None:
            p.setClipPath(self.selection)

    def invert_selection(self) -> None:
        full = QPainterPath()
        full.addRect(self.rect())
        self.selection = None if self.selection is None else full.subtracted(self.selection)

    def selection_bounds(self) -> QRectF:
        if self.selection is None:
            return self.rect()
        return self.selection.boundingRect().intersected(self.rect())

    def clear_selected(self) -> None:
        img = self.layer.image.copy()
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        if self.selection is None:
            p.fillRect(self.rect(), Qt.transparent)
        else:
            p.fillPath(self.selection, Qt.transparent)
        p.end()
        self.layer.image = img

    def copy_selected(self, merged: bool = False) -> QImage:
        src = self.composite() if merged else self.layer.image
        r = self.selection_bounds().toAlignedRect()
        out = blank(r.width(), r.height())
        p = QPainter(out)
        if self.selection is not None:
            p.setClipPath(self.selection.translated(-r.x(), -r.y()))
        p.drawImage(0, 0, src, r.x(), r.y(), r.width(), r.height())
        p.end()
        return out

    # ---- whole-picture changes -------------------------------------------
    def _each(self, fn) -> None:
        for L in self.layers:
            L.image = fn(L.image)
            if L.mask is not None:
                m = fn(L.mask.convertToFormat(FMT))
                L.mask = m.convertToFormat(QImage.Format_Grayscale8)

    def crop(self, r: QRectF) -> None:
        r = r.toAlignedRect().intersected(self.rect().toAlignedRect())
        if r.isEmpty():
            return
        self._each(lambda im: im.copy(r))
        self.width, self.height = r.width(), r.height()
        self.selection = None

    def resize(self, w: int, h: int, smooth: bool = True) -> None:
        mode = Qt.SmoothTransformation if smooth else Qt.FastTransformation
        self._each(lambda im: im.scaled(w, h, Qt.IgnoreAspectRatio, mode).convertToFormat(FMT))
        self.width, self.height = w, h
        self.selection = None

    def canvas_size(self, w: int, h: int, anchor_x: float = 0.5, anchor_y: float = 0.5) -> None:
        ox, oy = round((w - self.width) * anchor_x), round((h - self.height) * anchor_y)

        def grow(im: QImage) -> QImage:
            out = blank(w, h)
            p = QPainter(out)
            p.drawImage(ox, oy, im)
            p.end()
            return out
        self._each(grow)
        self.width, self.height = w, h
        self.selection = None

    def rotate(self, deg: int) -> None:
        t = QTransform().rotate(deg)
        self._each(lambda im: im.transformed(t).convertToFormat(FMT))
        if deg % 180:
            self.width, self.height = self.height, self.width
        self.selection = None

    def flip(self, horizontal: bool) -> None:
        self._each(lambda im: im.flipped(Qt.Horizontal if horizontal else Qt.Vertical))
        self.selection = None

    def bake_offset(self, L: Layer) -> None:
        if L.dx or L.dy:
            out = blank(self.width, self.height)
            p = QPainter(out)
            p.drawImage(L.dx, L.dy, L.image)
            p.end()
            if L.mask is not None:                     # the mask moves with its layer
                m = gray_mask(self.width, self.height, 0)
                q = QPainter(m)
                q.drawImage(L.dx, L.dy, L.mask)
                q.end()
                L.mask = m
            L.image, L.dx, L.dy = out, 0, 0

    # ---- masks and adjustment layers ---------------------------------------
    def add_mask(self, how: str = "reveal") -> None:
        """how: reveal (all white), hide (all black), selection (white inside the selection)."""
        L = self.layer
        if how == "selection":
            L.mask = mask_from_path(self.width, self.height, self.selection)
        else:
            L.mask = gray_mask(self.width, self.height, 255 if how == "reveal" else 0)
        L.mask_on = True

    def apply_layer_mask(self) -> None:
        L = self.layer
        if L.mask is not None and not L.adjust:
            if L.mask_on:
                L.image = apply_mask(L.image, L.mask)
            L.mask = None

    def add_adjustment(self, name: str, values: dict) -> Layer:
        L = self.add_layer(name.rstrip("…"), blank(1, 1))
        L.adjust = {"name": name, "values": dict(values)}
        L.mask = mask_from_path(self.width, self.height, self.selection)
        return L

    def baked_layers(self) -> list[Layer]:
        """Plain layers that look the same: masks applied, adjustment layers turned into pixels."""
        out = []
        for i, L in enumerate(self.layers):
            if L.adjust:
                below = self.composite(upto=i)
                content = self.layer_content(i, below) or blank(self.width, self.height)
                out.append(Layer(L.name, content.copy(), L.opacity, L.visible, L.blend))
            else:
                img = apply_mask(L.image, L.mask) if L.has_mask else L.image
                out.append(Layer(L.name, img, L.opacity, L.visible, L.blend))
        return out

    # ---- files ---------------------------------------------------------
    def save(self, path: str | Path) -> None:
        path = Path(path)
        if path.suffix.lower() == ".ora":
            return self.save_ora(path)
        meta = {"format": "myphoto", "version": VERSION, "created": _now(), **self.meta,
                "width": self.width, "height": self.height, "modified": _now()}
        stack = {"active": self.active, "layers": []}
        tmp = path.with_suffix(path.suffix + ".tmp")
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, compress_type=zipfile.ZIP_STORED)
            for i, L in enumerate(self.layers):
                f = f"layers/{i}.png"
                z.writestr(f, png_bytes(L.image), compress_type=zipfile.ZIP_STORED)   # PNG is compressed already
                entry = {"name": L.name, "file": f, "opacity": L.opacity, "visible": L.visible, "blend": L.blend}
                if L.mask is not None:
                    entry["mask"] = f"masks/{i}.png"
                    entry["mask_on"] = L.mask_on
                    z.writestr(entry["mask"], png_bytes(L.mask), compress_type=zipfile.ZIP_STORED)
                if L.adjust:
                    entry["adjust"] = L.adjust
                stack["layers"].append(entry)
            z.writestr("meta.json", json.dumps(meta, indent=2), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("stack.json", json.dumps(stack, indent=2), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("preview.png", png_bytes(self.composite()), compress_type=zipfile.ZIP_STORED)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        tmp.replace(path)
        self.meta = meta

    def save_ora(self, path: Path) -> None:
        root = ET.Element("image", w=str(self.width), h=str(self.height), version="0.0.5")
        stack = ET.SubElement(root, "stack")
        tmp = path.with_suffix(path.suffix + ".tmp")
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), "image/openraster", compress_type=zipfile.ZIP_STORED)
            for i, L in enumerate(reversed(self.baked_layers())):    # OpenRaster lists top first
                f = f"data/layer{len(self.layers) - 1 - i}.png"
                z.writestr(f, png_bytes(L.image))
                ET.SubElement(stack, "layer", name=L.name, src=f, x="0", y="0", opacity=f"{L.opacity:.3f}",
                              visibility="visible" if L.visible else "hidden",
                              **{"composite-op": BLEND_MODES.get(L.blend, BLEND_MODES["Normal"])[1]})
            z.writestr("stack.xml", ET.tostring(root, encoding="unicode", xml_declaration=True))
            merged = self.composite()
            z.writestr("mergedimage.png", png_bytes(merged))
            z.writestr("Thumbnails/thumbnail.png",
                       png_bytes(merged.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        tmp.replace(path)

    @classmethod
    def load(cls, path: str | Path) -> "Photo":
        path = Path(path)
        ext = path.suffix.lower()
        if ext in (".myphoto", ".ora"):
            return cls._load_zip(path, ext)
        data = path.read_bytes()
        return cls.from_image(read_image(data))

    @classmethod
    def _load_zip(cls, path: Path, ext: str) -> "Photo":
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise PhotoError(f"Not a {ext} file: {exc}") from exc
        with z:
            names = set(z.namelist())
            for info in z.infolist():
                if info.file_size > MAX_MEMBER:
                    raise PhotoError(f"{info.filename} is too large")
            mt = z.read("mimetype").decode(errors="replace").strip() if "mimetype" in names else ""

            def member(name: str) -> bytes:
                name = str(PurePosixPath(name.replace("\\", "/")))
                if name.startswith(("/", "..")) or "/../" in name or name not in names:
                    raise PhotoError(f"Missing or unsafe layer file {name!r}")
                return z.read(name)

            if ext == ".myphoto":
                if mt != MIMETYPE:
                    raise PhotoError("Not a .myphoto file (missing or wrong mimetype)")
                meta = json.loads(z.read("meta.json")) if "meta.json" in names else {}
                if int(meta.get("version", 1)) > VERSION:
                    raise PhotoError("This picture was made by a newer Future Photo")
                stack = json.loads(z.read("stack.json"))
                w, h = int(meta["width"]), int(meta["height"])
                if w * h > MAX_PIXELS or w < 1 or h < 1:
                    raise PhotoError("Bad picture size")
                p = cls(w, h, meta=meta)
                from . import filters as F
                for d in stack.get("layers", []):
                    img = read_image(member(d["file"]))
                    adj = d.get("adjust")
                    if not (isinstance(adj, dict) and adj.get("name") in F.ADJUSTMENTS):
                        adj = None
                        img = _fit(img, w, h)
                    else:
                        adj = {"name": adj["name"], "values": {str(k): float(v) for k, v in
                                                               dict(adj.get("values", {})).items()}}
                    L = Layer(str(d.get("name", "Layer")), img, float(d.get("opacity", 1)),
                              bool(d.get("visible", True)),
                              d.get("blend") if d.get("blend") in BLEND_MODES else "Normal", adjust=adj)
                    if d.get("mask"):
                        m = read_image(member(d["mask"])).convertToFormat(QImage.Format_Grayscale8)
                        if m.width() != w or m.height() != h:
                            full = gray_mask(w, h, 0)
                            q = QPainter(full)
                            q.drawImage(0, 0, m)
                            q.end()
                            m = full
                        L.mask, L.mask_on = m, bool(d.get("mask_on", True))
                    p.layers.append(L)
                p.active = min(max(0, int(stack.get("active", 0))), max(0, len(p.layers) - 1))
            else:
                if mt != "image/openraster":
                    raise PhotoError("Not an OpenRaster file")
                root = ET.fromstring(z.read("stack.xml"))
                w, h = int(root.get("w")), int(root.get("h"))
                if w * h > MAX_PIXELS or w < 1 or h < 1:
                    raise PhotoError("Bad picture size")
                p = cls(w, h)
                for el in reversed(list(root.iter("layer"))):           # bottom first
                    src = read_image(member(el.get("src", "")))
                    img = blank(w, h)
                    q = QPainter(img)
                    q.drawImage(int(float(el.get("x", 0))), int(float(el.get("y", 0))), src)
                    q.end()
                    p.layers.append(Layer(el.get("name", "Layer"), img, float(el.get("opacity", 1)),
                                          el.get("visibility", "visible") != "hidden",
                                          ORA_TO_BLEND.get(el.get("composite-op", "svg:src-over"), "Normal")))
                p.active = len(p.layers) - 1
        if not p.layers:
            p.layers.append(Layer("Background", blank(p.width, p.height, QColor("white"))))
        return p

    def export(self, path: str | Path, quality: int = 90) -> None:
        path = Path(path)
        ext = path.suffix.lower()
        flat_bg = QColor("white") if ext in (".jpg", ".jpeg", ".bmp") else None
        img = self.composite(background=flat_bg)
        if ext in (".jpg", ".jpeg", ".bmp"):
            img = img.convertToFormat(QImage.Format_RGB32)
        if not img.save(str(path), None, quality):
            raise PhotoError(f"Could not save {path.name}")


def _fit(img: QImage, w: int, h: int) -> QImage:
    if img.width() == w and img.height() == h:
        return img
    out = blank(w, h)
    p = QPainter(out)
    p.drawImage(0, 0, img)
    p.end()
    return out


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def ellipse_path(r: QRectF) -> QPainterPath:
    p = QPainterPath()
    p.addEllipse(r)
    return p


def rect_path(r: QRectF) -> QPainterPath:
    p = QPainterPath()
    p.addRect(r)
    return p


def poly_path(points: list[QPointF]) -> QPainterPath:
    p = QPainterPath()
    if points:
        p.moveTo(points[0])
        for pt in points[1:]:
            p.lineTo(pt)
        p.closeSubpath()
    return p


def combine(old: QPainterPath | None, new: QPainterPath, mode: str) -> QPainterPath:
    if old is None or mode == "replace":
        return new
    if mode == "add":
        return old.united(new)
    if mode == "subtract":
        return old.subtracted(new)
    return old.intersected(new)

