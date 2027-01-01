#!/usr/bin/env python3
"""R11 Design Kit builder (agent A5: packager).

Input : one concept image + a kit spec JSON (zones, crops, copy).
Output: 5 carousel slides (1080x1350 JPEG), a 14-19 s reel (1080x1920 MP4),
        caption.txt and kit.json (sha256 of every file).

All text, labels and the layout plan are drawn by code, never by an image
model, so spelling, phone number and brand details are always exact.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import itertools
import math
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

W, H = 1080, 1350          # carousel slide (4:5)
RW, RH, FPS = 1080, 1920, 30   # reel (9:16)
# Reel length per style (founder, 6 Dec 2026: "reel ki length badao"; was 8 s). Each style's motion is
# written for DESIGN_SECS and played over the reel's length; SECS, when set (tests), overrides the length.
# hook_tips (founder, 26 Dec 2026): ~10 s, length set by hook_timeline (longer when a voiceover is on).
# End card (founder, 27 Dec 2026: the 3.5-4 s static end card lost viewers): 1.5 s after the last shot.
REEL_SECS = {"pan": 12.1, "detail_tour": 14.1, "room_360": 16.9, "sketch_reveal": 12.0}
DESIGN_SECS = {"pan": 12.1, "detail_tour": 14.1, "room_360": 16.9, "sketch_reveal": 8.0}
SECS = None
SS = 2                     # supersampling for vector drawing
SLIDES = 5
BUILDER_VERSION = 7   # bump when output changes, so committed kits are rebuilt (2: music, 3: open reel text, 4: six music genres,
#                       5: longer reels, 360 reel, Indian raga music; the hook_tips reel was added without a bump:
#                       the other styles' output did not change; 6: 1.5 s end card; 7: no "Design concept" or
#                       photo credit drawn on slides and reels, founder 1 Jan 2027, and lines balanced when text wraps)

IVORY = (250, 247, 242)
CHAR = (31, 41, 55)
AMBER = (180, 83, 9)
MUTED = (107, 114, 128)
LINE = (214, 207, 196)
WHITE = (255, 255, 255)
UPHOL = (241, 235, 226)
WALNUT_PALE = (214, 186, 158)
STONE_PALE = (233, 224, 209)
RUG = (238, 231, 220)

FONT_DIR = Path("/usr/share/fonts/opentype/inter")


class KitError(Exception):
    pass


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_DIR / f"{name}.otf"
    if not path.exists():
        raise KitError(f"FONT_MISSING:{path.name} (install fonts-inter)")
    return ImageFont.truetype(str(path), size)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------- text helpers ----------
def wrap(draw, text, fnt, width):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=fnt) <= width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            if draw.textlength(word, font=fnt) > width:
                raise KitError(f"WORD_TOO_WIDE:{word}")
            cur = word
    if cur:
        lines.append(cur)
    return balance(draw, lines, fnt, width)


def balance(draw, lines, fnt, width):
    """The same number of lines with the words shared out so the longest line is as short as it can be, so no
    word is left alone on the last line ("Sample flat itna bada kyun lagta / hai?", 30 Dec 2026)."""
    words = " ".join(lines).split()
    n = len(lines)
    if n < 2 or math.comb(len(words) - 1, n - 1) > 3000:
        return lines
    best, best_w = lines, max(draw.textlength(ln, font=fnt) for ln in lines)
    for cuts in itertools.combinations(range(1, len(words)), n - 1):
        parts = [" ".join(words[a:b]) for a, b in zip((0,) + cuts, cuts + (len(words),))]
        w = max(draw.textlength(p, font=fnt) for p in parts)
        if w < best_w - 0.5:
            best, best_w = parts, w
    return best


def block(draw, xy, text, fnt, fill, width, leading=1.28, max_lines=None):
    x, y = xy
    lines = wrap(draw, text, fnt, width)
    if max_lines and len(lines) > max_lines:
        raise KitError(f"TEXT_OVERFLOW:{text[:40]}")
    for line in lines:
        draw.text((x, y), line, font=fnt, fill=fill)
        y += round(fnt.size * leading)
    return y


def tracked(draw, xy, text, fnt, fill, tracking=4):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + tracking
    return x


def tracked_width(draw, text, fnt, tracking=4):
    return sum(draw.textlength(c, font=fnt) + tracking for c in text) - tracking


def footer(draw, spec, n, color=MUTED):
    f = font("Inter-SemiBold", 19)
    tracked(draw, (64, H - 70), spec["brand"]["name"], f, color, 5)
    label = f"{n} / {SLIDES}"
    fm = font("Inter-Medium", 20)
    draw.text((W - 64 - draw.textlength(label, font=fm), H - 72), label, font=fm, fill=color)


def header(draw, eyebrow, title):
    tracked(draw, (64, 64), eyebrow, font("Inter-SemiBold", 21), AMBER, 4)
    return block(draw, (64, 100), title, font("InterDisplay-Light", 58), CHAR, W - 128, 1.15, 2)


# ---------- image helpers ----------
def cover(img, size, focus=(0.5, 0.5)):
    tw, th = size
    sw, sh = img.size
    s = max(tw / sw, th / sh)
    nw, nh = math.ceil(sw * s), math.ceil(sh * s)
    im = img.resize((nw, nh), Image.LANCZOS)
    x, y = round((nw - tw) * focus[0]), round((nh - th) * focus[1])
    return im.crop((x, y, x + tw, y + th))


def rounded(img, r):
    mask = Image.new("L", (img.width * SS, img.height * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), r * SS, fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask.resize(img.size, Image.LANCZOS))
    return out


def median_hex(img, box):
    rgb = tuple(int(v) for v in ImageStat.Stat(img.crop(tuple(box)).convert("RGB")).median)
    return rgb, "#%02X%02X%02X" % rgb


def check_box(img, box, what):
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= img.width and 0 <= y0 < y1 <= img.height):
        raise KitError(f"BOX_OUTSIDE_IMAGE:{what}")


# ---------- slide 1: hero ----------
def slide_hero(src, spec):
    s = Image.new("RGB", (W, H), IVORY)
    s.paste(cover(src, (W, 1080)), (0, 0))
    d = ImageDraw.Draw(s)
    hero = spec["hero"]
    tracked(d, (64, 1112), hero["eyebrow"], font("Inter-SemiBold", 20), AMBER, 4)
    brand = spec["brand"]["name"]
    fb = font("Inter-SemiBold", 20)
    tracked(d, (W - 64 - tracked_width(d, brand, fb, 5), 1112), brand, fb, CHAR, 5)
    d.text((64, 1142), hero["title"], font=font("InterDisplay-Light", 66), fill=CHAR)
    block(d, (64, 1228), hero["subtitle"], font("Inter-Regular", 25), MUTED, W - 128, 1.25, 1)
    fs = font("Inter-SemiBold", 22)
    label = "Swipe  →"
    d.text((W - 64 - d.textlength(label, font=fs), H - 56), label, font=fs, fill=AMBER)
    return s


# ---------- concept drawing (code-made line art, no AI) ----------
def load_drawing(root: Path, spec: dict, src: Image.Image):
    """The AI line drawing of the render (spec["drawing"]), sized to the render; None if the kit has none.
    The split cover and the sketch_reveal reel need it: the filter-made sketch was rejected (27 Nov 2026)."""
    d = spec.get("drawing")
    if not d:
        return None
    p = root / d["path"]
    if sha256(p) != d["sha256"]:
        raise KitError("DRAWING_SHA256_MISMATCH")
    return Image.open(p).convert("RGB").resize(src.size, Image.LANCZOS)


def pill_label(d, xy, text, fnt, dot=True):
    x, y = xy
    w = d.textlength(text, font=fnt) + (34 if dot else 22)
    d.rounded_rectangle([x, y, x + w, y + 38], radius=19, fill=(255, 255, 255), outline=LINE, width=1)
    if dot:
        d.ellipse([x + 12, y + 14, x + 22, y + 24], fill=AMBER)
    d.text((x + (30 if dot else 11), y + 19), text, font=fnt, fill=CHAR, anchor="lm")
    return w


def slide_cover_split(src, spec, drawing):
    """Cover like a designer's sheet: the render on top, the same view as a line drawing below,
    with the three detail callouts pinned on the drawing."""
    if drawing is None:
        raise KitError("DRAWING_REQUIRED:split cover")
    s = Image.new("RGB", (W, H), IVORY)
    ph = 596
    bw = src.width
    bh = round(bw * ph / W)
    top = round((src.height - bh) * 0.62)
    box = (0, top, bw, top + bh)
    region = src.crop(box)
    s.paste(region.resize((W, ph), Image.LANCZOS), (0, 0))
    s.paste(drawing.crop(box).resize((W, ph), Image.LANCZOS), (0, ph + 8))
    d = ImageDraw.Draw(s)
    fl = font("Inter-SemiBold", 19)
    tag = font("Inter-SemiBold", 17)
    pill_label(d, (28, 26), "THE DESIGN", tag, dot=False)
    pill_label(d, (28, ph + 34), "THE DRAWING", tag, dot=False)
    used = []
    for it in spec["details"]["items"][:3]:
        x0, y0, x1, y1 = it["box"]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if not (box[1] + 30 < cy < box[3] - 30):
            continue
        px = cx / bw * W
        py = ph + 8 + (cy - box[1]) / bh * ph
        ly = min(max(py - 19, ph + 90), ph + 8 + ph - 52)
        while any(abs(ly - u) < 46 for u in used):
            ly += 46
        if ly > ph + 8 + ph - 46:
            continue
        used.append(ly)
        label = it["title"]
        lw = d.textlength(label, font=fl) + 34
        lx = px + 44 if px < W / 2 else px - 44 - lw
        lx = min(max(lx, 16), W - 16 - lw)
        d.line([(px, py), (lx + (0 if lx > px else lw), ly + 19)], fill=AMBER, width=2)
        d.ellipse([px - 7, py - 7, px + 7, py + 7], fill=AMBER, outline=WHITE, width=2)
        pill_label(d, (lx, ly), label, fl)
    y = ph * 2 + 8 + 22
    hero = spec["hero"]
    tracked(d, (64, y), hero["eyebrow"], font("Inter-SemiBold", 18), AMBER, 4)
    ft = fit(d, hero["title"], lambda n: font("InterDisplay-Light", n), 50, W - 128 - 160, 34)
    d.text((64, y + 30), hero["title"], font=ft, fill=CHAR)
    fs = font("Inter-SemiBold", 22)
    label = "Swipe  →"
    d.text((W - 64 - d.textlength(label, font=fs), y + 44), label, font=fs, fill=AMBER)
    return s


# ---------- slide 2: zoning plan ----------
def dashed(draw, pts, color, width, dash, gap):
    carry, on = 0.0, True
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        pos = 0.0
        while pos < seg:
            step = min((dash if on else gap) - carry, seg - pos)
            if on:
                a, b = pos / seg, (pos + step) / seg
                draw.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a),
                           (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)], fill=color, width=width)
            pos += step
            carry += step
            if carry >= (dash if on else gap) - 1e-6:
                carry, on = 0.0, not on


def rot_rect(cx, cy, w, h, ang):
    a = math.radians(ang)
    pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    return [(cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a)) for x, y in pts]


def draw_plan(plan, size):
    pw, ph = size
    c = Image.new("RGB", (pw * SS, ph * SS), IVORY)
    d = ImageDraw.Draw(c)
    mx, top, bot = 40 * SS, 56 * SS, 60 * SS
    rx0, ry0, rx1, ry1 = mx, top, pw * SS - mx, ph * SS - bot
    rw, rh = rx1 - rx0, ry1 - ry0

    def P(nx, ny):
        return rx0 + nx * rw, ry0 + ny * rh

    def R(box):
        (a, b), (c2, d2) = P(box[0], box[1]), P(box[2], box[3])
        return [a, b, c2, d2]

    lw = 2 * SS
    # rug, furniture first; walls on top
    d.rectangle(R(plan["rug"]), fill=RUG, outline=LINE, width=lw)
    ct = R(plan["coffee_table"])
    d.rounded_rectangle(ct, radius=14 * SS, fill=STONE_PALE, outline=CHAR, width=lw)
    sx0, sy0, sx1, sy1 = R(plan["sofa"])
    d.rounded_rectangle([sx0, sy0, sx1, sy1], radius=12 * SS, fill=UPHOL, outline=CHAR, width=lw)
    back = sx0 + (sx1 - sx0) * 0.28
    d.line([back, sy0 + 10 * SS, back, sy1 - 10 * SS], fill=CHAR, width=lw)
    for k in (1, 2):
        yy = sy0 + (sy1 - sy0) * k / 3
        d.line([back, yy, sx1 - 6 * SS, yy], fill=LINE, width=lw)
    st = plan["side_table"]
    cx, cy = P(*st["center"])
    r = st["radius"] * rw
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=WALNUT_PALE, outline=CHAR, width=lw)
    co = R(plan["console"])
    d.rectangle(co, fill=WALNUT_PALE, outline=CHAR, width=lw)
    sl = R(plan["slat_panel"])
    d.rectangle(sl, fill=WALNUT_PALE, outline=CHAR, width=lw)
    for k in range(1, 6):
        yy = sl[1] + (sl[3] - sl[1]) * k / 6
        d.line([sl[0], yy, sl[2], yy], fill=CHAR, width=SS)
    tv0, tv1 = P(0.985, plan["tv"][0]), P(0.985, plan["tv"][1])
    d.line([tv0, tv1], fill=CHAR, width=7 * SS)
    lc = plan["lounge_chair"]
    lx, ly = P(*lc["center"])
    poly = rot_rect(lx, ly, lc["size"][0] * rw, lc["size"][1] * rw, lc["angle"])
    d.polygon(poly, fill=UPHOL, outline=CHAR, width=lw)
    # chair back = the side away from the sofa (bottom-right edge)
    d.line([poly[2], poly[3]], fill=CHAR, width=6 * SS)
    dn = plan["dining"]
    cx, cy = P(*dn["center"])
    r = dn["radius"] * rw
    for k in range(dn["chairs"]):
        ang = 45 + k * 360 / dn["chairs"]
        ox = cx + math.cos(math.radians(ang)) * (r + 0.035 * rw)
        oy = cy + math.sin(math.radians(ang)) * (r + 0.035 * rw)
        d.polygon(rot_rect(ox, oy, 0.06 * rw, 0.055 * rw, ang + 90), fill=UPHOL, outline=CHAR, width=lw)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=WALNUT_PALE, outline=CHAR, width=lw)
    # walls: left, right, rear (with glazing gap); front edge open (dashed)
    ww = 7 * SS
    wx0, wx1 = P(plan["window"][0], 0)[0], P(plan["window"][1], 0)[0]
    d.line([rx0, ry1, rx0, ry0, wx0, ry0], fill=CHAR, width=ww, joint="curve")
    d.line([wx1, ry0, rx1, ry0, rx1, ry1], fill=CHAR, width=ww, joint="curve")
    d.line([wx0, ry0 - 4 * SS, wx1, ry0 - 4 * SS], fill=CHAR, width=SS)
    d.line([wx0, ry0 + 4 * SS, wx1, ry0 + 4 * SS], fill=CHAR, width=SS)
    wave = [(wx0 + (wx1 - wx0) * i / 60, ry0 + 14 * SS + math.sin(i * 1.1) * 3 * SS) for i in range(61)]
    d.line(wave, fill=(190, 180, 166), width=SS)
    dashed(d, [(rx0, ry1), (rx1, ry1)], LINE, 2 * SS, 14 * SS, 10 * SS)
    # walking path
    pts = [P(x, y) for x, y in plan["path"]]
    dashed(d, pts, AMBER, 4 * SS, 18 * SS, 12 * SS)
    (ax, ay), (bx, by) = pts[-2], pts[-1]
    ang = math.atan2(by - ay, bx - ax)
    hl = 18 * SS
    d.polygon([(bx, by),
               (bx - hl * math.cos(ang - 0.45), by - hl * math.sin(ang - 0.45)),
               (bx - hl * math.cos(ang + 0.45), by - hl * math.sin(ang + 0.45))], fill=AMBER)
    # labels
    fl = font("Inter-SemiBold", 15 * SS)
    for text, (x, y) in (("WINDOW · SHEER CURTAINS", ((wx0 + wx1) / 2, ry0 - 30 * SS)),
                         ("OPEN SIDE · ENTRY NOT SHOWN", ((rx0 + rx1) / 2, ry1 + 16 * SS))):
        tw = tracked_width(d, text, fl, 3 * SS)
        tracked(d, (x - tw / 2, y), text, fl, MUTED, 3 * SS)
    fm = font("Inter-Bold", 19 * SS)
    for m in plan["markers"]:
        x, y = P(*m["at"])
        rr = 19 * SS
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=AMBER, outline=IVORY, width=3 * SS)
        t = str(m["n"])
        d.text((x, y), t, font=fm, fill=WHITE, anchor="mm")
    return c.resize(size, Image.LANCZOS)


def slide_plan(spec):
    plan = spec["plan"]
    s = Image.new("RGB", (W, H), IVORY)
    d = ImageDraw.Draw(s)
    header(d, plan["eyebrow"], plan["title"])
    s.paste(draw_plan(plan, (952, 720)), (64, 196))
    fn = font("Inter-Bold", 18)
    ft = font("Inter-Regular", 23)
    colw = 476
    y0 = 942
    for i, m in enumerate(plan["markers"]):
        col, row = i % 2, i // 2
        x, y = 64 + col * colw, y0 + row * 56
        d.ellipse([x, y, x + 30, y + 30], fill=AMBER)
        d.text((x + 15, y + 15), str(m["n"]), font=fn, fill=WHITE, anchor="mm")
        lines = wrap(d, m["text"], ft, colw - 60)
        if len(lines) > 1:
            raise KitError(f"LEGEND_TOO_LONG:{m['text']}")
        d.text((x + 44, y + 2), m["text"], font=ft, fill=CHAR)
    y = y0 + 3 * 56
    dashed(d, [(64, y + 15), (94, y + 15)], AMBER, 4, 9, 6)
    d.text((64 + 44, y + 2), plan["path_text"], font=ft, fill=CHAR)
    d.text((64, y + 58), plan["note"], font=font("Inter-Regular", 20), fill=MUTED)
    footer(d, spec, 2)
    return s


# ---------- slide 2 (auto_v1): problem -> solution ----------
def slide_problem(src, spec):
    ps = spec["problem_solution"]
    if len(ps["solutions"]) != 3:
        raise KitError("SOLUTION_COUNT")
    s = Image.new("RGB", (W, H), IVORY)
    d = ImageDraw.Draw(s)
    y = header(d, ps["eyebrow"], ps["title"]) + 34
    fp = font("Inter-Regular", 30)
    lines = wrap(d, ps["problem"], fp, W - 208)
    if len(lines) > 3:
        raise KitError("TEXT_OVERFLOW:problem")
    card_h = 76 + len(lines) * 39 + 34
    d.rounded_rectangle([64, y, W - 64, y + card_h], radius=24, fill=(243, 236, 226))
    tracked(d, (104, y + 34), "THE PROBLEM", font("Inter-SemiBold", 19), AMBER, 4)
    block(d, (104, y + 74), ps["problem"], fp, CHAR, W - 208, 1.3, 3)
    y += card_h + 44
    tracked(d, (64, y), "THE FIX IN THIS DESIGN", font("Inter-SemiBold", 19), AMBER, 4)
    y += 50
    fs, fn = font("Inter-Regular", 28), font("Inter-Bold", 19)
    for i, sol in enumerate(ps["solutions"], 1):
        d.ellipse([64, y + 2, 100, y + 38], fill=AMBER)
        d.text((82, y + 20), str(i), font=fn, fill=WHITE, anchor="mm")
        y = block(d, (124, y), sol, fs, CHAR, W - 188, 1.3, 2) + 22
    strip_top, strip_bottom = y + 10, H - 112
    if strip_bottom - strip_top < 150:
        raise KitError("TEXT_OVERFLOW:solutions")
    strip = cover(src, (W - 128, strip_bottom - strip_top), (0.5, 0.55))
    s.paste(rounded(strip, 20), (64, strip_top), rounded(strip, 20))
    footer(d, spec, 2)
    return s


# ---------- slide 3: details ----------
def slide_details(src, spec):
    det = spec["details"]
    s = Image.new("RGB", (W, H), IVORY)
    d = ImageDraw.Draw(s)
    header(d, det["eyebrow"], det["title"])
    cw, ch, gap, y = 440, 292, 44, 214
    for i, it in enumerate(det["items"]):
        check_box(src, it["box"], it["title"])
        crop = cover(src.crop(tuple(it["box"])), (cw, ch))
        s.paste(rounded(crop, 18), (64, y), rounded(crop, 18))
        tx = 64 + cw + 40
        tw = W - 64 - tx
        d.text((tx, y + 34), f"{i + 1:02d}", font=font("InterDisplay-Light", 40), fill=AMBER)
        ny = block(d, (tx, y + 92), it["title"], font("Inter-SemiBold", 29), CHAR, tw, 1.22, 2)
        block(d, (tx, ny + 10), it["text"], font("Inter-Regular", 23), MUTED, tw, 1.35, 4)
        y += ch + gap
    footer(d, spec, 3)
    return s


# ---------- slide 4: materials ----------
def slide_materials(src, spec):
    mat = spec["materials"]
    s = Image.new("RGB", (W, H), IVORY)
    d = ImageDraw.Draw(s)
    header(d, mat["eyebrow"], mat["title"])
    tile, gap = 296, 32
    fname, fuse = font("Inter-SemiBold", 21), font("Inter-Regular", 19)
    if not 3 <= len(mat["tiles"]) <= 6:
        raise KitError("TILE_COUNT")
    for i, t in enumerate(mat["tiles"]):
        check_box(src, t["box"], t["name"])
        col, row = i % 3, i // 3
        x, y = 64 + col * (tile + gap), 204 + row * (tile + 92)
        crop = cover(src.crop(tuple(t["box"])), (tile, tile))
        s.paste(rounded(crop, 16), (x, y), rounded(crop, 16))
        for text, fnt in ((t["name"], fname), (t["use"], fuse)):
            if d.textlength(text, font=fnt) > tile:
                raise KitError(f"TILE_TEXT_TOO_LONG:{text}")
        d.text((x, y + tile + 14), t["name"], font=fname, fill=CHAR)
        d.text((x, y + tile + 44), t["use"], font=fuse, fill=MUTED)
    split = mat["split"]
    if sum(p["pct"] for p in split) != 100:
        raise KitError("SPLIT_NOT_100")
    y = 204 + 2 * (tile + 92) + 4
    tracked(d, (64, y), mat["split_title"], font("Inter-SemiBold", 18), MUTED, 4)
    x, bar_w, used = 64, W - 128, []
    for p in split:
        if "rgb" in p:
            rgb = tuple(int(v) for v in p["rgb"])
        else:
            check_box(src, p["box"], p["name"])
            rgb = tuple(int(v) for v in ImageStat.Stat(src.crop(tuple(p["box"])).convert("RGB")).median)
        w = round(bar_w * p["pct"] / 100)
        d.rectangle([x, y + 34, x + w, y + 78], fill=rgb)
        x += w
        used.append((p, rgb))
    fp, fn, fu = font("Inter-Bold", 21), font("Inter-SemiBold", 21), font("Inter-Regular", 21)
    ry = y + 98
    for p, rgb in used:
        d.rectangle([64, ry + 3, 84, ry + 23], fill=rgb, outline=LINE)
        d.text((100, ry), f"{p['pct']}%", font=fp, fill=CHAR)
        nx = 160
        d.text((nx, ry), p["name"], font=fn, fill=CHAR)
        ux = nx + d.textlength(p["name"], font=fn) + 12
        if p.get("use"):
            line = "— " + p["use"]
            if ux + d.textlength(line, font=fu) > W - 64:
                raise KitError(f"SPLIT_TEXT_TOO_LONG:{p['name']}")
            d.text((ux, ry), line, font=fu, fill=MUTED)
        ry += 36
    footer(d, spec, 4)
    return s, [{"pct": p["pct"], "name": p["name"], "rgb": list(rgb)} for p, rgb in used]


# ---------- slide 5: CTA ----------
def pill(draw, box, text, fnt, fill, outline, color):
    draw.rounded_rectangle(box, radius=(box[3] - box[1]) // 2, fill=fill, outline=outline, width=2)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    draw.text((cx, cy), text, font=fnt, fill=color, anchor="mm")


def slide_cta(src, spec):
    cta = spec["cta"]
    s = Image.new("RGB", (W, H), IVORY)
    s.paste(cover(src, (W, 500), (0.5, 0.62)), (0, 0))
    d = ImageDraw.Draw(s)
    tracked(d, (64, 556), cta["eyebrow"], font("Inter-SemiBold", 21), AMBER, 4)
    y = block(d, (64, 594), cta["title"], font("InterDisplay-Light", 64), CHAR, W - 128, 1.12, 2)
    y = block(d, (64, y + 18), cta["body"], font("Inter-Regular", 27), MUTED, W - 128, 1.3, 2)
    fb = font("Inter-SemiBold", 29)
    by = max(y + 60, 940)
    pill(d, [64, by, W - 64, by + 92], cta["primary"], fb, CHAR, CHAR, WHITE)
    pill(d, [64, by + 116, W - 64, by + 208], cta["secondary"], fb, IVORY, CHAR, CHAR)
    if by + 208 > H - 110:
        raise KitError("CTA_OVERFLOW")
    fh = font("Inter-Medium", 22)
    d.text((64, H - 72), spec["brand"]["handle"], font=fh, fill=CHAR)
    label = f"{SLIDES} / {SLIDES}"
    fm = font("Inter-Medium", 20)
    d.text((W - 64 - d.textlength(label, font=fm), H - 72), label, font=fm, fill=MUTED)
    return s


# ---------- reel ----------
SERIF = Path(__file__).resolve().parent / "fonts" / "PlayfairDisplay-Variable.ttf"   # SIL OFL 1.1


def serif(size: int, weight: str = "Medium") -> ImageFont.FreeTypeFont:
    if not SERIF.exists():
        raise KitError("FONT_MISSING:PlayfairDisplay-Variable.ttf")
    f = ImageFont.truetype(str(SERIF), size)
    f.set_variation_by_name(weight)
    return f


def fit(draw, text, make, size, width, minimum):
    """Largest font (from make(size)) not wider than width, never below minimum."""
    while size > minimum and draw.textlength(text, font=make(size)) > width:
        size -= 2
    f = make(size)
    if draw.textlength(text, font=f) > width:
        raise KitError(f"REEL_TEXT_TOO_LONG:{text[:30]}")
    return f


# reel text sits on the video itself (no box); keep it left of Instagram's right-hand icons
# and above the caption area at the bottom
REEL_X, REEL_W = 84, 820


def reel_scrim() -> Image.Image:
    """Soft dark gradient over the lower part of the frame so white text reads on any image."""
    top = 860
    col = Image.new("L", (1, RH), 0)
    for y in range(top, RH):
        col.putpixel((0, y), int(190 * ((y - top) / (RH - top)) ** 1.2))
    scrim = Image.new("RGBA", (RW, RH), (14, 11, 8, 0))
    scrim.putalpha(col.resize((RW, RH)))
    return scrim


def card_layer(title, sub, disclosure=None):
    layer = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ft = fit(d, title, lambda n: serif(n, "Medium"), 96, REEL_W, 42)
    fs = fit(d, sub, lambda n: font("Inter-Medium", n), 34, REEL_W, 24)
    base = 1392                                   # title baseline
    lines = [(REEL_X, base, title, ft, (255, 255, 255, 255)),
             (REEL_X, base + 62, sub, fs, (246, 240, 230, 245))]
    if disclosure:
        lines.append((REEL_X, base + 108, disclosure, font("Inter-Regular", 24), (236, 230, 220, 205)))
    shadow = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    ds = ImageDraw.Draw(shadow)
    for x, y, text, f, _ in lines:
        ds.text((x, y + 3), text, font=f, fill=(0, 0, 0, 150), anchor="ls")
    layer = Image.alpha_composite(layer, shadow.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(layer)
    d.line([(REEL_X + 2, base - 98), (REEL_X + 64, base - 98)], fill=(230, 196, 150, 255), width=4)   # brass accent
    for x, y, text, f, colour in lines:
        d.text((x, y), text, font=f, fill=colour, anchor="ls")
    return layer


def end_layer(spec):
    e = spec["reel"]["end_card"]
    layer = Image.new("RGB", (RW, RH), IVORY)
    d = ImageDraw.Draw(layer)
    fb = font("Inter-SemiBold", 24)
    brand = spec["brand"]["name"]
    tracked(d, ((RW - tracked_width(d, brand, fb, 6)) / 2, 580), brand, fb, AMBER, 6)
    y = 700
    fh = serif(86, "Regular")
    for line in wrap(d, e["title"], fh, RW - 160):
        d.text((RW / 2, y), line, font=fh, fill=CHAR, anchor="mm")
        y += 108
    d.text((RW / 2, y + 30), e["sub"], font=font("Inter-SemiBold", 40), fill=AMBER, anchor="mm")
    y += 150
    fl = font("Inter-SemiBold", 36)
    for i, line in enumerate(e["lines"]):
        box = [120, y, RW - 120, y + 104]
        pill(d, box, line, fl, CHAR if i == 0 else IVORY, CHAR, WHITE if i == 0 else CHAR)
        y += 132
    d.text((RW / 2, y + 40), spec["brand"]["handle"], font=font("Inter-Medium", 30), fill=MUTED, anchor="mm")
    return layer


def ease(t):
    return (1 - math.cos(math.pi * max(0.0, min(1.0, t)))) / 2


REEL_STYLES = ("pan", "sketch_reveal", "detail_tour", "room_360", "hook_tips")
# the list and before/after reels (founder, 28 Dec 2026), drawn by reel_formats.py from spec["format_reel"]
FORMAT_STYLES = ("options", "psychology", "contractor", "world_style", "before_after")


def reel_seconds(style: str, spec: dict | None = None) -> float:
    if SECS:
        return SECS
    if style in FORMAT_STYLES:
        import reel_formats
        return reel_formats.timeline(spec)[1]
    return hook_timeline(spec)[1] if style == "hook_tips" else REEL_SECS[style]


def _window(big, cx, cy, h):
    """9:16 window of height h centred on (cx, cy), kept inside the image."""
    h = min(h, big.height)
    w = h * RW / RH
    if w > big.width:
        w, h = big.width, big.width * RH / RW
    x0 = min(max(cx - w / 2, 0), big.width - w)
    y0 = min(max(cy - h / 2, 0), big.height - h)
    return (x0, y0, x0 + w, y0 + h)


def _shot(img, win):
    return img.transform((RW, RH), Image.EXTENT, win, Image.BICUBIC).convert("RGBA")


def _fade(layer, alpha):
    lay = layer.copy()
    lay.putalpha(lay.getchannel("A").point(lambda v, k=alpha: int(v * k)))
    return lay


def _tag_layer(text):
    layer = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    pill_label(ImageDraw.Draw(layer), (REEL_X, 230), text, font("Inter-SemiBold", 26), dot=False)
    return layer


def load_views(root: Path, spec: dict, src: Image.Image) -> list:
    """The other sides of the room for the 360 reel (spec["views"]), each sized to the render."""
    out = []
    for v in spec.get("views", []):
        p = root / v["path"]
        if sha256(p) != v["sha256"]:
            raise KitError("VIEW_SHA256_MISMATCH")
        out.append((v["side"], Image.open(p).convert("RGB").resize(src.size, Image.LANCZOS)))
    return out


# 360 reel timeline (design seconds): the render, then each side of the room and back to the render,
# with a whip pan between them, as if the camera turns once around inside the room
HOLD_360, WHIP_360, INTRO_360 = 2.9, 0.5, 3.2


def _drift(big, u):
    """Full-height 9:16 window drifting left to right across the image (u: 0..1)."""
    h = big.height
    w = h * RW / RH
    x0 = (big.width - w) * (0.12 + 0.76 * u)
    return (x0, 0, x0 + w, h)


def _whip(a, b, u):
    """Frame u (0..1) of a whip pan from shot a to shot b (both RGBA, RW x RH): b slides in from the right,
    with horizontal motion blur that peaks mid-way."""
    k = int(150 * math.sin(math.pi * u)) // 2 * 2 + 1
    x = int(round(ease(u) * RW))
    strip = Image.new("RGBA", (2 * RW, RH))
    strip.paste(a, (0, 0))
    strip.paste(b, (RW, 0))
    frame = strip.crop((x, 0, x + RW, RH))
    if k > 3:
        import numpy as np   # build-time only: the posting job installs Pillow alone and imports this module
        arr = np.asarray(frame, dtype=np.float32)
        pad = np.pad(arr, ((0, 0), (k // 2 + 1, k // 2), (0, 0)), mode="edge")
        c = np.cumsum(pad, axis=1)
        arr = (c[:, k:k + RW] - c[:, :RW]) / k
        frame = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
    return frame


# ---------- hook_tips reel (founder, 26 Dec 2026) ----------
# A hook in the first second, three practical tips on quick cuts (one detail of the design each), a save /
# call-to-action shot and the end card; the WhatsApp number is on screen from the first tip on.
HOOK_SHOTS = (1.8, 2.0, 2.0, 2.0, 1.1)   # hook, tip 1, tip 2, tip 3, save shot (seconds, text-only reel)
HOOK_END = 1.3                           # end card
HOOK_PROMISE = "Ye 3 cheezein note karo"
HOOK_SAVE = ("Save karo, kaam aayega", "Apne ghar ke liye free consultation")
BRASS = (243, 208, 152, 255)


def hook_timeline(spec: dict) -> tuple[list[float], float]:
    """Start of each of the five shots and of the end card, and the reel's length. With a voiceover every
    shot lasts as long as its line plus a breath, so each cut lands on a new sentence; the call to action
    is said over the save shot and the end card."""
    durs, end = list(HOOK_SHOTS), HOOK_END
    voice = (spec or {}).get("voice")
    if voice:
        said = [ln["seconds"] for ln in voice["lines"]]
        for i in range(4):
            durs[i] = max(durs[i] - 0.3, said[i] + 0.3)          # a line never runs into the next shot's
        end = max(HOOK_END, said[4] + 0.45 - durs[4])
    starts = [0.0]
    for d in durs:
        starts.append(round(starts[-1] + d, 3))
    return starts, round(starts[-1] + end, 3)


def load_voice(root: Path, spec: dict) -> list:
    """The voiceover lines (spec["voice"]), each decoded to mono float32 at the music's sample rate."""
    voice = spec.get("voice")
    if not voice:
        return []
    import numpy as np
    out = []
    for ln in voice["lines"]:
        p = root / ln["path"]
        if not p.exists() or sha256(p) != ln["sha256"]:
            raise KitError("VOICE_SHA256_MISMATCH")
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-f", "f32le", "-ac", "1", "-ar", "44100", "-"],
                           capture_output=True)
        if r.returncode != 0:
            raise KitError("VOICE_UNREADABLE")
        out.append(np.frombuffer(r.stdout, dtype=np.float32).copy())
    if len(out) != 5:
        raise KitError("VOICE_NEEDS_5_LINES")
    return out


