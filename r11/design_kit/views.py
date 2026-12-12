"""Other sides of a concept room, for the 360-degree reel (founder, 6 Dec 2026: "360 view add karo").

Each of the room's other three sides is drawn by FLUX.2 klein 4B from a prompt (the content-studio
Worker's /view endpoint): the side's own furniture, the way a designer would do it (bedroom: wardrobe
wall, window side, dresser side), in the concept's style, materials and colours. Giving the model the
render as a reference image does not work: tested 6 Dec 2026 with klein 4B and 9B, it kept the
render's camera and only swapped furniture. With the render itself that makes four views, and the reel
whip-pans through them as if the camera turns around inside the room.

Each view is checked in code (a new composition, not a copy or mirror of the render; similar colour
palette; not blank) and by the vision model (same design as the render, a different side of the room,
photorealistic, nothing broken, no people or text); the content agent adds its strict image QA. A view
that fails is left out; the 360 reel needs all three.

    python r11/design_kit/views.py campaigns/r11/concepts/auto-20261204.jpg --out out
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

# The other three sides of each room, as an interior designer would furnish them. A plain "turn the
# camera" prompt came back as the same photo with small changes (test run, 6 Dec 2026), so each view
# names a different wall and what stands there, which forces a new composition in the same design.
SIDES = {
    "Living room": ("the TV wall: a designed TV panel with a slim TV and a low TV unit with closed cabinets",
                    "the window side: large windows with sheer and blackout curtains, an accent lounge chair and a floor lamp",
                    "the entrance side: the room's doorway with a slim console table, a mirror and art"),
    "Bedroom": ("the wardrobe wall: floor-to-ceiling wardrobe shutters with integrated lighting",
                "the window side: a window with layered curtains, a cosy reading chair and a floor lamp",
                "the dresser side: a dresser unit with a mirror, a pouf and the bedroom door"),
    "Kitchen": ("the tall-unit wall: tall cabinets with a built-in oven and microwave and a refrigerator niche",
                "the sink side: the sink under a window, with countertop and wall cabinets",
                "the breakfast side: a breakfast counter with two bar stools and pendant lights above it"),
    "Dining": ("the crockery wall: a crockery unit with fluted glass shutters and display lighting",
               "the window side: windows with sheer curtains, a planter and a bench",
               "the passage side: the opening towards the living room with a console and art"),
    "Kids room": ("the study wall: a study desk with a chair and open shelves above it",
                  "the wardrobe wall: a wardrobe with playful shutters and a soft rug",
                  "the play corner: a reading nook with floor cushions, a low bookshelf and toy bins"),
    "Wardrobe": ("the bed wall: the bed with its headboard and bedside tables",
                 "the window side: a window with curtains and a reading chair",
                 "the dresser side: a dressing unit with a mirror and the bedroom door"),
    "Pooja unit": ("the seating side: a sofa with cushions, a side table and a floor lamp",
                   "the window side: a window with sheer curtains and a planter",
                   "the entrance side: a doorway with a slim console and art"),
    "Home office": ("the storage wall: full-height shelves and closed cabinets",
                    "the window side: a window with blinds, a lounge chair and a side table",
                    "the door side: a low credenza with art above it and the room door"),
    "Balcony": ("the railing side: the glass railing lined with planter boxes and a pair of outdoor lounge chairs "
                "facing the city view beyond it",
                "the wall side: an outdoor wall with a vertical garden and warm wall lights",
                "the door side: the glass sliding door into the living room with tall planters"),
    "Foyer": ("the main door: the entrance door with a designed door frame and a side wall panel",
              "the passage side: the opening into the living room with a ceiling light and art",
              "the side wall: an art niche with a console and a vase"),
    "TV wall": ("the sofa side: a sofa with cushions, side tables and art above it",
                "the window side: windows with curtains and an accent chair",
                "the entrance side: the room's doorway with a console and a mirror"),
    "Guest room": ("the wardrobe wall: a wardrobe with shutters and a full-length mirror",
                   "the window side: a window with curtains and a reading chair",
                   "the door side: a luggage bench, a wall mirror and the room door"),
    "Powder room": ("the door side: the powder room door with a tall planter and framed art",
                    "the side wall: a lit wall niche with decor objects above a slim ledge",
                    "the far wall: a feature wall with wall sconces and a small bench"),
    "Bar unit": ("the seating side: lounge chairs with a side table and a floor lamp",
                 "the window side: a window with curtains, a planter and an accent chair",
                 "the entrance side: the opening into the room with a console and art"),
}
DEFAULT_SIDES = ("the opposite wall of the room", "the window side of the room", "the entrance side of the room")
PROMPT = ("Award-winning interior design portfolio photograph of {side}, in a premium {style} {room} {place}, designed "
          "and styled by a luxury interior design studio. Style: {style_text}. The room's finishes, the same on every "
          "side: {finishes}. This home uses {materials}. {ceiling}layered textures, curated decor. Eye-level wide-angle "
          "architectural photography, vertical composition, {light}, realistic proportions and materials, high "
          "detail, sharp focus. No people. Absolutely no text, letters, logos or watermarks.")
def _small(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB").resize((64, 80), Image.BILINEAR), dtype=float)


def _lab_mean(img: Image.Image) -> np.ndarray:
    lab = np.asarray(img.convert("RGB").resize((64, 80)).convert("LAB"), dtype=float)
    return lab.reshape(-1, 3).mean(axis=0)


def _edges(img: Image.Image) -> np.ndarray:
    g = img.convert("L").resize((128, 160), Image.BILINEAR).filter(ImageFilter.FIND_EDGES)
    e = np.asarray(g.filter(ImageFilter.GaussianBlur(2)), dtype=float)
    e -= e.mean()
    return e / (np.linalg.norm(e) + 1e-9)


def _parts(img: Image.Image) -> list[Image.Image]:
    """The frame, its halves and three 40 % wide strips."""
    w, h = img.size
    boxes = [(0, 0, w, h), (0, 0, w // 2, h), (w // 2, 0, w, h), (0, 0, w, h // 2), (0, h // 2, w, h)]
    boxes += [(int(w * x), 0, int(w * (x + .4)), h) for x in (0, .3, .6)]
    return [img.crop(b) for b in boxes]


# Sides that look out of the room (a balcony's railing side: sky, city and greenery). Their colours are
# those of the render's own outward part, not of the whole render: on auto-20261211 the lower left of the
# render (railing and city) alone is 64 from the render's mean, and its railing side failed the palette
# check twice, at 52 and 62. Such a side is compared with the closest part of the render. Indoor sides
# keep the whole-frame comparison: the closest part lets 141 of 210 pairs of different concept renders
# through instead of 100.
OUTWARD = ("the railing side",)


def outward(prompt: str) -> bool:
    return any(f" of {side}:" in prompt for side in OUTWARD)


def view_metrics(render: Image.Image, view: Image.Image, look_out: bool = False) -> dict:
    mean = _lab_mean(view)
    parts = _parts(render) if look_out else [render]
    return {"spread": float(_small(view).std()),
            "layout": float((_edges(render) * _edges(view)).sum()),
            "mirror_layout": float((_edges(ImageOps.mirror(render)) * _edges(view)).sum()),
            "palette_shift": float(min(np.abs(_lab_mean(p) - mean).max() for p in parts))}


# Edge-map correlation with the render: the "turned camera" copies of the first test scored 0.81-0.94,
# 78 pairs of different concept photos 0.35 on average and 0.71 at most.
SAME_LAYOUT = 0.75


def check_view(render: Image.Image, view: Image.Image, look_out: bool = False) -> list[str]:
    """Deterministic checks of one generated view against the render; look_out: a side that looks out
    of the room (OUTWARD)."""
    m, issues = view_metrics(render, view, look_out), []
    if m["spread"] < 12:
        issues.append("VIEW_BLANK")
    if m["layout"] > SAME_LAYOUT:
        issues.append(f"VIEW_SAME_LAYOUT_AS_RENDER:{m['layout']:.2f}")
    elif m["mirror_layout"] > SAME_LAYOUT:
        issues.append(f"VIEW_MIRROR_OF_RENDER:{m['mirror_layout']:.2f}")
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
        "same_floor (true if the floor in image 2 has the same material and colour as the floor in image 1), "
        "photorealistic (image 2 looks like a real photo), distorted_or_broken_objects (image 2 has melted, warped "
        "or impossible furniture or geometry), people_present, text_present (any letters, numbers or logos in "
        'image 2). Reply with one JSON object only, like {"same_design": true, "different_view": true, "same_floor": true, '
        '"photorealistic": true, "distorted_or_broken_objects": false, "people_present": false, "text_present": false}.',
        [jpeg(render, 85, 768), jpeg(view, 85, 768)]))
    # same_floor: auto-20261213's sides passed every other check with a dark wood floor under a terracotta
    # floor render (designer review, 12 Dec 2026)
    want = {"same_design": True, "different_view": True, "same_floor": True, "photorealistic": True,
            "distorted_or_broken_objects": False, "people_present": False, "text_present": False}
    return [f"VISION_{k.upper()}" for k, good in want.items() if v.get(k) is not good]


def sides_for(label: str | None) -> tuple[str, ...]:
    return SIDES.get(label or "", DEFAULT_SIDES)


FINISHES = ("walls", "floor", "ceiling", "curtains", "wood", "upholstery", "metal", "lighting")


def describe_finishes(studio, render: Image.Image, parse_json, jpeg) -> str:
    """The render's finishes in a few words each (vision model), so the other sides match it. Colour
    names from the colour split alone were not enough: "olive" turned white sheers into green drapes."""
    keys = ", ".join(FINISHES)
    out = parse_json(studio.vision(
        "Describe the finishes of this interior design photo for an architect who must design the other walls "
        f"of the same room. For each of: {keys}, give 2 to 6 words with colour and material, like \"warm white "
        "matte paint\" or \"light oak wide planks\"; write \"none\" if the photo does not show it. Reply with one "
        f"JSON object only with exactly these keys: {keys}.", [jpeg(render, 85, 768)]))
    parts = [f"{k} {str(out.get(k, '')).strip().lower()[:60]}" for k in FINISHES
             if str(out.get(k, "")).strip() and str(out.get(k, "")).strip().lower() != "none"]
    if len(parts) < 3:
        raise ValueError("FINISHES_UNREADABLE")
    return "; ".join(parts)


# A feature label's room names the feature ("TV unit wall in a living room"); on the other sides that put
# the feature on every wall: auto-20261213's 360 reel showed a TV on all four sides. The sides name the
# room only.
SIDE_ROOM = {"TV wall": "living room", "Wardrobe": "bedroom", "Pooja unit": "living area", "Bar unit": "living area"}


def side_prompts(room: str, label: str | None, style: str, style_text: str, tiles: list, finishes: str,
                 setting: str | None = None, dna: dict | None = None) -> list[str]:
    """dna (v2): the render's palette and light, so the sides match it. The v2 style recipes carry no
    palette, and the sides of an evening render drawn in "natural light" failed the palette check on
    auto-20261213 (54 and 71)."""
    room = SIDE_ROOM.get(label or "", room)
    light = "realistic natural light"
    if dna:
        style_text = f"{style_text}. Colour palette: {dna['palette']}"
        light = f"lighting: {dna['light']}, realistic light"
    materials = ", ".join(f"{t['name'].lower()} ({t['use'].lower()})" if t.get("use") else t["name"].lower() for t in tiles[:4])
    place = setting or "in a modern Delhi NCR apartment"
    # the render's own ceiling is in the finishes (v2 ceilings vary); the stock line only when it is not
    ceiling = "" if setting or "ceiling " in finishes else "Designer false ceiling with cove lighting, "
    return [PROMPT.format(side=side, style=style, room=room, place=place, style_text=style_text, finishes=finishes,
                          materials=materials or "natural materials", ceiling=ceiling, light=light)
            for side in sides_for(label)]


def make_view(studio, render: Image.Image, prompt: str) -> Image.Image:
    w, h = render.size
    scale = 1024 / max(w, h) if max(w, h) > 1024 else 1
    ow, oh = int(w * scale) // 16 * 16, int(h * scale) // 16 * 16
    raw = studio.view(prompt, None, ow, oh)
    return Image.open(io.BytesIO(raw)).convert("RGB").resize((w, h), Image.LANCZOS)


ATTEMPTS = 2   # per side; the Worker's edit cap is 8 a day


def make_views(studio, render: Image.Image, room: str, prompts: list[str], parse_json, jpeg, qa=None,
               log=None) -> list[Image.Image] | None:
    """One view per prompt, in turning order, each passing every check; None as soon as a side fails
    ATTEMPTS times (the reel needs all of them). qa(view) -> list of issues: extra checks."""
    good = []
    for prompt in prompts:
        for _ in range(ATTEMPTS):
            view = make_view(studio, render, prompt)
            issues = check_view(render, view, outward(prompt))
            if not issues:
                issues = vision_check(studio, render, view, room, parse_json, jpeg)
            if not issues and qa:
                issues = qa(view)
            if log is not None:
                log.append({"side": prompt.split(" of ", 1)[1].split(":")[0][:40], "issues": issues})
            if not issues:
                good.append(view)
                break
        else:
            return None
    return good


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+", help="concept renders campaigns/r11/concepts/auto-YYYYMMDD.jpg")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sides", type=int, default=3, help="how many sides per image")
    a = ap.parse_args(argv)
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    import content_agent as ca
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report, studio = {}, ca.Studio()
    log = json.loads((here / "concepts.json").read_text())["concepts"]
    for p in a.images:
        stem = Path(p).stem
        spec = json.loads((here / "kits" / f"{stem}.json").read_text())
        room, style = log[stem]["room"], log[stem]["style"]
        label = next(lb for r, lb in ca.ROOMS if r == room)
        render = Image.open(p).convert("RGB")
        finishes = describe_finishes(studio, render, ca.parse_json, ca.jpeg)
        prompts = side_prompts(room, label, style, ca.STYLE_GUIDE[style], spec["materials"]["tiles"],
                               finishes, ca.ROOM_SETTING.get(label), log[stem].get("dna"))[:a.sides]
        entry = {"room": room, "style": style, "prompts": prompts, "views": {}}
        strip = Image.new("RGB", (render.width * 4 + 72, render.height), "white")
        strip.paste(render, (0, 0))
        for k, prompt in enumerate(prompts, 1):
            name = sides_for(label)[k - 1].split(":")[0].removeprefix("the ").replace(" ", "-")
            try:
                view = make_view(studio, render, prompt)
            except Exception as e:   # one failed call must not hide the others
                entry["views"][name] = {"error": f"{type(e).__name__}: {e}"[:300]}
                continue
            issues = check_view(render, view, outward(prompt))
            try:
                issues += vision_check(studio, render, view, room, ca.parse_json, ca.jpeg)
            except Exception as e:
                issues.append(f"VISION_ERROR:{e}"[:120])
            try:      # needs tesseract (OCR) like the content job
                qa = ca.qa_image(studio, view, room)
                if not qa["ok"]:
                    issues.append(f"QA:{qa['why']}:{json.dumps(qa.get('qa'))}"[:200])
            except FileNotFoundError:
                issues.append("QA_SKIPPED:no tesseract")
            except Exception as e:
                issues.append(f"QA_ERROR:{e}"[:120])
            view.save(out / f"{stem}-{name}.jpg", quality=92)
            strip.paste(view, (k * (render.width + 24), 0))
            entry["views"][name] = {"issues": issues, "metrics": view_metrics(render, view, outward(prompt))}
        strip.save(out / f"{stem}-strip.jpg", quality=86)
        report[p] = entry
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
