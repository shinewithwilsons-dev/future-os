"""Future OS Plymouth theme images (sunrise mark, wordmark, progress bar, password box)."""
import sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter
out = sys.argv[1]
B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SUN = (255, 170, 72); LINES = [(255, 200, 120), (255, 140, 60), (230, 90, 70)]
ACCENT = (242, 107, 58)   # Sunrise #f26b3a

def mark(r, name):
    w, h = int(r * 3.4), int(r * 2.1)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    cx, cy = w // 2, int(r * 1.05)
    d.pieslice([cx - r, cy - r, cx + r, cy + r], 180, 360, fill=SUN)
    for i, (k, c) in enumerate(zip((1.5, 1.15, 0.8), LINES)):
        y = cy + int(r * 0.18) + i * int(r * 0.28)
        d.rounded_rectangle([cx - r * k, y, cx + r * k, y + int(r * 0.14)], radius=int(r * 0.07), fill=c)
    glow = img.filter(ImageFilter.GaussianBlur(r * 0.25))
    base = Image.new("RGBA", img.size, (0, 0, 0, 0)); base.alpha_composite(glow); base.alpha_composite(img)
    base.save(f"{out}/{name}")

def text(t, size, font, colour, name):
    f = ImageFont.truetype(font, size); d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    x0, y0, x1, y1 = d0.textbbox((0, 0), t, font=f)
    img = Image.new("RGBA", (x1 - x0 + 8, y1 - y0 + 8), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((4 - x0, 4 - y0), t, font=f, fill=colour); img.save(f"{out}/{name}")

def bar(w, h, colour, name):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill=colour); img.save(f"{out}/{name}")

mark(70, "logo.png")
text("Future OS", 46, B, (240, 244, 255, 255), "wordmark.png")
bar(260, 6, (255, 255, 255, 40), "progress_bg.png")
bar(260, 6, ACCENT + (255,), "progress.png")
img = Image.new("RGBA", (340, 46), (0, 0, 0, 0))
ImageDraw.Draw(img).rounded_rectangle([1, 1, 338, 44], radius=10, fill=(255, 255, 255, 28), outline=(255, 255, 255, 90), width=2)
img.save(f"{out}/entry.png")
img = Image.new("RGBA", (12, 12), (0, 0, 0, 0)); ImageDraw.Draw(img).ellipse([0, 0, 11, 11], fill=(240, 244, 255, 255)); img.save(f"{out}/bullet.png")