def mix_voice(music_audio, lines, starts, scale):
    """Lay each voice line at the start of its shot over the music, which ducks under the voice."""
    import numpy as np
    sr = 44100
    n = len(music_audio)
    voice = np.zeros(n, dtype=np.float32)
    duck = np.zeros(n, dtype=np.float32)
    voiced = np.concatenate(lines)
    gain = 0.13 / (np.sqrt((voiced ** 2).mean()) + 1e-9)            # about -18 dBFS speech
    gain = min(gain, 0.92 / (np.abs(voiced).max() + 1e-9))
    for i, x in enumerate(lines):
        a = int((starts[i] + (0.12 if i < 4 else 0.08)) / scale * sr)
        b = min(n, a + len(x))
        if a >= n:
            break
        voice[a:b] += x[:b - a] * gain
        lo, hi = max(0, a - int(0.15 * sr)), min(n, b + int(0.25 * sr))
        duck[lo:hi] = 1.0
    k = int(0.12 * sr)
    duck = np.convolve(duck, np.ones(k, dtype=np.float32) / k, mode="same")   # soft ramps in and out
    mix = music_audio * (1.0 - 0.62 * duck)[:, None] + voice[:, None]
    peak = np.abs(mix).max()
    return mix / peak * 0.97 if peak > 0.97 else mix


