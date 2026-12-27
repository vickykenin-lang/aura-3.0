"""New reel formats (founder, 27 Dec 2026), after a look at interior reels in India that broke out:
many different pictures in one reel, a numbered list the viewer can follow (01/05), big readable text,
a question that is easy to answer in the comments, and a short end card.

listicle(spec, out): hook montage (three quick shots under the title) -> one shot per item, each with a
counter, a title and a line -> the comment question -> the end card. The same layout serves the
"5 options" reel (5 designs of one room) and the topic series (dark psychology of interiors, dealing with
contractors, design styles of the world).

before_after(spec, out): the plain room with the hook -> a wipe reveals the design -> both stacked ->
the question -> the end card.

Text is drawn by this module; every picture is a design concept (spec["brand"]["disclosure"] on screen).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_kit as bk   # noqa: E402
import music            # noqa: E402

RW, RH, FPS = bk.RW, bk.RH, bk.FPS
X = bk.REEL_X
BRASS = bk.BRASS
WHITE = (255, 255, 255, 255)
SOFT = (246, 240, 230, 245)
FAINT = (236, 230, 220, 215)
INK = (14, 11, 8)

HOOK_SHOT = 0.75      # each of the three hook shots
WHIP = 0.32           # whip pan between items
ASK_SECS = 2.8        # comment question
END_SECS = 1.3        # end card (0.3 s of it is the fade in)


def _cover(path: str | Path) -> Image.Image:
    """The picture scaled to cover the 9:16 frame at 2x, for the push-in."""
    im = Image.open(path).convert("RGB")
    k = max(2 * RW / im.width, 2 * RH / im.height)
    return im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)


def _push(big: Image.Image, u: float, zoom=0.08, drift=0.0) -> Image.Image:
    """Frame of a slow push in (u: 0..1), optionally drifting sideways."""
    h = big.height / (1.0 + zoom * bk.ease(u))
    w = h * RW / RH
    cx = big.width / 2 + drift * (big.width - w) / 2 * (2 * bk.ease(u) - 1)
    return bk._shot(big, bk._window(big, cx, big.height / 2, h))


def _pill(d, xy, text, f, fill, colour, anchor_right=False):
    x, y = xy
    w = d.textlength(text, font=f) + 48
    if anchor_right:
        x -= w
    d.rounded_rectangle([x, y, x + w, y + 64], radius=32, fill=fill)
    d.text((x + w / 2, y + 33), text, font=f, fill=colour, anchor="mm")


def counter_layer(n: int, total: int) -> Image.Image:
    layer = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    _pill(ImageDraw.Draw(layer), (RW - X, 203), f"{n:02d} / {total:02d}", bk.font("Inter-ExtraBold", 34),
          (20, 16, 12, 200), BRASS, anchor_right=True)
    return layer


def hook_layer(eyebrow: str, title: str, sub: str, disclosure: str) -> Image.Image:
    f, lines = bk._fit_lines(title, lambda n: bk.font("InterDisplay-Black", n), 108, 64, RW - 2 * X, 3)
    y = 380 + f.size
    out = []
    for line in lines:
        out.append((X, y, line, f, WHITE, "ls"))
        y += round(f.size * 1.1)
    fs, subl = bk._fit_lines(sub, lambda n: bk.font("InterDisplay-ExtraBold", n), 58, 40, RW - 2 * X, 2)
    y += 26
    for line in subl:
        out.append((X, y, line, fs, BRASS, "ls"))
        y += round(fs.size * 1.15)
    out.append((X, 1508, disclosure, bk.font("Inter-Regular", 26), FAINT, "ls"))
    layer = Image.alpha_composite(bk.top_scrim(), bk._shadowed(out))
    if eyebrow:
        d = ImageDraw.Draw(layer)
        _pill(d, (X, 250), eyebrow.upper(), bk.font("Inter-ExtraBold", 28), (243, 208, 152, 235), INK)
    return layer


def item_scrim() -> Image.Image:
    """Darker and higher than the classic reel's scrim: the tag, title and line sit on any picture."""
    top = 780
    col = Image.new("L", (1, RH), 0)
    for y in range(top, RH):
        col.putpixel((0, y), int(232 * min(1.0, (y - top) / 620) ** 1.15))
    scrim = Image.new("RGBA", (RW, RH), (14, 11, 8, 0))
    scrim.putalpha(col.resize((RW, RH)))
    return scrim


