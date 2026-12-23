"""Hardware, devices and drivers: what's in the PC, which driver runs each part, and what's missing."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .system import Runner, helper_cmd

GPU_CLASSES = {"0300", "0302", "0380"}
KIND = {"01": "Storage", "02": "Network", "03": "Graphics", "04": "Sound and video", "0c": "USB and ports",
        "06": "System", "08": "System", "11": "Signal processing", "0d": "Wireless", "05": "Memory",
        "09": "Input", "0b": "Processor", "10": "Encryption", "12": "Accelerator", "13": "Instrumentation"}
VENDORS = {"10de": "NVIDIA", "1002": "AMD", "8086": "Intel", "15ad": "VMware", "80ee": "VirtualBox",
           "1af4": "Virtio", "1234": "QEMU", "1414": "Microsoft"}
NVIDIA_PACKAGES = ["nvidia-driver", "firmware-misc-nonfree", "linux-headers-amd64"]


@dataclass
class Device:
    slot: str
    cls: str                      # 4-hex PCI class, e.g. 0300
    title: str                    # "VGA compatible controller"
    name: str                     # "Intel Corporation UHD Graphics 630"
    vendor_id: str = ""
    device_id: str = ""
    driver: str = ""              # kernel driver in use
    modules: list[str] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return KIND.get(self.cls[:2], "Other")

    @property
    def vendor(self) -> str:
        return VENDORS.get(self.vendor_id, self.name.split()[0] if self.name else "")

    @property
    def is_gpu(self) -> bool:
        return self.cls in GPU_CLASSES


LINE = re.compile(r"^(\S+) (.+?) \[([0-9a-f]{4})\]: (.+?)(?: \[([0-9a-f]{4}):([0-9a-f]{4})\])?(?: \(rev [0-9a-f]+\))?$")


def parse_lspci(text: str) -> list[Device]:
    """Parse `lspci -nnk`."""
    devs: list[Device] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if not line.startswith(("\t", " ")):
            m = LINE.match(line.strip())
            if m:
                devs.append(Device(m.group(1), m.group(3), m.group(2), m.group(4).strip(),
                                   m.group(5) or "", m.group(6) or ""))
            continue
        if not devs:
            continue
        key, _, value = line.strip().partition(":")
        if key == "Kernel driver in use":
            devs[-1].driver = value.strip()
        elif key == "Kernel modules":
            devs[-1].modules = [x.strip() for x in value.split(",") if x.strip()]
    return devs


@dataclass
class UsbDevice:
    bus: str
    ident: str
    name: str


def parse_lsusb(text: str) -> list[UsbDevice]:
    out = []
    for line in text.splitlines():
        m = re.match(r"^Bus (\d+) Device \d+: ID ([0-9a-f]{4}:[0-9a-f]{4}) ?(.*)$", line.strip())
        if m and not m.group(2).startswith("1d6b:"):          # skip the computer's own root hubs
            out.append(UsbDevice(m.group(1), m.group(2), m.group(3).strip() or "Unknown device"))
    return out


@dataclass
class Disk:
    name: str
    size: str
    model: str
    kind: str                     # SSD, Hard disk, USB drive, NVMe SSD


def parse_lsblk(text: str) -> list[Disk]:
    try:
        rows = json.loads(text).get("blockdevices") or []
    except (ValueError, AttributeError):
        return []
    disks = []
    for d in rows:
        if d.get("type") != "disk" or str(d.get("name", "")).startswith(("zram", "loop", "ram")):
            continue
        tran = (d.get("tran") or "").lower()
        rota = d.get("rota") in (True, "1", 1)
        kind = ("USB drive" if tran == "usb" else "NVMe SSD" if tran == "nvme" or str(d["name"]).startswith("nvme")
                else "Hard disk" if rota else "SSD")
        disks.append(Disk(str(d.get("name")), str(d.get("size") or ""), (d.get("model") or "").strip() or "Disk", kind))
    return disks


def parse_glxinfo(text: str) -> dict[str, str]:
    keys = {"OpenGL renderer string": "renderer", "OpenGL version string": "opengl",
            "Accelerated": "accelerated"}
    out = {}
    for line in text.splitlines():
        k, _, v = line.strip().partition(":")
        if k in keys:
            out[keys[k]] = v.strip()
    return out


@dataclass
class Hardware:
    pci: list[Device]
    usb: list[UsbDevice]
    disks: list[Disk]
    graphics: dict[str, str]

    @property
    def gpus(self) -> list[Device]:
        return [d for d in self.pci if d.is_gpu]

    @property
    def missing_drivers(self) -> list[Device]:
        # bridges and host parts never need a driver of their own
        return [d for d in self.pci if not d.driver and d.cls[:2] not in ("06", "08", "05", "0b")]

    @property
    def nvidia_needs_driver(self) -> bool:
        return any(g.vendor_id == "10de" and g.driver != "nvidia" for g in self.gpus)


def read_hardware(r: Runner) -> Hardware:
    _c, pci = r.run(["lspci", "-nnk"], timeout=30)
    _c, usb = r.run(["lsusb"], timeout=30)
    _c, blk = r.run(["lsblk", "-J", "-d", "-o", "NAME,SIZE,MODEL,TYPE,TRAN,ROTA"], timeout=30)
    code, glx = r.run(["glxinfo", "-B"], timeout=30) if r.have("glxinfo") else (1, "")
    return Hardware(parse_lspci(pci), parse_lsusb(usb), parse_lsblk(blk), parse_glxinfo(glx) if code == 0 else {})


def driver_text(d: Device) -> str:
    if d.driver:
        return d.driver
    if d.modules:
        return "Available, not loaded (" + ", ".join(d.modules) + ")"
    return "No driver"


def install_nvidia_cmd() -> list[str]:
    return helper_cmd("driver", "nvidia")