def _shadowed(lines):
    """RGBA layer with each (x, y, text, font, colour, anchor) drawn over a soft drop shadow."""
    layer = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    ds = ImageDraw.Draw(shadow)
    lines = [ln for ln in lines if ln[2]]          # an empty note (no disclosure on screen) draws nothing
    for x, y, text, f, _, anchor in lines:
        ds.text((x, y + 4), text, font=f, fill=(0, 0, 0, 170), anchor=anchor)
    layer = Image.alpha_composite(layer, shadow.filter(ImageFilter.GaussianBlur(7)))
    d = ImageDraw.Draw(layer)
    for x, y, text, f, colour, anchor in lines:
        d.text((x, y), text, font=f, fill=colour, anchor=anchor)
    return layer


def _fit_lines(text, make, size, minimum, width, max_lines=2):
    """Largest font from make(size) at which text wraps into at most max_lines lines of width."""
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    while True:
        f = make(size)
        try:
            lines = wrap(d, text, f, width)
        except KitError:
            lines = None
        if lines and len(lines) <= max_lines:
            return f, lines
        if size <= minimum:
            raise KitError(f"REEL_TEXT_TOO_LONG:{text[:30]}")
        size -= 2


def top_scrim() -> Image.Image:
    """Dark gradient from the top of the frame, under the hook."""
    bottom = 1150
    col = Image.new("L", (1, RH), 0)
    for y in range(bottom):
        col.putpixel((0, y), int(215 * (1 - y / bottom) ** 1.1))
    scrim = Image.new("RGBA", (RW, RH), (14, 11, 8, 0))
    scrim.putalpha(col.resize((RW, RH)))
    return scrim


