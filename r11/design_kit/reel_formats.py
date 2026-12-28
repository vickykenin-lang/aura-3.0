"""New reel formats (founder, 27-28 Dec 2026: "Sare format lo random"), after a look at interior reels in India
that broke out: many different pictures in one reel, a numbered list the viewer can follow (01/05), big
readable text, a question that is easy to answer in the comments, and a short end card.

spec["format_reel"] says what to show; spec["voice"] (optional) holds one voiceover line per segment.

  list kinds (options, psychology, contractor, world_style): hook montage (three quick shots under the title)
      -> one shot per item, each with a counter, a title and a line -> the comment question -> the end card.
  before_after: the plain room with the hook -> a wipe reveals the design -> both stacked -> the question ->
      the end card.

Every picture of ours says "Design concept" on screen; a stock photo says whose photo it is instead.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_kit as bk   # noqa: E402
import music            # noqa: E402

LIST_KINDS = ("options", "psychology", "contractor", "world_style")
KINDS = LIST_KINDS + ("before_after",)

RW, RH, FPS = bk.RW, bk.RH, bk.FPS
X = bk.REEL_X
BRASS = bk.BRASS
WHITE = (255, 255, 255, 255)
SOFT = (246, 240, 230, 245)
FAINT = (236, 230, 220, 215)
INK = (14, 11, 8)

HOOK_SHOT = 0.75      # each of the three hook shots (text-only reel)
WHIP = 0.32           # whip pan between items
ITEM_SECS = {"options": 3.0, "psychology": 3.6, "contractor": 3.6, "world_style": 3.4}
ASK_SECS = 2.8        # comment question
END_SECS = 1.3        # end card (0.3 s of it is the fade in)
BA = {"before": 2.2, "wipe": 1.1, "after": 3.0, "stack": 3.2}

# where the text is drawn, for the reviewer's OCR (x0, y0, x1, y1)
HOOK_BOX = (40, 300, 1040, 1130)
ITEM_BOX = (40, 960, 1040, 1545)
ASK_BOX = (40, 560, 1040, 1140)
GRID_BOX = (40, 200, 1040, 420)
PHONE_BOX = (70, 190, 1000, 280)


class FormatError(bk.KitError):
    pass


# ---------- pictures ----------
def load_images(root: Path, fr: dict) -> list[Image.Image]:
    out = []
    for im in fr["images"]:
        p = root / im["path"]
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != im["sha256"]:
            raise FormatError(f"FORMAT_IMAGE_SHA256_MISMATCH:{im['path']}")
        out.append(Image.open(p).convert("RGB"))
    return out


def _big(im: Image.Image) -> Image.Image:
    """The picture scaled to cover the 9:16 frame at 2x, for the push-in."""
    k = max(2 * RW / im.width, 2 * RH / im.height)
    return im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)


def _push(big: Image.Image, u: float, zoom=0.08, drift=0.0) -> Image.Image:
    """Frame of a slow push in (u: 0..1), optionally drifting sideways."""
    h = big.height / (1.0 + zoom * bk.ease(min(1.0, max(0.0, u))))
    w = h * RW / RH
    cx = big.width / 2 + drift * (big.width - w) / 2 * (2 * bk.ease(min(1.0, max(0.0, u))) - 1)
    return bk._shot(big, bk._window(big, cx, big.height / 2, h))


# ---------- text layers ----------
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


def hook_layer(eyebrow: str, title: str, sub: str, note: str) -> Image.Image:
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
    out.append((X, 1508, note, bk.font("Inter-Regular", 26), FAINT, "ls"))
    layer = Image.alpha_composite(bk.top_scrim(), bk._shadowed(out))
    if eyebrow:
        _pill(ImageDraw.Draw(layer), (X, 250), eyebrow.upper(), bk.font("Inter-ExtraBold", 28), (243, 208, 152, 235), INK)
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


def item_layer(title: str, sub: str, note: str, tag: str = "") -> Image.Image:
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
    out.append((X, 1516, note, bk.font("Inter-Regular", 26), FAINT, "ls"))
    return Image.alpha_composite(item_scrim(), bk._shadowed(out))


def ask_grid(pictures: list[Image.Image], title: str, sub: str, handle: str) -> Image.Image:
    """The options in a grid, numbered, with the comment question (the "options" reel)."""
    frame = Image.new("RGB", (RW, RH), INK)
    d = ImageDraw.Draw(frame)
    f, _ = bk._fit_lines(title, lambda n: bk.font("InterDisplay-Black", n), 84, 56, RW - 2 * X, 1)
    d.text((RW / 2, 300), title, font=f, fill=WHITE, anchor="ms")
    d.text((RW / 2, 384), sub, font=bk.font("InterDisplay-ExtraBold", 52), fill=BRASS, anchor="ms")
    cols, gap, top, th = 2, 26, 450, 330
    tw = (RW - 2 * 70 - gap) // cols
    fn = bk.font("Inter-Black", 44)
    tiles = len(pictures) + len(pictures) % 2          # an odd count leaves one tile for the question
    for i in range(tiles):
        x = 70 + (i % cols) * (tw + gap)
        y = top + (i // cols) * (th + gap)
        if i < len(pictures):
            tile = bk.cover(pictures[i], (tw, th))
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
    rows = (tiles + 1) // 2
    d.text((RW / 2, top + rows * (th + gap) + 40), handle, font=bk.font("Inter-SemiBold", 32), fill=FAINT, anchor="mm")
    return frame


def ask_card(picture: Image.Image, title: str, sub: str) -> Image.Image:
    """The comment question over a picture, blurred and darkened."""
    big = bk.cover(picture, (RW, RH)).filter(ImageFilter.GaussianBlur(18))
    frame = Image.blend(big, Image.new("RGB", (RW, RH), INK), 0.55).convert("RGBA")
    f, lines = bk._fit_lines(title, lambda n: bk.font("InterDisplay-Black", n), 100, 60, RW - 2 * X, 3)
    y = 820 - round(f.size * 1.1) * (len(lines) - 1) / 2
    out = []
    for line in lines:
        out.append((RW / 2, y, line, f, WHITE, "ms"))
        y += round(f.size * 1.1)
    out.append((RW / 2, y + 40, sub, bk.font("InterDisplay-ExtraBold", 56), BRASS, "ms"))
    return Image.alpha_composite(frame, bk._shadowed(out)).convert("RGB")


# ---------- timing ----------
def timeline(spec: dict) -> tuple[list[float], float]:
    """Start of each segment and the reel's length. List reels: hook, each item, the question, then the end
    card. before_after: before (with the wipe), after, both stacked, the question, then the end card. With a
    voiceover a segment lasts at least as long as its line plus a breath."""
    fr = spec["format_reel"]
    said = [ln["seconds"] for ln in (spec.get("voice") or {}).get("lines", [])]
    if fr["kind"] == "before_after":
        durs = [BA["before"] + BA["wipe"], BA["after"], BA["stack"], ASK_SECS]
        if said:
            if len(said) != 3:
                raise FormatError("VOICE_NEEDS_3_LINES")
            durs = [max(durs[0], said[0] + 0.4), max(durs[1], said[1] + 0.5), 2.4, max(durs[3], said[2] + 0.5)]
    else:
        n = len(fr["items"])
        durs = [HOOK_SHOT * 3] + [ITEM_SECS[fr["kind"]]] * n + [ASK_SECS]
        if said:
            if len(said) != n + 2:
                raise FormatError(f"VOICE_NEEDS_{n + 2}_LINES")
            durs = [max(durs[0], said[0] + 0.35)] + [max(d, s + 0.55) for d, s in zip(durs[1:], said[1:])]
    starts = [0.0]
    for d in durs:
        starts.append(round(starts[-1] + d, 3))
    return starts, round(starts[-1] + END_SECS, 3)


def voice_offsets(spec: dict) -> list[float]:
    """When each voiceover line starts: a beat after its segment begins (before_after: the third line is
    said over the question, not over the stacked pictures)."""
    starts, _ = timeline(spec)
    if spec["format_reel"]["kind"] == "before_after":
        return [starts[0] + 0.1, starts[1] + 0.15, starts[3] + 0.1]
    return [starts[0] + 0.1] + [s + 0.25 for s in starts[1:-1]]


def ocr_frames(spec: dict) -> list[dict]:
    """Moments the reviewer reads back with OCR, the text each must show and where it is drawn."""
    fr = spec["format_reel"]
    starts, _ = timeline(spec)
    mid = lambda i, k=0.6: round(starts[i] + k * (starts[i + 1] - starts[i]), 3)   # noqa: E731
    if fr["kind"] == "before_after":
        return [{"t": round(min(1.4, BA["before"] - 0.3), 3), "texts": [fr["hook"]["title"], fr["hook"]["sub"]],
                 "box": list(HOOK_BOX), "phone": False},
                {"t": mid(1), "texts": [fr["after"]["title"], fr["after"]["sub"]], "box": list(ITEM_BOX), "phone": True},
                {"t": mid(3), "texts": [fr["ask"]["title"], fr["ask"]["sub"]], "box": list(ASK_BOX), "phone": False}]
    out = [{"t": round(HOOK_SHOT * 1.6, 3), "texts": [fr["hook"]["title"], fr["hook"]["sub"]], "box": list(HOOK_BOX),
            "phone": False}]
    for i, it in enumerate(fr["items"], 1):
        # a one-word title ("Arch") is too short for a tolerant OCR match; its line below is read instead
        texts = [it["title"], it["sub"]] if len(re.sub(r"[^a-z0-9]", "", it["title"].lower())) >= 6 else [it["sub"]]
        out.append({"t": mid(i), "texts": texts, "box": list(ITEM_BOX), "phone": True})
    ask = fr["ask"]
    out.append({"t": mid(len(fr["items"]) + 1), "texts": [ask["title"], ask["sub"]],
                "box": list(GRID_BOX if ask.get("grid") else ASK_BOX), "phone": False})
    return out


# ---------- sound ----------
def load_voice(root: Path, spec: dict) -> list:
    voice = spec.get("voice")
    if not voice:
        return []
    import numpy as np
    out = []
    for ln in voice["lines"]:
        p = root / ln["path"]
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != ln["sha256"]:
            raise FormatError("VOICE_SHA256_MISMATCH")
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-f", "f32le", "-ac", "1", "-ar", "44100", "-"],
                           capture_output=True)
        if r.returncode != 0:
            raise FormatError("VOICE_UNREADABLE")
        out.append(np.frombuffer(r.stdout, dtype=np.float32).copy())
    return out


def mix_voice(music_audio, lines, offsets):
    """Lay each voice line over the music at its offset; the music ducks under the voice."""
    import numpy as np
    sr = 44100
    n = len(music_audio)
    voice = np.zeros(n, dtype=np.float32)
    duck = np.zeros(n, dtype=np.float32)
    voiced = np.concatenate(lines)
    gain = 0.13 / (np.sqrt((voiced ** 2).mean()) + 1e-9)            # about -18 dBFS speech
    gain = min(gain, 0.92 / (np.abs(voiced).max() + 1e-9))
    for x, t in zip(lines, offsets):
        a = int(t * sr)
        b = min(n, a + len(x))
        if a >= n:
            break
        voice[a:b] += x[:b - a] * gain
        lo, hi = max(0, a - int(0.15 * sr)), min(n, b + int(0.25 * sr))
        duck[lo:hi] = 1.0
    k = int(0.12 * sr)
    duck = np.convolve(duck, np.ones(k, dtype=np.float32) / k, mode="same")
    mix = music_audio * (1.0 - 0.62 * duck)[:, None] + voice[:, None]
    peak = np.abs(mix).max()
    return mix / peak * 0.97 if peak > 0.97 else mix


def _encode(frames, secs, spec, out, voice_lines):
    wav = Path(out).with_suffix(".music.wav")
    audio = music.render(spec["kit_id"], secs)
    if voice_lines:
        audio = mix_voice(audio, voice_lines, voice_offsets(spec))
    music.write_wav(wav, audio)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}",
           "-r", str(FPS), "-i", "-", "-i", str(wav), "-t", str(secs), "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for fr in frames:
            proc.stdin.write(fr.convert("RGB").tobytes())
    finally:
        proc.stdin.close()
        code = proc.wait()
        wav.unlink(missing_ok=True)
    if code != 0:
        raise FormatError("FFMPEG_FAILED")


def _fade_in(layer, t, start, k=0.22):
    a = max(0.0, min(1.0, (t - start) / k))
    return None if a <= 0 else (layer if a >= 1 else bk._fade(layer, a))


def _note(fr: dict, idx: int, disc: str) -> str:
    return fr["images"][idx].get("credit") or disc


# ---------- the two layouts ----------
def render_list(root: Path, spec: dict, out: Path, voice_lines=()) -> float:
    fr, disc = spec["format_reel"], spec["brand"]["disclosure"]
    pics = load_images(root, fr)
    bigs = {}

    def big(i):
        if i not in bigs:
            bigs[i] = _big(pics[i])
        return bigs[i]

    hook, items, ask = fr["hook"], fr["items"], fr["ask"]
    hook_idx = hook["images"][:3]
    hook_lays = [hook_layer(hook.get("eyebrow", ""), hook["title"], hook["sub"], _note(fr, i, disc)) for i in hook_idx]
    phone = bk.phone_layer(spec)
    counted = [i for i, it in enumerate(items) if it.get("count", True)]
    lays = []
    for i, it in enumerate(items):
        lay = Image.alpha_composite(item_layer(it["title"], it["sub"], _note(fr, it["image"], disc), it.get("tag", "")),
                                    phone)
        if i in counted:
            lay = Image.alpha_composite(lay, counter_layer(counted.index(i) + 1, len(counted)))
        lays.append(lay)
    if ask.get("grid"):
        ask_frame = ask_grid([pics[it["image"]] for it in items], ask["title"], ask["sub"], spec["brand"]["handle"])
    else:
        ask_frame = ask_card(pics[ask["image"]], ask["title"], ask["sub"])
    end = bk.end_layer(spec)
    starts, secs = timeline(spec)
    t_hook, t_items, t_ask = starts[1], starts[-2], starts[-1]
    shot = t_hook / len(hook_idx)
    last = items[-1]["image"]

    def frames():
        for f in range(int(round(secs * FPS))):
            t = f / FPS
            if t < t_hook:                                   # hook montage: quick cuts under the title
                k = min(len(hook_idx) - 1, int(t / shot))
                yield Image.alpha_composite(_push(big(hook_idx[k]), (t - k * shot) / shot, 0.06), hook_lays[k])
            elif t < t_items:
                k = max(j for j in range(len(items)) if starts[j + 1] <= t)
                t0, t1 = starts[k + 1], starts[k + 2]
                cur = items[k]["image"]
                prev = hook_idx[-1] if k == 0 else items[k - 1]["image"]
                if t - t0 < WHIP:                            # whip pan in from the last shot
                    yield bk._whip(_push(big(prev), 1.0, 0.06 if k == 0 else 0.08), _push(big(cur), 0.0),
                                   (t - t0) / WHIP)
                else:
                    frame = _push(big(cur), (t - t0) / (t1 - t0), 0.08, 0.25 if k % 2 else -0.25)
                    lay = _fade_in(lays[k], t, t0 + WHIP)
                    yield Image.alpha_composite(frame, lay) if lay is not None else frame
            elif t < t_ask:
                a = min(1.0, (t - t_items) / 0.25)
                yield ask_frame if a >= 1 else Image.blend(_push(big(last), 1.0).convert("RGB"), ask_frame, a)
            else:
                a = min(1.0, (t - t_ask) / 0.3)
                yield Image.blend(ask_frame, end, a) if a < 1 else end
    _encode(frames(), secs, spec, out, voice_lines)
    return secs


def render_before_after(root: Path, spec: dict, out: Path, voice_lines=()) -> float:
    fr, disc = spec["format_reel"], spec["brand"]["disclosure"]
    pics = load_images(root, fr)
    before_img, after_img = pics[fr["before_image"]], pics[fr["after_image"]]
    before, after = _big(before_img), _big(after_img)
    hook = hook_layer(fr["hook"].get("eyebrow", ""), fr["hook"]["title"], fr["hook"]["sub"], disc)
    label_a = Image.alpha_composite(item_layer(fr["after"]["title"], fr["after"]["sub"], disc), bk.phone_layer(spec))
    half = RH // 2
    stack = Image.new("RGBA", (RW, RH), INK + (255,))
    for k, (src, name) in enumerate(((before_img, fr["before_tag"]), (after_img, fr["after_tag"]))):
        stack.paste(bk.cover(src, (RW, half - 3)), (0, k * (half + 3)))
        _pill(ImageDraw.Draw(stack), (X, k * (half + 3) + 40), name, bk.font("Inter-ExtraBold", 34),
              (20, 16, 12, 210) if k == 0 else (243, 208, 152, 240), WHITE if k == 0 else INK)
    ImageDraw.Draw(stack).rectangle([0, half - 3, RW, half + 3], fill=(243, 208, 152, 255))
    ImageDraw.Draw(stack).text((X, RH - 60), disc, font=bk.font("Inter-Regular", 26), fill=FAINT, anchor="ls")
    stack = stack.convert("RGB")
    ask = ask_card(after_img, fr["ask"]["title"], fr["ask"]["sub"])
    end = bk.end_layer(spec)
    starts, secs = timeline(spec)
    t_wipe = starts[1] - BA["wipe"]

    def frames():
        for f in range(int(round(secs * FPS))):
            t = f / FPS
            if t < t_wipe:
                yield Image.alpha_composite(_push(before, t / starts[1], 0.05), hook)
            elif t < starts[1]:                              # the wipe: the design slides over the plain room
                cut = int(RW * bk.ease((t - t_wipe) / BA["wipe"]))
                frame = _push(before, t / starts[1], 0.05)
                if cut > 0:
                    frame.paste(_push(after, 0.0, 0.06).crop((0, 0, cut, RH)), (0, 0))
                    ImageDraw.Draw(frame).rectangle([cut - 4, 0, cut + 4, RH], fill=(243, 208, 152, 255))
                yield frame
            elif t < starts[2]:
                u = (t - starts[1]) / (starts[2] - starts[1])
                frame = _push(after, u, 0.06)
                lay = _fade_in(label_a, t, starts[1] + 0.15)
                yield Image.alpha_composite(frame, lay) if lay is not None else frame
            elif t < starts[3]:
                a = min(1.0, (t - starts[2]) / 0.25)
                yield stack if a >= 1 else Image.blend(_push(after, 1.0, 0.06).convert("RGB"), stack, a)
            elif t < starts[4]:
                a = min(1.0, (t - starts[3]) / 0.25)
                yield ask if a >= 1 else Image.blend(stack, ask, a)
            else:
                a = min(1.0, (t - starts[4]) / 0.3)
                yield Image.blend(ask, end, a) if a < 1 else end
    _encode(frames(), secs, spec, out, voice_lines)
    return secs


def build_reel(root: Path, spec: dict, out: Path, with_voice=True) -> dict:
    """Render the reel of spec["format_reel"]; returns the manifest entry (seconds, OCR frames, voice)."""
    kind = spec["format_reel"]["kind"]
    if kind not in KINDS:
        raise FormatError(f"UNKNOWN_FORMAT:{kind}")
    voice = load_voice(root, spec) if with_voice else []
    render = render_before_after if kind == "before_after" else render_list
    secs = render(root, spec, out, voice)
    return {"seconds": secs, "ocr_frames": ocr_frames(spec), "voice": bool(voice)}