def item_layer(title: str, sub: str, disclosure: str, tag: str = "") -> Image.Image:
    f, lines = bk._fit_lines(title, lambda s: bk.font("InterDisplay-ExtraBold", s), 92, 60, RW - 2 * X, 2)
    fs, subl = bk._fit_lines(sub, lambda s: bk.font("Inter-SemiBold", s), 46, 34, RW - 2 * X - 20, 3)
    sub_gap = round(fs.size * 1.25)
    gap = round(f.size * 1.1)
    y_sub = 1452 - sub_gap * (len(subl) - 1)
    y = y_sub - 30 - fs.size - gap * (len(lines) - 1) - 18
    out = []
    if tag:
        out.append((X, y - f.size - 30, tag.upper(), bk.font("Inter-ExtraBold", 36), BRASS, "ls"))
    for line in lines:
        out.append((X, y, line, f, WHITE, "ls"))
        y += gap
    y = y_sub
    for line in subl:
        out.append((X, y, line, fs, SOFT, "ls"))
        y += sub_gap
    out.append((X, 1516, disclosure, bk.font("Inter-Regular", 26), FAINT, "ls"))
    return Image.alpha_composite(item_scrim(), bk._shadowed(out))


def ask_grid(pictures: list[str], title: str, sub: str, handle: str) -> Image.Image:
    """The options in a grid, numbered, with the comment question (the "5 options" reel)."""
    frame = Image.new("RGB", (RW, RH), INK)
    d = ImageDraw.Draw(frame)
    f = bk.font("InterDisplay-Black", 84)
    d.text((RW / 2, 300), title, font=f, fill=WHITE, anchor="ms")
    d.text((RW / 2, 384), sub, font=bk.font("InterDisplay-ExtraBold", 52), fill=BRASS, anchor="ms")
    cols, gap, top = 2, 26, 450
    tw = (RW - 2 * 70 - gap) // cols
    th = 330
    fn = bk.font("Inter-Black", 44)
    for i in range(6):
        x = 70 + (i % cols) * (tw + gap)
        y = top + (i // cols) * (th + gap)
        if i < len(pictures):
            im = Image.open(pictures[i]).convert("RGB")
            tile = bk.cover(im, (tw, th))
            mask = Image.new("L", (tw, th), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, tw, th], radius=22, fill=255)
            frame.paste(tile, (x, y), mask)
            d.ellipse([x + 16, y + 16, x + 86, y + 86], fill=(243, 208, 152))
            d.text((x + 51, y + 53), str(i + 1), font=fn, fill=INK, anchor="mm")
        else:
            d.rounded_rectangle([x, y, x + tw, y + th], radius=22, outline=(243, 208, 152), width=4)
            d.text((x + tw / 2, y + th / 2 - 34), "Comment", font=bk.font("InterDisplay-ExtraBold", 54),
                   fill=WHITE, anchor="mm")
            d.text((x + tw / 2, y + th / 2 + 36), f"1 - {len(pictures)}", font=bk.font("InterDisplay-Black", 64),
                   fill=BRASS, anchor="mm")
    d.text((RW / 2, top + 3 * (th + gap) + 40), handle, font=bk.font("Inter-SemiBold", 32), fill=FAINT, anchor="mm")
    return frame


