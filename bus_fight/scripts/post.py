"""Post-process rendered frames: anime-style impact frames, speed lines, camera shake,
flashes, comic SFX text, title / K.O. cards, vignette + grain.

    python post.py <project_dir>
"""
import json, math, os, random, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageEnhance

PROJ = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
SRC = os.path.join(PROJ, "render", "frames")
DST = os.path.join(PROJ, "render", "post")
os.makedirs(DST, exist_ok=True)
meta = json.load(open(os.path.join(PROJ, "render", "meta.json")))
END = meta["end"]
W, H = 1280, 720
font = lambda s: ImageFont.load_default(size=s)

SFX = {"land": "THOOM!", "kick": "WHAM!!", "punch": "POW!!!", "screen": "CRASH!!"}
SHAKE = {"land": 10, "kick": 22, "punch": 34, "screen": 30}
impacts = {d["frame"]: d for d in meta["impacts"]}


def speed_lines(cx, cy, seed, color, n=90, inner=0.18):
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    R = math.hypot(W, H)
    for _ in range(n):
        a = rnd.uniform(0, 2 * math.pi)
        r0 = R * rnd.uniform(inner, inner + 0.25)
        wdt = rnd.uniform(0.004, 0.02)
        p0 = (cx + math.cos(a) * r0, cy + math.sin(a) * r0)
        p1 = (cx + math.cos(a - wdt) * R, cy + math.sin(a - wdt) * R)
        p2 = (cx + math.cos(a + wdt) * R, cy + math.sin(a + wdt) * R)
        d.polygon([p0, p1, p2], fill=color)
    return layer


def impact_frame(img, k, d):
    """k-th frame of an impact: stark high-contrast stylised frames."""
    cx, cy = d["uv"][0] * W, d["uv"][1] * H
    g = ImageOps.grayscale(img)
    g = ImageOps.autocontrast(g, cutoff=2)
    edges = g.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 40 else 0)
    if k == 0:   # inverted: white world, black silhouettes, black speed lines
        bw = g.point(lambda v: 0 if v < 70 else 255).convert("RGB")
        out = ImageOps.invert(bw)
        out.paste((0, 0, 0), mask=edges)
        out = Image.alpha_composite(out.convert("RGBA"), speed_lines(cx, cy, d["frame"], (0, 0, 0, 255))).convert("RGB")
    elif k == 1:  # black world, white shapes, red burst
        bw = g.point(lambda v: 255 if v < 70 else 0).convert("RGB")
        out = bw
        out = Image.alpha_composite(out.convert("RGBA"), speed_lines(cx, cy, d["frame"] + 1, (255, 255, 255, 255), 120, 0.12)).convert("RGB")
        burst = Image.new("L", (W, H), 0)
        ImageDraw.Draw(burst).ellipse([cx - 140, cy - 140, cx + 140, cy + 140], fill=255)
        out.paste((230, 20, 30), mask=burst.filter(ImageFilter.GaussianBlur(30)))
    elif k == 2:  # red / black duotone
        lum = np.asarray(g, dtype=np.float32) / 255
        rgb = np.stack([lum * 255, lum * 40, lum * 35], -1)
        out = Image.fromarray(rgb.astype(np.uint8))
        out = Image.alpha_composite(out.convert("RGBA"), speed_lines(cx, cy, d["frame"] + 2, (255, 230, 200, 200), 60, 0.25)).convert("RGB")
    else:         # white-out flash
        out = Image.blend(img, Image.new("RGB", (W, H), "white"), 0.75)
    return out


def shake_offset(f):
    dx = dy = 0.0
    for fi, d in impacts.items():
        t = f - (fi + d["dur"])
        if 0 <= t < 14:
            a = SHAKE[d["kind"]] * (1 - t / 14) ** 2
            rnd = random.Random(f * 31 + fi)
            dx += rnd.uniform(-a, a); dy += rnd.uniform(-a, a)
    return dx, dy


def apply_shake(img, dx, dy):
    if not dx and not dy: return img
    z = 1.06
    big = img.resize((int(W * z), int(H * z)), Image.BICUBIC)
    ox = (big.width - W) / 2 + dx; oy = (big.height - H) / 2 + dy
    return big.crop((int(ox), int(oy), int(ox) + W, int(oy) + H))


