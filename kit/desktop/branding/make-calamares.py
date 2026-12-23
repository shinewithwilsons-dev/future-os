"""Future OS installer (Calamares) images: welcome banner and slideshow slides."""
import sys
from PIL import Image, ImageDraw, ImageFont
out = sys.argv[1]
B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"; R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SUN = (255, 170, 72); LINES = [(255, 200, 120), (255, 140, 60), (230, 90, 70)]
def bg(w, h):
    img = Image.new("RGB", (w, h)); px = img.load()
    for y in range(h):
        t = y / h
        for x in range(w):
            px[x, y] = (int(10 + 16 * t), int(16 + 8 * t), int(40 + 52 * t))
    return img
def mark(d, cx, cy, r):
    d.pieslice([cx - r, cy - r, cx + r, cy + r], 180, 360, fill=SUN)
    for i, (k, c) in enumerate(zip((1.5, 1.15, 0.8), LINES)):
        y = cy + int(r * 0.18) + i * int(r * 0.28)
        d.rounded_rectangle([cx - r * k, y, cx + r * k, y + int(r * 0.14)], radius=int(r * 0.07), fill=c)
def centred(d, w, y, text, size, font, fill):
    f = ImageFont.truetype(font, size); d.text(((w - d.textlength(text, font=f)) / 2, y), text, font=f, fill=fill)
img = bg(600, 300); d = ImageDraw.Draw(img); mark(d, 300, 120, 60)
centred(d, 600, 200, "Welcome to Future OS", 34, B, (240, 244, 255)); img.save(f"{out}/welcome.png")
slides = [("Your files stay private", "Your disk is encrypted. Only your password unlocks it."),
          ("Protected from day one", "Future Shield scans downloads and USB drives, and locks threats in the Vault."),
          ("Meet Ultron", "Press Meta+Space to ask your assistant. It works offline, too."),
          ("Bring your Windows files", "After install, Future Welcome copies your files and bookmarks from Windows.")]
for i, (title, body) in enumerate(slides, 1):
    img = bg(800, 440); d = ImageDraw.Draw(img); mark(d, 400, 150, 70)
    centred(d, 800, 260, title, 36, B, (240, 244, 255))
    centred(d, 800, 320, body, 18, R, (180, 192, 225)); img.save(f"{out}/slide{i}.png")