def hook_layer(hook, disclosure):
    f, lines = _fit_lines(hook, lambda n: font("InterDisplay-Black", n), 104, 64, RW - 2 * REEL_X)
    y = 360 + f.size
    out = []
    for line in lines:
        out.append((REEL_X, y, line, f, (255, 255, 255, 255), "ls"))
        y += round(f.size * 1.12)
    out.append((REEL_X, y + 30, HOOK_PROMISE, font("InterDisplay-ExtraBold", 60), BRASS, "ls"))
    out.append((REEL_X, 1500, disclosure, font("Inter-Regular", 26), (236, 230, 220, 215), "ls"))
    return _shadowed(out)


def tip_layer(n, text, disclosure):
    f, lines = _fit_lines(text, lambda s: font("InterDisplay-ExtraBold", s), 84, 56, REEL_W + 40)
    gap = round(f.size * 1.14)
    y = 1440 - gap * (len(lines) - 1)
    out = [(REEL_X, y - f.size - 36, f"TIP {n} / 3", font("Inter-ExtraBold", 42), BRASS, "ls")]
    for line in lines:
        out.append((REEL_X, y, line, f, (255, 255, 255, 255), "ls"))
        y += gap
    out.append((REEL_X, 1508, disclosure, font("Inter-Regular", 26), (236, 230, 220, 215), "ls"))
    return _shadowed(out)


