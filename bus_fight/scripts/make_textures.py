"""Generate the desktop-wallpaper screen textures (normal + cracked) with PIL.

The look is a generic "Windows-style" desktop: sky, clouds, rolling green hill,
icons, a taskbar. It is drawn from scratch (no copyrighted wallpaper or logos).
"""
import math, os, random, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "textures")
W, H = 1920, 1080
random.seed(7)


def font(sz):
    return ImageFont.load_default(size=sz)


def wallpaper():
    y = np.linspace(0, 1, H)[:, None]
    top = np.array([18, 70, 190]); hor = np.array([150, 200, 255])
    sky = top + (hor - top) * (y ** 0.8)[..., None]
    img = np.broadcast_to(sky, (H, W, 3)).astype(np.float32).copy()
    im = Image.fromarray(img.astype(np.uint8))

    # clouds: soft blurred blobs
    cl = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(cl)
    for _ in range(26):
        cx, cy = random.randint(-100, W + 100), random.randint(40, 520)
        for _ in range(7):
            rx, ry = random.randint(60, 170), random.randint(25, 60)
            ox, oy = random.randint(-150, 150), random.randint(-25, 25)
            d.ellipse([cx + ox - rx, cy + oy - ry, cx + ox + rx, cy + oy + ry], fill=random.randint(150, 230))
    cl = cl.filter(ImageFilter.GaussianBlur(28))
    im = Image.composite(Image.new("RGB", (W, H), (250, 252, 255)), im, cl)

    # rolling hill
    hill = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(hill)
    pts = [(x, 700 - 170 * math.sin(math.pi * x / W * 0.95 + 0.15) + 25 * math.sin(x / 140)) for x in range(0, W + 1, 8)]
    d.polygon(pts + [(W, H), (0, H)], fill=255)
    hill = hill.filter(ImageFilter.GaussianBlur(2))
    g = np.linspace(0, 1, H)[:, None, None]
    grass = (np.array([95, 190, 50]) * (1 - g) + np.array([20, 95, 15]) * g)
    noise = np.random.default_rng(1).normal(0, 6, (H, W, 1))
    grass = np.clip(np.broadcast_to(grass, (H, W, 3)) + noise, 0, 255).astype(np.uint8)
    im = Image.composite(Image.fromarray(grass), im, hill)
    # sun-light sheen on the hill crest
    sheen = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sheen).ellipse([500, 480, 1500, 760], fill=70)
    sheen = Image.composite(sheen.filter(ImageFilter.GaussianBlur(90)), Image.new("L", (W, H), 0), hill)
    im = Image.composite(Image.new("RGB", (W, H), (210, 255, 120)), im, sheen)

    d = ImageDraw.Draw(im, "RGBA")
    # desktop icons
    icons = [("This PC", (70, 140, 230)), ("Recycle Bin", (200, 200, 210)), ("BUS.exe", (255, 170, 20)),
             ("stickman.exe", (30, 30, 30)), ("Paint", (230, 60, 90))]
    for i, (name, col) in enumerate(icons):
        x, y = 40, 30 + i * 130
        d.rounded_rectangle([x + 10, y, x + 80, y + 70], 12, fill=col + (255,), outline=(255, 255, 255, 200), width=3)
        d.text((x + 45, y + 92), name, font=font(20), fill=(255, 255, 255), anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
    # a window
    wx, wy, ww, wh = 1280, 90, 560, 340
    d.rounded_rectangle([wx + 8, wy + 8, wx + ww + 8, wy + wh + 8], 10, fill=(0, 0, 0, 70))
    d.rounded_rectangle([wx, wy, wx + ww, wy + wh], 10, fill=(240, 242, 248, 255))
    d.rounded_rectangle([wx, wy, wx + ww, wy + 44], 10, fill=(40, 90, 200, 255))
    d.rectangle([wx, wy + 30, wx + ww, wy + 44], fill=(40, 90, 200, 255))
    d.text((wx + 16, wy + 22), "BUS_FIGHT.exe", font=font(22), fill="white", anchor="lm")
    for k, c in enumerate([(240, 200, 40), (60, 200, 80), (230, 60, 50)]):
        d.ellipse([wx + ww - 110 + k * 32, wy + 12, wx + ww - 90 + k * 32, wy + 32], fill=c)
    d.text((wx + 30, wy + 80), "Loading round 1 ...", font=font(26), fill=(30, 30, 40))
    d.rectangle([wx + 30, wy + 130, wx + ww - 30, wy + 160], outline=(80, 80, 90), width=2)
    d.rectangle([wx + 34, wy + 134, wx + 34 + int((ww - 68) * 0.72), wy + 156], fill=(40, 200, 90))
    d.text((wx + 30, wy + 200), "BUS  vs  STICKMAN", font=font(44), fill=(220, 60, 30))
    # taskbar
    d.rectangle([0, H - 64, W, H], fill=(20, 40, 110, 235))
    d.rectangle([0, H - 64, W, H - 60], fill=(90, 140, 240, 255))
    d.rounded_rectangle([0, H - 60, 170, H], 18, fill=(50, 170, 60, 255))
    d.ellipse([16, H - 48, 48, H - 16], fill=(255, 255, 255, 230))
    d.text((60, H - 32), "start", font=font(30), fill="white", anchor="lm", stroke_width=1, stroke_fill=(0, 60, 0))
    for k in range(4):
        d.rounded_rectangle([200 + k * 70, H - 54, 255 + k * 70, H - 10], 8, fill=(255, 255, 255, 40))
    d.rectangle([W - 200, H - 60, W, H], fill=(30, 80, 190, 255))
    d.text((W - 100, H - 32), "12:42 PM", font=font(26), fill="white", anchor="mm")
    return im.convert("RGB")


def cracked(base, cx, cy):
    im = base.copy()
    # glitch: shift horizontal bands, colour channel split
    a = np.array(im)
    rng = np.random.default_rng(3)
    for _ in range(14):
        y0 = rng.integers(0, H - 40); hgt = rng.integers(4, 40); sh = rng.integers(-80, 80)
        a[y0:y0 + hgt] = np.roll(a[y0:y0 + hgt], sh, axis=1)
    a[..., 0] = np.roll(a[..., 0], 6, axis=1)
    a[..., 2] = np.roll(a[..., 2], -6, axis=1)
    im = Image.fromarray(a)
    d = ImageDraw.Draw(im, "RGBA")
    # crack web
    rnd = random.Random(11)
    for i in range(22):
        ang = i / 22 * 2 * math.pi + rnd.uniform(-0.12, 0.12)
        x, y = cx, cy
        length = rnd.uniform(250, 1100)
        steps = 14
        for s in range(steps):
            ang += rnd.uniform(-0.25, 0.25)
            nx, ny = x + math.cos(ang) * length / steps, y + math.sin(ang) * length / steps
            wdt = max(1, int(7 * (1 - s / steps)))
            d.line([(x, y), (nx, ny)], fill=(255, 255, 255, 230), width=wdt)
            d.line([(x + 2, y + 2), (nx + 2, ny + 2)], fill=(0, 0, 0, 160), width=max(1, wdt - 2))
            x, y = nx, ny
    for r in (60, 130, 220, 330):
        pts = []
        for k in range(23):
            t = k / 22 * 2 * math.pi
            rr = r * rnd.uniform(0.8, 1.2)
            pts.append((cx + math.cos(t) * rr, cy + math.sin(t) * rr))
        d.line(pts, fill=(255, 255, 255, 170), width=2)
    d.ellipse([cx - 45, cy - 45, cx + 45, cy + 45], fill=(10, 10, 10, 230))
    # error dialog
    bx, by = 1180, 520
    d.rectangle([bx + 8, by + 8, bx + 628, by + 238], fill=(0, 0, 0, 90))
    d.rectangle([bx, by, bx + 620, by + 230], fill=(236, 236, 240, 255), outline=(40, 40, 60), width=2)
    d.rectangle([bx, by, bx + 620, by + 42], fill=(200, 40, 40, 255))
    d.text((bx + 14, by + 21), "BUS.exe - Fatal Error", font=font(22), fill="white", anchor="lm")
    d.ellipse([bx + 24, by + 70, bx + 84, by + 130], fill=(220, 40, 40))
    d.text((bx + 54, by + 100), "X", font=font(38), fill="white", anchor="mm")
    d.text((bx + 110, by + 72), "BUS.exe has stopped working.", font=font(26), fill=(20, 20, 30))
    d.text((bx + 110, by + 112), "A stickman punched it into the screen.", font=font(20), fill=(60, 60, 70))
    d.rectangle([bx + 470, by + 170, bx + 600, by + 210], fill=(225, 225, 230), outline=(60, 60, 90), width=2)
    d.text((bx + 535, by + 190), "OK", font=font(22), fill=(20, 20, 30), anchor="mm")
    return im


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    wp = wallpaper()
    wp.save(os.path.join(OUT, "desktop.png"))
    # impact point on screen (matches bus impact position in the scene)
    u, v = (-3 + 16) / 32, (9.5 - 1.3) / 18  # screen spans z 1.3..19.3
    cracked(wp, int(u * W), int((1 - v) * H)).save(os.path.join(OUT, "desktop_cracked.png"))
    print("textures written to", OUT)
