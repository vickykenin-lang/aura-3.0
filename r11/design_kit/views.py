"""Other sides of a concept room, for the 360-degree reel (founder, 6 Dec 2026: "360 view add karo").

The accepted render goes to FLUX.2 klein 4B as a reference image (the content-studio Worker's
reference-edit endpoint, /drawing) with a prompt that turns the camera: right wall, the wall behind
the camera, left wall. With the render itself that makes four views, one per quarter turn, and the
reel whip-pans through them as if the camera turns around once inside the room.

Each view is checked in code (not a copy or a mirror of the render, same colour palette, not blank)
and by the vision model (same design, a different side of the room, photorealistic, nothing broken,
no people or text). A view that fails is left out; fewer than three good views means no 360 reel.

    python r11/design_kit/views.py campaigns/r11/concepts/auto-20261206.jpg --room "dining area" --out out
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

TURNS = (
    ("right", "the camera has turned 90 degrees to the right, so it now looks at the right-hand wall of the room"),
    ("back", "the camera has turned around 180 degrees, so it now looks at the wall that was behind the camera"),
    ("left", "the camera has turned 90 degrees to the left, so it now looks at the left-hand wall of the room"),
)
PROMPT = ("Image 0 is a photograph of one side of a {room}. Make a new photograph of the same {room} from the same "
          "standing position at eye level, but {turn}. It is one continuous room: keep exactly the same interior "
          "design, style, colour palette, materials, flooring, wall finishes, ceiling design and lighting, and the "
          "same family of furniture and decor. Furnish that side the way a premium interior designer would for a "
          "{room}. Photorealistic wide-angle architectural photograph, vertical composition, realistic proportions, "
          "sharp focus. No people, no text, no letters, no logos.")
REF_MAX = 511   # Workers AI: every input image must be smaller than 512 x 512


def reference_jpeg(img: Image.Image) -> bytes:
    ref = img.convert("RGB")
    ref.thumbnail((REF_MAX, REF_MAX), Image.LANCZOS)
    buf = io.BytesIO()
    ref.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _small(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB").resize((64, 80), Image.BILINEAR), dtype=float)


def _lab_mean(img: Image.Image) -> np.ndarray:
    lab = np.asarray(img.convert("RGB").resize((64, 80)).convert("LAB"), dtype=float)
    return lab.reshape(-1, 3).mean(axis=0)


def view_metrics(render: Image.Image, view: Image.Image) -> dict:
    a, b = _small(render), _small(view)
    return {"spread": float(b.std()), "diff": float(np.abs(a - b).mean()),
            "mirror_diff": float(np.abs(_small(ImageOps.mirror(render)) - b).mean()),
            "palette_shift": float(np.abs(_lab_mean(render) - _lab_mean(view)).max())}


def check_view(render: Image.Image, view: Image.Image) -> list[str]:
    """Deterministic checks of one generated view against the render."""
    m, issues = view_metrics(render, view), []
    if m["spread"] < 12:
        issues.append("VIEW_BLANK")
    if m["diff"] < 12:
        issues.append(f"VIEW_SAME_AS_RENDER:{m['diff']:.0f}")
    elif m["mirror_diff"] < 12:
        issues.append(f"VIEW_MIRROR_OF_RENDER:{m['mirror_diff']:.0f}")
    if m["palette_shift"] > 45:
        issues.append(f"VIEW_PALETTE_CHANGED:{m['palette_shift']:.0f}")
    return issues


def vision_check(studio, render: Image.Image, view: Image.Image, room: str, parse_json, jpeg) -> list[str]:
    """Vision model: is image 2 another side of the same designed room?"""
    v = parse_json(studio.vision(
        f"Image 1 is a photo of a {room} designed by an interior design studio. Image 2 should show another side "
        "of the same room. Answer with JSON: same_design (true if image 2 clearly has the same interior style, "
        "colour palette, materials and finishes as image 1, so both could be one room), different_view (true if "
        "image 2 shows a different wall or side of the room, not the same view and not a mirrored copy), "
        "photorealistic (image 2 looks like a real photo), distorted_or_broken_objects (image 2 has melted, warped "
        "or impossible furniture or geometry), people_present, text_present (any letters, numbers or logos in "
        'image 2). Reply with one JSON object only, like {"same_design": true, "different_view": true, '
        '"photorealistic": true, "distorted_or_broken_objects": false, "people_present": false, "text_present": false}.',
        [jpeg(render, 85, 768), jpeg(view, 85, 768)]))
    want = {"same_design": True, "different_view": True, "photorealistic": True,
            "distorted_or_broken_objects": False, "people_present": False, "text_present": False}
    return [f"VISION_{k.upper()}" for k, good in want.items() if v.get(k) is not good]


def make_view(studio, render: Image.Image, room: str, turn: str) -> Image.Image:
    w, h = render.size
    scale = 1024 / max(w, h) if max(w, h) > 1024 else 1
    ow, oh = int(w * scale) // 16 * 16, int(h * scale) // 16 * 16
    raw = studio.drawing(PROMPT.format(room=room, turn=turn), reference_jpeg(render), ow, oh)
    return Image.open(io.BytesIO(raw)).convert("RGB").resize((w, h), Image.LANCZOS)


def make_views(studio, render: Image.Image, room: str, parse_json, jpeg, log=None) -> list[tuple[str, Image.Image]]:
    """The views that pass every check, in turning order (right, back, left)."""
    good = []
    for name, turn in TURNS:
        view = make_view(studio, render, room, turn)
        issues = check_view(render, view)
        if not issues:
            issues = vision_check(studio, render, view, room, parse_json, jpeg)
        if log is not None:
            log.append({"view": name, "issues": issues})
        if not issues:
            good.append((name, view))
    return good


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--room", action="append", help="room of each image, in order")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from content_agent import Studio, jpeg, parse_json
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report, studio = {}, Studio()
    for i, p in enumerate(a.images):
        room = (a.room or [])[i] if a.room and i < len(a.room) else "room"
        render = Image.open(p).convert("RGB")
        stem, entry = Path(p).stem, {"room": room, "views": {}}
        strip = Image.new("RGB", (render.width * 4 + 72, render.height), "white")
        strip.paste(render, (0, 0))
        for k, (name, turn) in enumerate(TURNS, 1):
            try:
                view = make_view(studio, render, room, turn)
            except Exception as e:   # one failed call must not hide the others
                entry["views"][name] = {"error": f"{type(e).__name__}: {e}"[:300]}
                continue
            issues = check_view(render, view)
            try:
                issues += vision_check(studio, render, view, room, parse_json, jpeg)
            except Exception as e:
                issues.append(f"VISION_ERROR:{e}"[:120])
            view.save(out / f"{stem}-{name}.jpg", quality=92)
            strip.paste(view, (k * (render.width + 24), 0))
            entry["views"][name] = {"issues": issues, "metrics": view_metrics(render, view)}
        strip.save(out / f"{stem}-strip.jpg", quality=86)
        report[p] = entry
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