def save_layer(disclosure):
    title, sub = HOOK_SAVE
    f = font("InterDisplay-ExtraBold", 78)
    return _shadowed([(REEL_X, 1372, title, f, (255, 255, 255, 255), "ls"),
                      (REEL_X, 1440, sub, font("Inter-SemiBold", 38), BRASS, "ls"),
                      (REEL_X, 1508, disclosure, font("Inter-Regular", 26), (236, 230, 220, 215), "ls")])


def phone_layer(spec):
    layer = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    text = f"WhatsApp  {spec['brand']['whatsapp_display']}"
    fb = font("Inter-SemiBold", 36)
    w = d.textlength(text, font=fb) + 76
    x, y = REEL_X, 200
    d.rounded_rectangle([x, y, x + w, y + 70], radius=35, fill=(255, 255, 255, 240))
    d.ellipse([x + 22, y + 26, x + 40, y + 44], fill=(37, 211, 102, 255))   # WhatsApp green dot
    d.text((x + 54, y + 35), text, font=fb, fill=CHAR, anchor="lm")
    return layer


def hook_ocr_frames(spec: dict, secs: float) -> list[dict]:
    """Moments of the hook_tips reel the reviewer reads back with OCR, and the text each must show."""
    starts, total = hook_timeline(spec)
    scale = total / secs
    ht = spec["hook_tips"]
    texts = [[ht["hook"], HOOK_PROMISE]] + [[t["text"]] for t in ht["tips"]]
    return [{"t": round((starts[i] + 0.55 * (starts[i + 1] - starts[i])) / scale, 3), "texts": texts[i],
             "phone": i > 0} for i in range(4)]