def ask_card(picture: str, title: str, sub: str) -> Image.Image:
    """The comment question over the last picture, blurred and darkened (the topic reels)."""
    big = _cover(picture).resize((RW, RH), Image.LANCZOS).filter(ImageFilter.GaussianBlur(18))
    frame = Image.blend(big, Image.new("RGB", (RW, RH), INK), 0.55).convert("RGBA")
    f, lines = bk._fit_lines(title, lambda n: bk.font("InterDisplay-Black", n), 100, 60, RW - 2 * X, 3)
    y = 820 - round(f.size * 1.1) * (len(lines) - 1) / 2
    out = []
    for line in lines:
        out.append((RW / 2, y, line, f, WHITE, "ms"))
        y += round(f.size * 1.1)
    out.append((RW / 2, y + 40, sub, bk.font("InterDisplay-ExtraBold", 56), BRASS, "ms"))
    return Image.alpha_composite(frame, bk._shadowed(out)).convert("RGB")


def _encode(frames, secs, seed, out):
    wav = Path(out).with_suffix(".music.wav")
    music.write_wav(wav, music.render(seed, secs))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}",
           "-r", str(FPS), "-i", "-", "-i", str(wav), "-t", str(secs), "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for fr in frames:
        proc.stdin.write(fr.convert("RGB").tobytes())
    proc.stdin.close()
    code = proc.wait()
    wav.unlink(missing_ok=True)
    if code != 0:
        raise bk.KitError("FFMPEG_FAILED")


def _fade_in(layer, t, start, k=0.22):
    a = max(0.0, min(1.0, (t - start) / k))
    return None if a <= 0 else (layer if a >= 1 else bk._fade(layer, a))


def listicle(spec: dict, out: str | Path, item_secs: float = 3.2) -> float:
    """Render the list reel; returns its length in seconds."""
    disc = spec["brand"]["disclosure"]
    hook, items, ask = spec["hook"], spec["items"], spec["ask"]
    hook_bigs = [_cover(p) for p in hook["images"][:3]]
    bigs = [_cover(it["image"]) for it in items]
    hook_lay = hook_layer(hook.get("eyebrow", ""), hook["title"], hook["sub"], disc)
    phone = bk.phone_layer(spec)
    counted = [it for it in items if it.get("count", True)]   # a closing tip is not one of the "4 tricks"
    lays = []
    for it in items:
        lay = Image.alpha_composite(item_layer(it["title"], it["sub"], disc, it.get("tag", "")), phone)
        if it.get("count", True):
            lay = Image.alpha_composite(lay, counter_layer(counted.index(it) + 1, len(counted)))
        lays.append(lay)
    if ask.get("grid"):
        ask_frame = ask_grid([it["image"] for it in items], ask["title"], ask["sub"], spec["brand"]["handle"])
    else:
        ask_frame = ask_card(items[-1]["image"], ask["title"], ask["sub"])
    end = bk.end_layer(spec)
    t_hook = HOOK_SHOT * len(hook_bigs)
    t_items = t_hook + len(items) * item_secs
    secs = round(t_items + ASK_SECS + END_SECS, 2)

    def frames():
        for i in range(int(round(secs * FPS))):
            t = i / FPS
            if t < t_hook:                                   # hook montage: quick cuts under the title
                k = int(t / HOOK_SHOT)
                fr = Image.alpha_composite(_push(hook_bigs[k], (t - k * HOOK_SHOT) / HOOK_SHOT, 0.06), hook_lay)
            elif t < t_items:
                k = int((t - t_hook) / item_secs)
                t0 = t_hook + k * item_secs
                u = (t - t0) / item_secs
                prev = hook_bigs[-1] if k == 0 else bigs[k - 1]
                if t - t0 < WHIP:                            # whip pan in from the last shot
                    fr = bk._whip(_push(prev, 1.0, 0.06 if k == 0 else 0.08), _push(bigs[k], 0.0), (t - t0) / WHIP)
                else:
                    fr = _push(bigs[k], u, 0.08, 0.25 if k % 2 else -0.25)
                    lay = _fade_in(lays[k], t, t0 + WHIP)
                    if lay is not None:
                        fr = Image.alpha_composite(fr, lay)
            elif t < t_items + ASK_SECS:
                fr = ask_frame
                a = min(1.0, (t - t_items) / 0.25)
                if a < 1:
                    fr = Image.blend(_push(bigs[-1], 1.0).convert("RGB"), ask_frame, a)
            else:
                a = min(1.0, (t - t_items - ASK_SECS) / 0.3)
                fr = Image.blend(ask_frame, end, a) if a < 1 else end
            yield fr
    _encode(frames(), secs, spec["seed"], out)
    return secs


