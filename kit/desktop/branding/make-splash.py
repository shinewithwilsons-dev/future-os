import sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter
out = sys.argv[1]
B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

def make(w, h, name, tagline=True, top=False):
    k = -0.20 if top else 0.0
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):  # deep navy to indigo, top to bottom
        t = y / h
        c = (int(8 + 18 * t), int(14 + 10 * t), int(38 + 40 * t))
        for x in range(w):
            px[x, y] = c
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    cx, cy, r = w // 2, int(h * (0.50 + k)), int(h * 0.22)
    g.ellipse([cx - 2 * r, cy - r, cx + 2 * r, cy + r * 2], fill=(255, 140, 60, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(h // 12))
    img.paste(glow, (0, 0), glow)
    d = ImageDraw.Draw(img)
    # Logo: a rising sun (half disc) with three horizon lines, the "Dawn" mark
    lr = int(h * 0.075)
    ly = int(h * (0.40 + k))
    d.pieslice([cx - lr, ly - lr, cx + lr, ly + lr], 180, 360, fill=(255, 170, 70))
    for i, (dw, col) in enumerate([(1.5, (255, 200, 120)), (1.15, (255, 140, 60)), (0.8, (230, 90, 70))]):
        yy = ly + int(lr * 0.18) + i * int(lr * 0.28)
        hw = int(lr * dw)
        d.rounded_rectangle([cx - hw, yy, cx + hw, yy + max(2, lr // 8)], radius=lr // 16, fill=col)
    f = ImageFont.truetype(B, int(h * 0.075))
    text = "Future OS"
    tw = d.textlength(text, font=f)
    d.text((cx - tw / 2, int(h * (0.53 + k))), text, font=f, fill=(240, 244, 255))
    if tagline:
        f2 = ImageFont.truetype(R, int(h * 0.028))
        t2 = "fast · secure · yours"
        d.text((cx - d.textlength(t2, font=f2) / 2, int(h * (0.64 + k))), t2, font=f2, fill=(160, 175, 210))
    img.save(f"{out}/{name}")

make(1920, 1080, "wallpaper-1920x1080.png")
make(1920, 1080, "grub-splash-1920x1080.png", top=True)
make(640, 480, "isolinux-splash-640x480.png", top=True, tagline=False)
make(256, 256, "future-os-logo-256.png", tagline=False)


def banner(w, h, name):
    """Installer header banner: logo mark left, name beside it."""
    img = Image.new("RGB", (w, h))
    px = img.load()
    for x in range(w):
        t = x / w
        c = (int(10 + 20 * t), int(16 + 8 * t), int(40 + 36 * t))
        for y in range(h):
            px[x, y] = c
    d = ImageDraw.Draw(img)
    lr = int(h * 0.30)
    cx, ly = int(h * 0.75), int(h * 0.52)
    d.pieslice([cx - lr, ly - lr, cx + lr, ly + lr], 180, 360, fill=(255, 170, 70))
    for i, (dw, col) in enumerate([(1.5, (255, 200, 120)), (1.15, (255, 140, 60)), (0.8, (230, 90, 70))]):
        yy = ly + int(lr * 0.18) + i * int(lr * 0.28)
        hw = int(lr * dw)
        d.rectangle([cx - hw, yy, cx + hw, yy + max(2, lr // 8)], fill=col)
    f = ImageFont.truetype(B, int(h * 0.42))
    d.text((int(h * 1.45), int(h * 0.22)), "Future OS", font=f, fill=(240, 244, 255))
    f2 = ImageFont.truetype(R, int(h * 0.22))
    d.text((w - int(h * 0.3) - d.textlength("Installer", font=f2), int(h * 0.40)), "Installer", font=f2, fill=(160, 175, 210))
    img.save(f"{out}/{name}")


banner(800, 75, "installer-banner-800x75.png")