def build_reel(src, spec, out, drawing=None, views=None, voice=None):
    style = spec.get("reel_style", "pan")
    if style not in REEL_STYLES:
        raise KitError(f"UNKNOWN_REEL_STYLE:{style}")
    secs = reel_seconds(style, spec)
    design = hook_timeline(spec)[1] if style == "hook_tips" else DESIGN_SECS[style]
    scale = design / secs                             # design time per real second
    big = src.resize((src.width * 2, src.height * 2), Image.LANCZOS)
    disc = ""    # founder, 1 Jan 2027: no "Design concept" on screen; the caption says it
    end = end_layer(spec)
    scrim = reel_scrim()
    fade = 0.6
    if style == "pan":
        pan_end = 10.6
        k = pan_end / 5.6                              # card times in specs were written for an 8 s reel
        cards = [(c["start"] * k, c["end"] * k, card_layer(c["title"], c["sub"], disc)) for c in spec["reel"]["cards"]]
    elif style == "sketch_reveal":
        pan_end, fade = 5.6, 0.45
        if drawing is None:
            raise KitError("DRAWING_REQUIRED:sketch_reveal reel")
        big_sketch = drawing.resize(big.size, Image.LANCZOS)
        c0 = spec["reel"]["cards"][0]
        cards = [(3.3, 5.5, card_layer(c0["title"], c0["sub"], disc))]
        tags = (_tag_layer("THE DRAWING"), _tag_layer("THE DESIGN"))
    elif style == "detail_tour":
        pan_end = 12.6
        c0 = spec["reel"]["cards"][0]
        items = spec["details"]["items"][:3]
        seg = (pan_end - 3.0) / len(items)
        cards = [(0.3, 2.85, card_layer(c0["title"], c0["sub"], disc))]
        for i, it in enumerate(items):
            a0 = 3.0 + i * seg
            cards.append((a0 + 0.15, a0 + seg - 0.1, card_layer(it["title"], f"Detail {i + 1} of {len(items)}", disc)))
    elif style == "hook_tips":
        ht = spec["hook_tips"]
        items = spec["details"]["items"][:3]
        if len(items) < 3 or len(ht["tips"]) != 3:
            raise KitError("HOOK_TIPS_NEEDS_3_DETAILS")
        starts, _ = hook_timeline(spec)
        pan_end, fade, cards = starts[5], 0.25, []
        phone = phone_layer(spec)
        top = top_scrim()
        overlays = [Image.alpha_composite(top, hook_layer(ht["hook"], disc))]
        overlays += [Image.alpha_composite(Image.alpha_composite(scrim, tip_layer(i + 1, t["text"], disc)), phone)
                     for i, t in enumerate(ht["tips"])]
        overlays.append(Image.alpha_composite(Image.alpha_composite(scrim, save_layer(disc)), phone))
        wins = []
        for it in items:
            x0, y0, x1, y1 = it["box"]
            h = min(src.height, max(640, (y1 - y0) * 2.0, (x1 - x0) * 0.9 * RH / RW))
            wins.append(((x0 + x1), (y0 + y1) + 0.28 * h, 2 * h))     # big-image centre and height

        def hook_frame(t):
            k = max(j for j in range(5) if starts[j] <= t)
            u = min(1.0, (t - starts[k]) / (starts[k + 1] - starts[k]))
            if k == 0:                                          # the render, quick push in
                win = _window(big, big.width / 2, big.height / 2, big.height / (1.0 + 0.09 * u))
            elif k == 4:                                        # the render again, drifting sideways
                win = _drift(big, 0.75 - 0.5 * u)
            else:
                cx, cy, hgt = wins[k - 1]
                win = _window(big, cx, cy, hgt / (1.0 + 0.08 * u))
            return Image.alpha_composite(_shot(big, win), overlays[k])
    else:   # room_360
        if not views or len(views) < 3:
            raise KitError("VIEWS_REQUIRED:room_360 reel")
        shots = [("", big)] + [(side, v.resize(big.size, Image.LANCZOS)) for side, v in views[:3]] + [("", big)]
        starts = [0.0]
        for i in range(1, len(shots)):
            starts.append(INTRO_360 + (i - 1) * (HOLD_360 + WHIP_360) + WHIP_360)
        holds = [INTRO_360 - 0] + [HOLD_360] * (len(shots) - 2) + [1.5]
        pan_end = starts[-1] + holds[-1]
        c0, c1 = spec["reel"]["cards"][0], spec["reel"]["cards"][-1]
        label = " ".join(w if w == "TV" else w.title() for w in spec["hero"]["eyebrow"].split("·")[-1].split())
        cards = [(0.3, INTRO_360 - 0.1, card_layer(c0["title"], c0["sub"], disc))]
        for i, (side, _) in enumerate(shots[1:-1], 1):
            title = side[:1].upper() + side[1:]
            cards.append((starts[i] + 0.25, starts[i] + HOLD_360 - 0.1, card_layer(title, label, disc)))
        cards.append((starts[-1] + 0.1, pan_end, card_layer(c1["title"], c1["sub"], disc)))

        def shot_at(i, u):
            return _shot(shots[i][1], _drift(shots[i][1], u))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import music   # original procedural score, one per kit (same kit id -> same audio)
    wav = Path(out).with_suffix(".music.wav")
    audio = music.render(spec["kit_id"], secs)
    if style == "hook_tips" and voice:
        audio = mix_voice(audio, voice, hook_timeline(spec)[0], scale)
    music.write_wav(wav, audio)
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}", "-r", str(FPS), "-i", "-",
           "-i", str(wav),
           "-t", str(secs), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
           "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(round(secs * FPS))
    for i in range(n):
        t = i / FPS * scale
        scrim_k = 1.0
        if style == "pan":
            p = ease(t / pan_end)
            z = 1.0 + 0.14 * p
            h = big.height / z
            w = h * RW / RH
            x0 = (big.width - w) * p
            y0 = (big.height - h) * (0.5 - 0.15 * p)
            frame = _shot(big, (x0, y0, x0 + w, y0 + h))
        elif style == "sketch_reveal":
            win = _window(big, big.width / 2, big.height / 2, big.height / (1.0 + 0.07 * ease(t / pan_end)))
            render, drawing_shot = _shot(big, win), _shot(big_sketch, win)
            r = ease((t - 1.0) / 2.0)
            cut = int(RW * r)
            frame = drawing_shot.copy()
            if cut > 0:
                frame.paste(render.crop((0, 0, cut, RH)), (0, 0))
                if cut < RW:
                    ImageDraw.Draw(frame).line([(cut, 0), (cut, RH)], fill=(230, 196, 150, 255), width=6)
            scrim_k = r
        elif style == "detail_tour":
            if t < 3.0:
                win = _window(big, big.width / 2, big.height / 2, big.height / (1.0 + 0.06 * ease(t / 3.0)))
            else:
                k = min(len(items) - 1, int((t - 3.0) / seg))
                x0, y0, x1, y1 = [v * 2 for v in items[k]["box"]]
                u = ease((t - 3.0 - k * seg) / seg)
                hgt = max(1040.0, (y1 - y0) * 2.2) / (1.0 + 0.10 * u)
                win = _window(big, (x0 + x1) / 2, (y0 + y1) / 2 + (y1 - y0) * 0.35, hgt)
            frame = _shot(big, win)
        elif style == "hook_tips":
            frame = hook_frame(min(t, pan_end - 1e-3))
            scrim_k = 0.0          # each shot's overlay already carries its scrim
        else:
            k = max(j for j in range(len(shots)) if starts[j] - (WHIP_360 if j else 0) <= t)
            if k > 0 and t < starts[k]:                          # whip from shot k-1 into shot k
                u = (t - (starts[k] - WHIP_360)) / WHIP_360
                frame = _whip(shot_at(k - 1, 1.0), shot_at(k, 0.0), u)
            else:
                frame = shot_at(k, min(1.0, (t - starts[k]) / holds[k]))
        if scrim_k > 0:
            frame = Image.alpha_composite(frame, _fade(scrim, scrim_k) if scrim_k < 1 else scrim)
        if style == "sketch_reveal" and t < pan_end:
            tag = tags[0] if t < 2.0 else tags[1]
            ta = min(1.0, t / 0.3, max(0.0, (3.2 - t) / 0.3)) if t >= 2.0 else min(1.0, t / 0.3, max(0.0, (2.0 - t) / 0.2))
            if ta > 0:
                frame = Image.alpha_composite(frame, _fade(tag, ta))
        for a0, b0, layer in cards:
            alpha = min(1.0, max(0.0, (t - a0) / 0.3), max(0.0, (b0 - t) / 0.3))
            if alpha > 0:
                frame = Image.alpha_composite(frame, _fade(layer, alpha))
        frame = frame.convert("RGB")
        if t >= pan_end - fade:
            k = min(1.0, (t - (pan_end - fade)) / fade)
            frame = Image.blend(frame, end, k)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    code = proc.wait()
    wav.unlink(missing_ok=True)
    if code != 0:
        raise KitError("FFMPEG_FAILED")


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# ---------- main ----------
def build(root: Path, spec_path: Path, out_dir: Path, with_reel=True):
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    src_path = root / spec["source"]["path"]
    if sha256(src_path) != spec["source"]["sha256"]:
        raise KitError("SOURCE_SHA256_MISMATCH")
    src = Image.open(src_path).convert("RGB")
    drawing = load_drawing(root, spec, src)
    views = load_views(root, spec, src)
    voice = load_voice(root, spec) if with_reel and spec.get("reel_style") == "hook_tips" else []
    out_dir.mkdir(parents=True, exist_ok=True)
    template = spec.get("template", "concept_v1")
    if template == "concept_v1":
        second = slide_plan(spec)
    elif template == "auto_v1":
        second = slide_problem(src, spec)
    else:
        raise KitError(f"UNKNOWN_TEMPLATE:{template}")
    first = slide_cover_split(src, spec, drawing) if spec.get("cover") == "split" else slide_hero(src, spec)
    slides = [first, second, slide_details(src, spec)]
    s4, palette = slide_materials(src, spec)
    slides += [s4, slide_cta(src, spec)]
    outputs = []
    for i, im in enumerate(slides, 1):
        p = out_dir / f"slide{i}.jpg"
        im.save(p, "JPEG", quality=92, optimize=True, progressive=True, subsampling=0)
        outputs.append({"file": p.name, "kind": "carousel_slide", "width": W, "height": H})
    if with_reel:
        reel = out_dir / "reel.mp4"
        style = spec.get("reel_style", "pan")
        o = {"file": reel.name, "kind": "reel", "width": RW, "height": RH}
        if style in FORMAT_STYLES:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import reel_formats
            o.update(reel_formats.build_reel(root, spec, reel))
        else:
            build_reel(src, spec, reel, drawing, views, voice)
            o["seconds"] = reel_seconds(style, spec)
        if style == "hook_tips":
            o["ocr_frames"] = hook_ocr_frames(spec, o["seconds"])
            o["voice"] = bool(voice)
        outputs.append(o)
        (out_dir / "reel_caption.txt").write_text(spec["reel_caption"] + "\n", encoding="utf-8")
        outputs.append({"file": "reel_caption.txt", "kind": "reel_caption"})
    (out_dir / "caption.txt").write_text(spec["caption"] + "\n", encoding="utf-8")
    outputs.append({"file": "caption.txt", "kind": "caption"})
    for o in outputs:
        p = out_dir / o["file"]
        o["sha256"], o["bytes"] = sha256(p), p.stat().st_size
    manifest = {
        "kit_id": spec["kit_id"], "status": spec["status"], "publishing": False, "builder_version": BUILDER_VERSION,
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "spec": spec_path.name, "spec_sha256": sha256(spec_path),
        "source": spec["source"], "colour_split": palette, "outputs": outputs,
    }
    (out_dir / "kit.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-reel", action="store_true")
    a = ap.parse_args()
    try:
        m = build(Path(a.root), Path(a.spec), Path(a.out), not a.no_reel)
    except KitError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(2)
    print(json.dumps({"ok": True, "kit_id": m["kit_id"], "files": [o["file"] for o in m["outputs"]]}))


if __name__ == "__main__":
    main()