def before_after(spec: dict, out: str | Path) -> float:
    """Plain room -> wipe -> design -> both stacked -> question -> end card."""
    disc = spec["brand"]["disclosure"]
    before, after = _cover(spec["before"]), _cover(spec["after"])
    hook = hook_layer(spec.get("eyebrow", ""), spec["hook"], spec["hook_sub"], disc)
    label_a = Image.alpha_composite(item_layer(spec["after_label"], spec["after_sub"], disc), bk.phone_layer(spec))
    t_b, t_w, t_a, t_s = 2.2, 1.1, 3.0, 3.2
    stack = Image.new("RGB", (RW, RH), INK)
    half = RH // 2
    for k, (src, name) in enumerate(((spec["before"], spec["before_tag"]), (spec["after"], spec["after_tag"]))):
        tile = bk.cover(Image.open(src).convert("RGB"), (RW, half - 3))
        stack.paste(tile, (0, k * (half + 3)))
        lay = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
        _pill(ImageDraw.Draw(lay), (X, k * (half + 3) + 40), name, bk.font("Inter-ExtraBold", 34),
              (20, 16, 12, 210) if k == 0 else (243, 208, 152, 240), WHITE if k == 0 else INK)
        stack = Image.alpha_composite(stack.convert("RGBA"), lay).convert("RGB")
    ImageDraw.Draw(stack).rectangle([0, half - 3, RW, half + 3], fill=(243, 208, 152))
    ask = ask_card(spec["after"], spec["ask_title"], spec["ask_sub"])
    end = bk.end_layer(spec)
    secs = round(t_b + t_w + t_a + t_s + ASK_SECS + END_SECS, 2)

    def frames():
        for i in range(int(round(secs * FPS))):
            t = i / FPS
            if t < t_b:
                fr = Image.alpha_composite(_push(before, t / (t_b + t_w), 0.05), hook)
            elif t < t_b + t_w:                              # the wipe: the design slides over the plain room
                u = bk.ease((t - t_b) / t_w)
                cut = int(RW * u)
                fr = _push(before, t / (t_b + t_w), 0.05)
                if cut > 0:
                    fr.paste(_push(after, 0.0, 0.06).crop((0, 0, cut, RH)), (0, 0))
                    ImageDraw.Draw(fr).rectangle([cut - 4, 0, cut + 4, RH], fill=(243, 208, 152, 255))
            elif t < t_b + t_w + t_a:
                t0 = t_b + t_w
                fr = Image.alpha_composite(_push(after, (t - t0) / t_a, 0.06), label_a)
            elif t < t_b + t_w + t_a + t_s:
                t0 = t_b + t_w + t_a
                a = min(1.0, (t - t0) / 0.25)
                fr = stack if a >= 1 else Image.blend(_push(after, 1.0, 0.06).convert("RGB"), stack, a)
            elif t < secs - END_SECS:
                t0 = secs - END_SECS - ASK_SECS
                a = min(1.0, (t - t0) / 0.25)
                fr = ask if a >= 1 else Image.blend(stack, ask, a)
            else:
                a = min(1.0, (t - (secs - END_SECS)) / 0.3)
                fr = Image.blend(ask, end, a) if a < 1 else end
            yield fr
    _encode(frames(), secs, spec["seed"], out)
    return secs