def comic_text(img, txt, cx, cy, t, size=120, color=(255, 210, 0), angle=-8):
    s = 1.0 + 0.5 * max(0, 1 - t / 3)  # pops in then settles
    fnt = font(int(size * s))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text((W / 2, H / 2), txt, font=fnt, fill=color + (255,), anchor="mm", stroke_width=int(10 * s), stroke_fill=(0, 0, 0, 255))
    layer = layer.rotate(angle, center=(W / 2, H / 2), resample=Image.BICUBIC)
    off = (int(cx - W / 2), int(cy - H / 2))
    shifted = Image.new("RGBA", (W, H), (0, 0, 0, 0)); shifted.paste(layer, off, layer)
    return Image.alpha_composite(img.convert("RGBA"), shifted).convert("RGB")


# vignette + grain (precomputed)
yy, xx = np.mgrid[0:H, 0:W]
vig = 1 - 0.35 * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) ** 1.2
vig = np.clip(vig, 0.45, 1)[..., None].astype(np.float32)
rng = np.random.default_rng(0)

prev = None
for f in range(1, END + 1):
    p = os.path.join(SRC, f"f_{f:04d}.png")
    img = Image.open(p).convert("RGB") if os.path.exists(p) and os.path.getsize(p) > 0 else prev
    prev = img
    out = img

    # impact frames
    for fi, d in impacts.items():
        if fi <= f < fi + d["dur"]:
            out = impact_frame(img, f - fi, d)
    # voxel-swap flash
    for fl in meta["flashes"]:
        if fl <= f < fl + 4:
            out = Image.blend(out, Image.new("RGB", (W, H), (255, 255, 240)), [0.85, 0.55, 0.3, 0.12][f - fl])

    out = ImageEnhance.Contrast(out).enhance(1.04)
    a = np.asarray(out, dtype=np.float32) * vig + rng.normal(0, 3.0, (H, W, 1))
    out = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    out = apply_shake(out, *shake_offset(f))

    # comic SFX text right after each impact
    for fi, d in impacts.items():
        t = f - fi
        if 0 <= t < d["dur"] + 12:
            cx = min(max(d["uv"][0] * W + 120, 260), W - 260); cy = min(max(d["uv"][1] * H - 140, 110), H - 110)
            col = (255, 255, 255) if t < d["dur"] else (255, 210, 0)
            out = comic_text(out, SFX[d["kind"]], cx, cy, t, size=110 if d["kind"] != "land" else 80,
                             color=col, angle=-10 if fi % 2 else 8)

    # title card (fades out) and ending
    if f <= 54:
        al = 1.0 if f < 36 else 1 - (f - 36) / 18
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
        d.rectangle([0, H - 150, W, H - 40], fill=(0, 0, 0, int(150 * al)))
        d.text((60, H - 142), "BUS  vs  STICKMAN", font=font(64), fill=(255, 170, 20, int(255 * al)),
               stroke_width=4, stroke_fill=(0, 0, 0, int(255 * al)))
        d.text((64, H - 70), "Round 1  -  Desktop Arena", font=font(26), fill=(255, 255, 255, int(255 * al)))
        out = Image.alpha_composite(out.convert("RGBA"), lay).convert("RGB")
    if 402 <= f:
        t = f - 402
        out = comic_text(out, "K.O.!", W / 2, H / 2 - 60, t, size=190, color=(230, 30, 30), angle=-6)
        if t > 8:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(lay).text((W / 2, H / 2 + 90), "STICKMAN WINS", font=font(54), fill=(255, 255, 255, 255),
                                     anchor="mm", stroke_width=5, stroke_fill=(0, 0, 0, 255))
            out = Image.alpha_composite(out.convert("RGBA"), lay).convert("RGB")
    if f > END - 16:
        out = Image.blend(out, Image.new("RGB", (W, H)), (f - (END - 16)) / 16)

    out.save(os.path.join(DST, f"p_{f:04d}.png"))
print("post done")
