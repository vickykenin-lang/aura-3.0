#!/usr/bin/env python3
"""R11 content agent (A1 concept designer + A2 kit author), unattended.

Every run (hourly, inside the autopost workflow) it keeps the next 48 h of the schedule
filled: 07:00 IST = reel, 19:00 IST = carousel, one new concept per day.

For a missing day it:
  1. picks the day's design DNA: room from a fixed rotation (no repeats inside 14 days) and style,
     colour palette, signature feature, ceiling, lighting mood and camera, each kept away from the
     choices of the last days (dna_for),
  2. asks the text model for a short brief (title, problem, 3 fixes, caption body),
     validated by code: lengths, no prices/offers/links/phone numbers,
  3. generates the concept image (FLUX.2 klein 9B) and rejects it unless OCR finds no
     text and the vision model says: photorealistic, right room, no distortion, no people,
     no text/logos, premium designer look, quality >= 8, AND every item of that room's
     designer checklist (DESIGN_RULES: must-haves and must-nots) passes (max 3 attempts),
  4. picks 3 detail crops (edge density) and lets the vision model name each one,
  5. picks up to 6 material swatches and lets the vision model label them from a fixed
     vocabulary; the colour split is computed with k-means (no AI),
  6. writes the kit spec (template auto_v1), the image and the schedule items.

Captions, the WhatsApp number, CTA and disclosure are composed by code, never by a model.
AI runs on the designinfra-content-studio Worker; the GitHub OIDC token is the only credential.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice as vo   # noqa: E402
import formats as fm   # noqa: E402
import reel_formats as rf   # noqa: E402

HERE = Path(__file__).resolve().parent
STUDIO = "https://designinfra-content-studio.vickykenin.workers.dev"
AUDIENCE = "designinfra-content-studio"
IST = timezone(timedelta(hours=5, minutes=30))
SLOTS = {"am": (dtime(7, 0), "reel"), "pm": (dtime(19, 0), "carousel")}
HORIZON = timedelta(hours=48)
LEAD = timedelta(minutes=20)       # the agent starts ~4 min after :47; its kit is built in that run and posts at the next :47
MAX_IMAGE_ATTEMPTS = 3

SCHEDULE = "r11/design_kit/schedule.json"
SPECS = "r11/design_kit/kits"
CONCEPTS = "campaigns/r11/concepts"
LOG = "r11/design_kit/concepts.json"
DRAFTS = "r11/design_kit/drafts"   # brief + accepted image kept between runs, so a retry reuses them
MAX_DRAFT_FAILURES = 3

ROOMS = [
    ("living room", "Living room"), ("master bedroom", "Bedroom"), ("modular kitchen", "Kitchen"),
    ("dining area", "Dining"), ("kids bedroom", "Kids room"), ("bedroom wardrobe wall", "Wardrobe"),
    ("pooja unit corner in a living area", "Pooja unit"), ("home office nook", "Home office"),
    ("balcony sit-out", "Balcony"), ("entrance foyer", "Foyer"), ("TV unit wall in a living room", "TV wall"),
    ("guest bedroom", "Guest room"), ("powder room", "Powder room"), ("bar unit in a living area", "Bar unit"),
]
# What an interior designer insists on for each room: used in the brief, the image prompt and a
# checklist the vision model must pass item by item (a premium-looking image is not enough).
DESIGN_RULES = {   # only things a reviewer can SEE in one photo (no heights, ergonomics or wiring)
    "Living room": {"must": ["a sofa facing a TV wall or feature wall", "a centre table in front of the sofa",
                             "a ceiling light or cove light and at least one lamp"],
                    "avoid": ["a bed", "furniture blocking the middle of the room"]},
    "Bedroom": {"must": ["a double bed with a headboard", "a bedside table next to the bed",
                         "a wardrobe or cabinets", "a bedside lamp or wall light"],
                "avoid": ["a TV mounted above the headboard", "a study desk right beside the bed"]},
    "Kitchen": {"must": ["a cooktop with a chimney hood above it", "a sink", "base cabinets and wall cabinets",
                         "a countertop"],
                "avoid": ["a bed or sofa", "curtains next to the cooktop"]},
    "Dining": {"must": ["a dining table with chairs around it", "a pendant light above the dining table",
                        "a sideboard, crockery unit or cabinet"],
               "avoid": ["a bed", "a dining table pushed against a wall"]},
    "Kids room": {"must": ["a bed for the child (single, bunk or day bed)", "a small study desk with a chair",
                           "open shelves or bins at low height for toys and books"],
                  "avoid": ["a crystal or glass chandelier", "glass vases at low height",
                            "a black leather office chair", "a white high-pile shag rug"]},
    "Wardrobe": {"must": ["a floor-to-ceiling wardrobe with shutters as the main feature", "a bed in the room",
                          "lights on or inside the wardrobe"],
                 "avoid": ["a wardrobe covering a window"]},
    "Pooja unit": {"must": ["a dedicated pooja unit (mandir) with a back panel", "soft lighting on the mandir",
                            "a ledge or drawers for pooja items"],
                   "avoid": ["a pooja unit under a staircase", "clutter piled around the mandir"]},
    "Home office": {"must": ["a work desk with a chair at it", "a desk lamp or lighting over the desk",
                             "shelves or cabinets for storage"],
                    "avoid": ["a bed in the frame"]},
    "Balcony": {"must": ["outdoor seating", "plants in planters", "an outdoor floor such as deck tiles",
                         "a balcony railing"],
                "avoid": ["an indoor fabric sofa", "a chandelier", "a large rug"]},
    "Foyer": {"must": ["a shoe cabinet or console", "a mirror", "a bench or seat"],
              "avoid": ["a bed", "a dining table"]},
    "TV wall": {"must": ["a TV on a designed wall panel", "a TV unit with closed cabinets below the TV",
                         "accent lighting on the wall panel"],
                "avoid": ["visible hanging cables", "a TV mounted near the ceiling"]},
    "Guest room": {"must": ["a bed with a bedside table", "a wardrobe or cabinets", "a reading lamp or wall light"],
                   "avoid": ["an office desk dominating the room", "a crystal chandelier"]},
    "Powder room": {"must": ["a vanity counter with a wash basin", "a large statement mirror",
                             "wall lights or a backlit mirror"],
                    "avoid": ["a toilet in the foreground", "a bed"]},
    "Bar unit": {"must": ["a bar counter or bar cabinet", "lit display shelves with glassware and decanters",
                          "bar stools or lounge chairs"],
                 "avoid": ["bottles with readable labels", "a bed", "a kitchen cooktop"]},
}


def checklist(label: str, style: str | None = None) -> list[str]:
    r = DESIGN_RULES[label]
    items = [f"Shows {m}" for m in r["must"]] + [f"Does NOT show {a}" for a in r["avoid"]]
    if style:
        items.append(f"Clearly looks {style} in style ({STYLE_GUIDE[style].split(',')[0]})")
    return items


# Themes: the founder's seven (warm, vibrant, modern luxury, contemporary, minimalist, high-end, old style)
# and six more from 2026 Indian luxury trends (craft-led, quiet, biophilic). Each recipe names forms,
# materials and signature pieces; its first phrase is what the designer checklist asks the vision model to
# see. The colours come from PALETTES, so one theme no longer comes back in the same colours (v1 drew
# "Vibrant" as emerald walls with coral curtains on 1, 3 and 10 Dec 2026).
STYLE_GUIDE = {
    "Vibrant": "bold saturated colour-blocked walls, patterned upholstery and rugs, playful art, brass accents, "
               "bright cheerful daylight",
    "Modern luxury": "polished marble with brushed brass inlays, velvet and boucle upholstery, high-gloss lacquer, "
                     "fluted panels, sculptural statement lighting",
    "Contemporary": "clean straight lines with matte finishes, large-format tiles, linear profile lights, slim "
                    "black metal details, crisp daylight",
    "Minimalist": "very few carefully chosen objects with handle-less hidden storage, clean uncluttered surfaces, "
                  "soft diffused natural light, calm negative space",
    "High-end": "bespoke joinery with backlit onyx or book-matched stone, designer lighting, leather and wool "
                "textures, statement art, dramatic moody light",
    "Heritage classic": "old-world Indian heritage style with carved teak wood, jaali screens, arches, brass and "
                        "copper accents, ornate mouldings, antique-style furniture, traditional patterns, warm lamp light",
    "Warm modern": "soft warm modern look with natural stone, linen textures, rounded furniture, soft layered warm "
                   "lighting",
    "Japandi": "Japanese-Scandinavian calm with low wooden furniture, slatted wood, paper and linen lamps, handmade "
               "ceramics, natural fibres",
    "Indian contemporary": "modern Indian craft-led design with cane and rattan, jaali patterns, brass inlay, "
                           "handwoven dhurries, block-print textiles, clean modern lines",
    "Art Deco": "glamorous Art Deco revival with geometric patterns, curved and fluted furniture, lacquered "
                "surfaces, brass trims, globe lights, velvet",
    "Quiet luxury": "understated quiet luxury with limewash walls, travertine, boucle and wool textures, sculptural "
                    "minimal furniture, hidden lighting, gallery-like calm",
    "Biophilic": "biophilic design with lush indoor plants and a planted green wall, natural wood and stone, "
                 "organic curved shapes, rattan, generous daylight",
    "Mid-century modern": "mid-century modern with tapered wooden legs, walnut furniture, curved sofas, globe and "
                          "arc lamps, geometric rugs",
}
STYLES = list(STYLE_GUIDE)
PALETTES = {
    "Vibrant": ["emerald green, coral and mustard", "cobalt blue, tangerine and white", "fuchsia pink, teal and gold"],
    "Modern luxury": ["champagne and ivory with black accents", "taupe, cream and bronze", "dove grey, white and gold"],
    "Contemporary": ["greige and white with a terracotta accent", "warm grey and white with a teal accent",
                     "sand and white with a cobalt accent"],
    "Minimalist": ["off-white and light oak", "pale grey and ash wood", "warm white, travertine and natural linen"],
    "High-end": ["charcoal, deep green and smoked walnut", "midnight blue, cognac leather and brass",
                 "espresso, oxblood and bronze"],
    "Heritage classic": ["deep red, indigo and emerald jewel tones", "saffron, ivory and teak",
                         "peacock blue, maroon and antique gold"],
    "Warm modern": ["warm ivory, beige and walnut", "caramel, cream and oak", "mushroom, sand and smoked oak"],
    "Japandi": ["oat, light ash and charcoal", "sage green, cream and oak", "warm white, walnut and black"],
    "Indian contemporary": ["terracotta, indigo and ivory", "mustard, teak and off-white", "sage, rust and brass"],
    "Art Deco": ["emerald, black and gold", "navy, blush pink and brass", "teal, ivory and bronze"],
    "Quiet luxury": ["stone, taupe and ivory", "greige, chocolate and cream", "sand, olive and oatmeal"],
    "Biophilic": ["leaf green, warm wood and cream", "moss, clay and linen", "fern green, sand and teak"],
    "Mid-century modern": ["walnut, mustard and teal", "teak, burnt orange and olive", "walnut, navy and cream"],
}
# v1 drew every room the same way: eye-level from the middle, tray ceiling with cove light, a pendant in the
# centre, sheer curtains on the back wall, a rug in the middle (contact sheet of 26 Nov - 12 Dec 2026). The
# day's DNA varies the ceiling, the light, the camera and one signature feature as well.
CEILINGS = ["a tray false ceiling with a concealed cove light", "a flat plaster ceiling with slim magnetic track lights",
            "a wooden slat ceiling with hidden linear lights", "a coffered ceiling with recessed panels",
            "a plain ceiling with recessed spotlights and one sculptural pendant",
            "a soft curved-edge false ceiling with a glowing perimeter"]
LIGHTS = ["bright morning daylight", "warm golden-hour sunlight with long soft shadows",
          "blue-hour dusk outside with every designer light glowing warm inside", "soft overcast daylight",
          "evening ambience with warm lamps and accent lights on"]
CAMERAS = ["eye-level one-point perspective facing the feature wall",
           "two-point perspective from a corner showing two walls",
           "slightly low camera angle looking towards the feature wall",
           "view framed through an open doorway or arch", "three-quarter view from beside the main furniture"]
# signature features and the rooms they do not suit
HEROES = [("a curved fluted wall panel", ()), ("a book-matched marble feature wall", ()),
          ("an arched niche with backlit shelves", ("Balcony",)), ("a cane and teak jaali partition", ("Powder room",)),
          ("a textured limewash wall with sculptural wall sconces", ()), ("a ribbed glass partition", ("Balcony",)),
          ("a hand-painted botanical mural without any lettering", ()),
          ("a backlit onyx panel", ("Balcony", "Kids room")),
          ("a wall of floor-to-ceiling display shelves", ("Powder room", "Balcony", "Kitchen")),
          ("a terrazzo surface with brass inlay strips", ())]
# days an earlier choice stays out of the draw (the room has its own 14-day rotation)
DNA_WINDOW = {"style": 6, "palette": 30, "hero": 6, "ceiling": 3, "light": 2, "camera": 2}
MATERIALS = ["Walnut wood", "Oak wood", "Teak wood", "Ash wood", "Marble", "Travertine", "Granite",
             "Terrazzo", "Matte plaster", "Textured plaster", "Painted wall", "Wallpaper", "Linen fabric",
             "Boucle fabric", "Velvet", "Leather", "Cotton fabric", "Jute", "Wool rug", "Brass",
             "Black metal", "Chrome", "Glass", "Mirror", "Cane weave", "Rattan", "Concrete",
             "Ceramic tile", "Vitrified tile", "Laminate", "Lacquer finish", "Fluted panel",
             "Stone cladding", "Sheer curtain", "Wood flooring"]
USES = ["Wall", "Floor", "Ceiling", "Sofa", "Bed", "Cabinet", "Wardrobe", "Counter", "Table", "Chair",
        "Curtain", "Rug", "Lighting", "Decor", "Headboard", "Shelf", "Panel", "Door", "Backsplash"]
COLOURS = {"Ivory": (238, 230, 214), "Cream": (226, 212, 186), "Beige": (205, 184, 156), "Sand": (190, 165, 128),
           "Taupe": (140, 124, 110), "Walnut": (96, 62, 40), "Espresso": (58, 40, 30), "Charcoal": (55, 56, 60),
           "Grey": (150, 150, 150), "White": (246, 246, 244), "Black": (22, 22, 22), "Sage": (150, 165, 140),
           "Olive": (110, 110, 70), "Terracotta": (186, 104, 72), "Navy": (40, 50, 82), "Teal": (40, 108, 108),
           "Blush": (226, 190, 180), "Mustard": (200, 160, 60), "Brass": (176, 140, 72), "Caramel": (170, 112, 64)}
BANNED = re.compile(r"(₹|\brs\.?\s*\d|\blakh|\bcrore|guarantee|discount|\boffer\b|https?:|www\.|@|\d{6,}|%)", re.I)
BRAND = {"name": "DESIGN INFRA", "handle": "@designinfra.interiors",
         "whatsapp_display": "+91 82879 00789", "disclosure": "Design concept"}   # founder: no "AI-generated" tag


CTA_LINE = f"Apne ghar ke liye free consultation chahiye? Bio link par details share karein ya WhatsApp karein: {BRAND['whatsapp_display']}"


class AgentError(Exception):
    pass


def load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------- studio client ----------------
class Studio:
    """Calls the content-studio Worker with a fresh GitHub OIDC token per request."""

    def __init__(self, base=STUDIO):
        self.base = base

    def _token(self) -> str:
        url, req_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
        if not url or not req_token:
            raise AgentError("OIDC_UNAVAILABLE (needs GitHub Actions with id-token: write)")
        req = urllib.request.Request(f"{url}&audience={AUDIENCE}", headers={"Authorization": f"bearer {req_token}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())["value"]

    def _post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "designinfra-content-agent/1.0",
                                              "Authorization": f"Bearer {self._token()}"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            try:
                detail = json.loads(raw)
            except ValueError:
                detail = {}
            raise AgentError(f"STUDIO_{e.code}:{detail.get('error')}:{detail.get('why') or detail.get('detail', '')}"
                             f"{'' if detail else ':' + raw[:80]}") from None
        except urllib.error.URLError:
            raise AgentError("STUDIO_NETWORK") from None

    def text(self, messages, schema=None, max_tokens=900, temperature=0.8) -> str:
        body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        if schema:
            body["json_schema"] = schema
        return self._post("/text", body)["text"]

    def vision(self, prompt, images: list[bytes], schema=None, max_tokens=500) -> str:
        body = {"prompt": prompt, "images": [base64.b64encode(b).decode() for b in images], "max_tokens": max_tokens}
        if schema:
            body["json_schema"] = schema
        return self._post("/vision", body)["text"]

    def image(self, prompt, width=1024, height=1280, reference: bytes | None = None) -> bytes:
        body = {"prompt": prompt, "width": width, "height": height}
        if reference:   # FLUX.2 klein 9B with a reference image (input_image_0)
            body["image_b64"] = base64.b64encode(reference).decode()
        return base64.b64decode(self._post("/image", body)["image_b64"])

    def drawing(self, prompt, reference: bytes, width=1024, height=1280) -> bytes:
        body = {"prompt": prompt, "image_b64": base64.b64encode(reference).decode(), "width": width, "height": height}
        return base64.b64decode(self._post("/drawing", body)["image_b64"])

    def view(self, prompt, reference: bytes | None = None, width=1024, height=1280) -> bytes:
        """Another side of the room for the 360 reel (FLUX.2 klein 4B; text only unless a reference is given)."""
        body = {"prompt": prompt, "width": width, "height": height}
        if reference:
            body["image_b64"] = base64.b64encode(reference).decode()
        return base64.b64decode(self._post("/view", body)["image_b64"])

    def left(self, kind: str) -> int | None:
        """Calls of this kind still allowed today (the Worker's /health), or None when unknown."""
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + "/health", headers={
                    "User-Agent": "designinfra-content-agent/1.0"}), timeout=30) as r:
                used, cap = json.loads(r.read().decode())["used_today"][kind].split("/")
            return int(cap) - int(used)
        except Exception:
            return None


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", str(text), re.S)
    if not m:
        raise AgentError("MODEL_NO_JSON:" + repr(str(text)[:160]))
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        raise AgentError("MODEL_BAD_JSON") from None


def jpeg(img: Image.Image, quality=90, max_side=None) -> bytes:
    if max_side and max(img.size) > max_side:
        img = img.copy()
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


# ---------------- planning ----------------
def topic_for(day: date, shift: int = 0) -> tuple[str, str]:
    """Room of a day. shift > 0 moves to another room after the day's images were rejected
    (29 Nov 2026: the balcony failed again and again and the reels stopped)."""
    n = (day - date(2026, 1, 1)).days
    return ROOMS[(n + 5 * shift) % len(ROOMS)]


def dna_for(day: date, shift: int = 0, history: list[dict] | tuple = ()) -> dict:
    """The day's design DNA: its room (topic_for) and a style, colour palette, signature feature,
    ceiling, lighting mood and camera, each drawn from the options the last days did not use
    (DNA_WINDOW; history: earlier days' DNA, oldest first). The same day, shift and history always give
    the same DNA, so a retry redraws nothing."""
    room, label = topic_for(day, shift)
    rng = random.Random(f"{day.isoformat()}:{shift}")

    def pick(key, options):
        used = [h.get(key) for h in history[-DNA_WINDOW[key]:]]
        fresh = [o for o in options if o not in used]
        return rng.choice(fresh or list(options))

    style = pick("style", STYLES)
    return {"room": room, "label": label, "style": style, "palette": pick("palette", PALETTES[style]),
            "hero": pick("hero", [h for h, unsuited in HEROES if label not in unsuited]),
            "ceiling": None if label in ROOM_SETTING else pick("ceiling", CEILINGS),
            "light": pick("light", LIGHTS), "camera": pick("camera", CAMERAS)}


def dna_history(root: Path, before: str) -> list[dict]:
    """DNA of the concepts made before kit `before`, oldest first (v1 concepts: their style only)."""
    concepts = load(root / LOG, {"concepts": {}})["concepts"]
    return [c.get("dna") or {"style": c.get("style")} for k, c in sorted(concepts.items()) if k < before]


def missing_days(sched: dict, now: datetime) -> list[tuple[date, list[str]]]:
    """Days (IST) inside the horizon with at least one free slot, with the slots to fill."""
    taken = {datetime.fromisoformat(i["at"]).astimezone(IST).replace(second=0, microsecond=0) for i in sched["items"]}
    kits = {i["kit"] for i in sched["items"]}
    out = []
    today = now.astimezone(IST).date()
    for k in range(0, 4):
        day = today + timedelta(days=k)
        if f"auto-{day:%Y%m%d}" in kits:
            continue
        free = [slot for slot, (t, _) in SLOTS.items()
                if datetime.combine(day, t, IST) >= now + LEAD and datetime.combine(day, t, IST) not in taken]
        # a day is planned once its first free slot is inside the horizon; all its free slots are filled together
        if free and datetime.combine(day, SLOTS[free[0]][0], IST) <= now + HORIZON:
            out.append((day, free))
    return out


BRIEF_SCHEMA = {"type": "object", "properties": {
    "title": {"type": "string"}, "subtitle": {"type": "string"}, "scene": {"type": "string"},
    "fix_title": {"type": "string"}, "problem": {"type": "string"},
    "solutions": {"type": "array", "items": {"type": "string"}}, "reel_line": {"type": "string"},
    "caption_body": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}}},
    "required": ["title", "subtitle", "scene", "fix_title", "problem", "solutions", "reel_line", "caption_body", "hashtags"]}
LIMITS = {"title": 26, "subtitle": 66, "scene": 700, "fix_title": 30, "problem": 115, "reel_line": 36, "caption_body": 280}


def check_brief(b: dict) -> list[str]:
    issues = []
    for k, n in LIMITS.items():
        v = str(b.get(k, "")).strip()
        if not v:
            issues.append(f"{k} is empty")
        elif len(v) > n:
            issues.append(f"{k} is {len(v)} chars, max {n}")
    sols = b.get("solutions")
    if not isinstance(sols, list) or len(sols) != 3:
        issues.append("solutions must have exactly 3 items")
    else:
        for s in sols:
            if not str(s).strip() or len(str(s)) > 64:
                issues.append(f"solution too long or empty (max 64): {str(s)[:40]}")
    for k in ("title", "subtitle", "fix_title", "problem", "reel_line"):   # 29 Dec 2026: ":rust and brass accents"
        v = str(b.get(k, "")).strip()
        if v and not v[0].isalnum():
            issues.append(f"{k} must start with a letter or digit: {v[:30]}")
    for k in ("title", "subtitle", "fix_title", "problem", "reel_line", "caption_body"):
        if BANNED.search(str(b.get(k, ""))):
            issues.append(f"{k} mentions a price, offer, link, phone number or percentage")
    for s in b.get("solutions") or []:
        if BANNED.search(str(s)):
            issues.append("a solution mentions a price, offer, link or number")
    return issues


def dna_lines(dna: dict | None) -> str:
    """The parts of the day's DNA that the brief and the image prompt must both follow."""
    if not dna:
        return ""
    lines = [f"Colour palette: {dna['palette']}", f"Signature feature: {dna['hero']}"]
    if dna.get("ceiling"):
        lines.append(f"Ceiling: {dna['ceiling']}")
    return ". ".join(lines) + "."


def write_brief(studio, room, label, style, dna=None) -> dict:
    system = ("You are the content designer for Design Infra, a residential interior design studio in Delhi NCR. "
              "Audience: Indian homeowners of 2BHK/3BHK apartments. Never mention prices, budgets, discounts, offers, "
              "guarantees, timelines, phone numbers, links, brands or competitors. Return JSON only.")
    must = (f"The day's design DNA, follow it exactly: {dna_lines(dna)} Lighting mood: {dna['light']}.\n"
            if dna else "")
    ceiling = ("the ceiling given in the DNA" if dna and dna.get("ceiling")
               else "the ceiling design (false ceiling, cove or profile lighting)")
    user = (f"Create one Instagram design concept: a {style} {room} for a Delhi NCR apartment.\n"
            f"Style recipe ({style}): {STYLE_GUIDE[style]}. The scene must clearly follow this recipe.\n{must}"
            "Fields (character limits are hard limits):\n"
            "- title: max 26 chars, English, catchy, fitting the style (e.g. 'Emerald family lounge')\n"
            "- subtitle: max 66 chars, English, what makes the space special\n"
            "- scene: max 700 chars, a precise visual description for an image generator of a premium, "
            "professionally designed and fully styled room (never a plain or rental-looking room). It must name: "
            f"{ceiling}, a statement light, the signature feature or one feature wall "
            "treatment (panelling, fluting, stone, wallpaper or texture), flooring, the main furniture, soft "
            "furnishings (rug, curtains, cushions) and decor (art, plants, vases), all in the palette. It must also "
            "show the 3 solutions. Realistic for an Indian apartment. No people, no text.\n"
            f"- fix_title: max 30 chars, English headline for a problem-solution slide about this {label.lower()}\n"
            "- problem: max 115 chars, Hinglish, a specific everyday problem homeowners face in this room "
            "(e.g. 'Dining chhota hai, kitchen se aate-jaate chairs se takkar hoti hai')\n"
            f"- the room MUST have: {'; '.join(DESIGN_RULES[label]['must'])}. It must NOT have: "
            f"{'; '.join(DESIGN_RULES[label]['avoid'])}. The scene must describe every must-have item.\n"
            "- solutions: exactly 3 items, max 64 chars each, English, concrete design moves visible in the scene "
            "(e.g. 'Round 4-seater frees the walkway', 'Wall bench saves floor space', 'Pendant marks the "
            "dining zone'); never vague phrases like 'optimized size' or 'calming palette'\n"
            "- reel_line: max 36 chars, three key materials joined by ' · ', e.g. 'Oak · linen · brass'\n"
            "- caption_body: max 280 chars, Hinglish, describe the look and give one practical tip\n"
            "- hashtags: 3 to 5 words without '#', CamelCase, about the room and style")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(3):
        brief = parse_json(studio.text(messages, BRIEF_SCHEMA))
        issues = check_brief(brief)
        if not issues:
            return {k: (v.strip() if isinstance(v, str) else v) for k, v in brief.items()}
        messages = messages[:2] + [{"role": "assistant", "content": json.dumps(brief, ensure_ascii=False)},
                                   {"role": "user", "content": "Fix these problems and return the full JSON again: "
                                    + "; ".join(issues)}]
    raise AgentError("BRIEF_INVALID:" + "; ".join(issues)[:200])


# ---------------- hook + tips (hook_tips reel, founder 26 Dec 2026) ----------------
HOOK_SCHEMA = {"type": "object", "properties": {
    "hook": {"type": "string"},
    "tips": {"type": "array", "items": {"type": "object", "properties": {
        "text": {"type": "string"}, "say": {"type": "string"}}, "required": ["text", "say"]}}},
    "required": ["hook", "tips"]}
HOOK_LIMITS = {"hook": (12, 40), "text": (10, 34), "say": (15, 100)}   # a 40-char hook is 2 lines at 72 px
# no promises the studio cannot stand behind: luck, health, money and Vastu wait for the founder-approved
# content bank (Phase 2)
CLAIMS = re.compile(r"\b(guarantee\w*|pakka|sure.?shot|100|sasta|sasti|cheap\w*|budget|kharcha|paisa|paise|"
                    r"lucky|luck|vastu|health\w*|bimari|cure|best in|number one|no\.? ?1)\b", re.I)
PLAIN = re.compile(r"^[A-Za-z0-9 ,.'?!-]+$")   # drawn in Inter on the reel: Latin letters, no emoji
# brochure words instead of a reason a homeowner can use; and misspellings the model made (26 Dec 2026)
GENERIC = re.compile(r"(visual interest|sophisticat|ambian|elegan|aesthetic|\betna\b|\bjada\b)", re.I)
DO_IT = re.compile(r"(o|iye|ein|en)$", re.I)   # an on-screen tip ends in an instruction: lagao, rakho, chuno, lo


# words a hook may use for each room; a hook must name its own room and no other (28 Dec 2026: "Drawing room"
# for a guest room)
ROOM_NAMES = {"Living room": ("living room", "living", "hall", "drawing room"), "Bedroom": ("master bedroom", "bedroom"),
              "Kitchen": ("modular kitchen", "kitchen"), "Dining": ("dining area", "dining"),
              "Kids room": ("kids room", "kids bedroom", "bachchon ka room"), "Wardrobe": ("wardrobe", "almirah"),
              "Pooja unit": ("pooja unit", "pooja", "mandir"), "Home office": ("home office", "office", "study"),
              "Balcony": ("balcony",), "Foyer": ("foyer", "entrance", "entry"), "TV wall": ("tv wall", "tv unit", "tv"),
              "Guest room": ("guest room", "guest bedroom"), "Powder room": ("powder room", "washroom", "toilet"),
              "Bar unit": ("bar unit", "bar")}


def hook_room_issues(hook: str, label: str) -> list[str]:
    own = ROOM_NAMES.get(label, (label.lower(),))
    text = f" {hook.lower()} "
    found_own = [n for n in own if re.search(rf"\b{re.escape(n)}\b", text)]
    if not found_own:
        return [f"hook must name the room: one of {', '.join(repr(n) for n in own)}"]
    for n in found_own:
        text = re.sub(rf"\b{re.escape(n)}\b", " ", text)
    other = [n for lb, names in ROOM_NAMES.items() if lb != label for n in names
             if n not in own and re.search(rf"\b{re.escape(n)}\b", text)]
    return [f"hook names another room ({other[0]}); this reel is about the {label.lower()}"] if other else []


def tidy_hook_tips(ht) -> dict:
    """Accept the shapes the text model returns besides the asked one: tips as {"1": {...}, ...}, a tip as
    {"tip": ..., "reason": ...} or the whole answer wrapped in another object."""
    if not isinstance(ht, dict):
        return {}
    if "tips" not in ht and len(ht) == 1 and isinstance(next(iter(ht.values())), dict):
        ht = next(iter(ht.values()))
    tips = ht.get("tips")
    if isinstance(tips, dict):
        tips = list(tips.values())
    if isinstance(tips, list):
        tips = [{"text": t.get("text") or t.get("tip") or t.get("screen") or "",
                 "say": t.get("say") or t.get("spoken") or t.get("voice") or ""} if isinstance(t, dict) else t
                for t in tips]
    return {**ht, "tips": tips}


def check_hook_tips(ht: dict, label: str | None = None) -> list[str]:
    issues = []
    fields = [("hook", ht.get("hook"))]
    tips = ht.get("tips")
    if not isinstance(tips, list) or len(tips) != 3:
        return issues + ["tips must have exactly 3 items"]
    for i, t in enumerate(tips, 1):
        if not isinstance(t, dict):
            return issues + [f"tip {i} must be an object with text and say"]
        fields += [("text", t.get("text")), ("say", t.get("say"))]
    for key, v in fields:
        v = str(v or "").strip()
        lo, hi = HOOK_LIMITS[key]
        if not lo <= len(v) <= hi:
            issues.append(f"{key} '{v[:40]}' is {len(v)} chars, must be {lo}-{hi}")
        if not PLAIN.match(v or "x"):
            issues.append(f"{key} '{v[:40]}' may use only Latin letters, digits and , . ' ? ! -")
        if BANNED.search(v) or CLAIMS.search(v):
            issues.append(f"{key} '{v[:40]}' mentions a price, budget, offer, number, promise, luck, health or Vastu")
    hook = str(ht.get("hook") or "").strip()
    if not hook.endswith("?") or len(hook.split()) < 3:
        issues.append("hook must be a question of at least 3 words ending with '?'")
    if label:
        issues += hook_room_issues(hook, label)
    for key, v in fields:
        v = str(v or "").strip().rstrip(".!")
        if GENERIC.search(v):
            issues.append(f"{key} '{v[:40]}' uses a vague or misspelt word; give a concrete, practical reason")
        if key == "text" and (len(v.split()) < 3 or not DO_IT.search(v.split()[-1] if v else "")):
            issues.append(f"text '{v[:40]}' must be an instruction of 3+ words ending in a verb like lagao, rakho, chuno")
    texts = [str(t.get("text", "")).strip().lower() for t in tips]
    if len(set(texts)) != 3:
        issues.append("the 3 tips must be different")
    return issues


HOOK_EXAMPLE = {"hook": "Guest room plain lagta hai?", "tips": [
    {"text": "Bed ke peeche fluted panel lagao", "say": "Bed ke peeche fluted panel lagao, plain wall mein depth aa jaati hai."},
    {"text": "Side table par warm lamp rakho", "say": "Side table par warm white lamp rakho, raat ko room cozy lagta hai."},
    {"text": "Bed frame mein metal trim chuno", "say": "Bed frame mein patla gold trim chuno, simple bed bhi premium dikhta hai."}]}


def write_hook_tips(studio, label: str, style: str, problem: str, details: list[dict]) -> dict:
    """Hook + three practical tips for the reel, tip i about detail i (the crop shown under it): a draft,
    then a second pass by a senior-designer editor; code checks both and keeps the edit if it passes."""
    system = ("You are a senior interior designer in Delhi NCR who writes short Instagram reel text for Design Infra, a "
              "residential interior design studio. Audience: Indian homeowners of 2BHK/3BHK apartments. Write Hinglish "
              "in Roman script, spelt the way people in Delhi text (itna, zyada, chhota, lagao, rakho). Practical and "
              "specific, never brochure words like 'visual interest', 'sophistication' or 'ambiance'. Never mention "
              "prices, budgets, discounts, offers, guarantees, timelines, phone numbers, links, brands, competitors, "
              "luck, health or Vastu. No emoji, no hashtags. Return JSON only.")
    shown = "\n".join(f"  {i}. {d['title']}: {d['text']}" for i, d in enumerate(details[:3], 1))
    rules = ("Rules (character limits are hard limits):\n"
             "- tips: exactly 3, in the order of the details, tip i about detail i, each a concrete design move a "
             "homeowner can copy: what, where, and which material, colour or size.\n"
             "  text: 3 to 6 words (at most 34 characters), shown on screen, an instruction ending in a verb "
             "(lagao, rakho, chuno, lo, banao).\n"
             "  say: 8 to 14 words (at most 100 characters), the same tip as one short spoken sentence plus the "
             "practical reason it helps.\n"
             f"- hook: 4 to 7 words (at most 40 characters), a question that names the room as '{ROOM_NAMES.get(label, (label.lower(),))[0]}' "
             "(no other room) and asks about the problem these three tips together solve, so a homeowner stops "
             "scrolling. It must fit the tips (not a problem they do not solve).\n"
             f"Example for a guest room with a fluted panel, a table lamp and a bed frame: "
             f"{json.dumps(HOOK_EXAMPLE, ensure_ascii=False)}")
    user = (f"The reel shows a {style} {label.lower()} design concept. A common problem in this room: {problem}\n"
            f"Shot by shot it then shows these three details of the design:\n{shown}\n{rules}")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    best = None
    for attempt in range(3):
        raw = studio.text(messages, HOOK_SCHEMA, max_tokens=600, temperature=0.4)
        ht = tidy_hook_tips(parse_json(raw))
        issues = check_hook_tips(ht, label)
        if not issues:
            best = ht
            break
        messages = messages[:2] + [{"role": "assistant", "content": json.dumps(ht, ensure_ascii=False)},
                                   {"role": "user", "content": "Fix these problems and return the full JSON again: "
                                    + "; ".join(issues)}]
    if best is None:   # the model's last answer goes into the log, to see what it did
        raise AgentError("HOOK_TIPS_INVALID:" + "; ".join(issues)[:120] + " | " + re.sub(r"\s+", " ", str(raw))[:150])

    def rewrite(task: str, draft: dict):
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": (
            f"{task}\nDraft for a reel about a {style} {label.lower()}: {json.dumps(draft, ensure_ascii=False)}\n"
            f"The three details shown are:\n{shown}\nKeep the same JSON shape and each tip about the same detail.\n"
            f"{rules}")}]
        try:
            out = tidy_hook_tips(parse_json(studio.text(msgs, HOOK_SCHEMA, max_tokens=600, temperature=0.4)))
        except AgentError:
            return None
        return None if check_hook_tips(out, label) else out

    best = rewrite("Edit this draft as the senior designer: make every tip more specific and useful (placement, "
                   "material, colour or size, and the real benefit), make the hook a sharper question that the tips "
                   "answer, and fix any spelling to natural Delhi Hinglish.", best) or best
    problems = judge_hook_tips(studio, label, style, shown, best)
    if problems:
        fixed = rewrite("A senior designer reviewed this draft and found these problems; rewrite it so none is left: "
                        + "; ".join(problems), best)
        if fixed is None or judge_hook_tips(studio, label, style, shown, fixed):
            raise AgentError("HOOK_TIPS_REJECTED_BY_REVIEW:" + "; ".join(problems)[:200])
        best = fixed
    return {"hook": best["hook"].strip(),
            "tips": [{"text": t["text"].strip(), "say": t["say"].strip()} for t in best["tips"]]}


JUDGE_SCHEMA = {"type": "object", "properties": {
    "ok": {"type": "boolean"}, "problems": {"type": "array", "items": {"type": "string"}}}, "required": ["ok", "problems"]}


def judge_hook_tips(studio, label: str, style: str, shown: str, ht: dict) -> list[str]:
    """A strict review of the reel text before it can be posted unattended; returns the problems found."""
    v = parse_json(studio.text([
        {"role": "system", "content": "You are a strict senior interior designer and Hinglish editor in Delhi NCR. You "
                                      "approve Instagram reel text before it is posted with no human check. Return JSON only."},
        {"role": "user", "content": (
            f"Reel about a {style} {label.lower()} design. Shot by shot it shows these details:\n{shown}\n"
            f"Text: {json.dumps(ht, ensure_ascii=False)}\n"
            "Check every point. List only problems that would make the post wrong, misleading or embarrassing; "
            "do not list style preferences or wording that is already fine:\n"
            "1. each tip's reason (say) is correct, practical design advice and a real benefit, never a drawback "
            "(e.g. that the room looks smaller, darker or more cluttered) and nothing exaggerated or untrue;\n"
            "2. each tip is about its detail, in order;\n"
            f"3. the hook is about the {label.lower()} (no other room) and the three tips answer it;\n"
            "4. natural, correctly spelt Delhi Hinglish with correct grammar (e.g. gender: 'panel lagta hai', "
            "'lamp deta hai').\n"
            'Reply {"ok": true, "problems": []} if there is no such problem; otherwise '
            '{"ok": false, "problems": ["..."]}.')}], JUDGE_SCHEMA, max_tokens=400, temperature=0.1))
    problems = [str(p) for p in v.get("problems") or [] if str(p).strip()]
    return [] if v.get("ok") is True and not problems else (problems or ["not approved"])


def tags_line(caption: str) -> str:
    return next((ln for ln in reversed(caption.splitlines()) if ln.startswith("#")), "#DesignInfra #DelhiNCRInteriors")


def hook_caption(ht: dict, tags: str) -> str:
    """Reel caption of a hook_tips reel: the hook and the three tips (so it differs every day), a save/share
    nudge and a question for the comments, then the code-written CTA, disclosure and hashtags."""
    tips = "\n".join(f"{i}. {t['say']}" for i, t in enumerate(ht["tips"], 1))
    return (f"{ht['hook']} 👇\n\n{tips}\n\nSave karo, kaam aayega. Ghar banane wale dost ko bhejo.\n"
            f"Aapke ghar mein sabse badi problem kya hai? Comment mein likho 👇\n\n{CTA_LINE}\n\n"
            f"{BRAND['disclosure']} for inspiration.\n\n{tags}")


def apply_hook_tips(spec: dict, ht: dict, voice: dict | None = None) -> dict:
    spec = {**spec, "reel_style": "hook_tips", "hook_tips": ht,
            "reel_caption": hook_caption(ht, tags_line(spec["reel_caption"]))}
    spec.pop("voice", None)
    if voice:
        spec["voice"] = voice
    return spec


# ---------------- image QA ----------------
def ocr_words(img: Image.Image) -> list[str]:
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        img.convert("L").save(f.name)
        r = subprocess.run(["tesseract", f.name, "stdout", "--psm", "11", "tsv"], capture_output=True, text=True)
    if r.returncode != 0:
        raise AgentError("OCR_UNAVAILABLE")
    words = []
    for line in r.stdout.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) == 12 and cols[11].strip():
            try:
                conf = float(cols[10])
            except ValueError:
                continue
            w = cols[11].strip()
            if conf >= 80 and re.fullmatch(r"[A-Za-z]{3,}", w) and re.search(r"[aeiouAEIOU]", w):
                words.append(w)
    return words


QA_SCHEMA = {"type": "object", "properties": {
    "photorealistic": {"type": "boolean"}, "matches_room": {"type": "boolean"},
    "distorted_or_broken_objects": {"type": "boolean"}, "people_present": {"type": "boolean"},
    "text_or_logos": {"type": "boolean"}, "quality": {"type": "integer"}},
    "required": ["photorealistic", "matches_room", "distorted_or_broken_objects", "people_present", "text_or_logos", "quality"]}


def design_check(studio, img: Image.Image, room: str, label: str, style: str | None = None) -> list[str]:
    """Item-by-item designer checklist; returns the items the image fails."""
    items = checklist(label, style)
    numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))
    out = parse_json(studio.vision(
        f"You are a senior interior designer checking a design concept of a {room} before it is published. "
        f"Look carefully at the image and answer each designer checklist item with true or false:\n{numbered}\n"
        f'Reply with one JSON object only: {{"checks": [true or false for each item, in order, exactly {len(items)} values]}}.',
        [jpeg(img, 88, 1024)]))
    checks = out.get("checks")
    if not isinstance(checks, list) or len(checks) != len(items):
        return ["CHECKLIST_UNREADABLE"]
    return [t for t, ok in zip(items, checks) if ok is not True]


def qa_image(studio, img: Image.Image, room: str, label: str | None = None, style: str | None = None) -> dict:
    words = ocr_words(img)
    if len(words) >= 2:
        return {"ok": False, "why": "TEXT_IN_IMAGE:" + " ".join(words[:5])}
    qa = parse_json(studio.vision(
        f"You are a strict quality checker for an interior design studio's Instagram. The image should show a {room}. "
        "Judge it and return JSON: photorealistic (looks like a real photo), matches_room, distorted_or_broken_objects "
        "(melted, warped or impossible furniture, broken geometry), people_present, text_or_logos (any letters, "
        "signage, watermark), premium_designer_look (true only if it looks professionally designed and styled: "
        "designed ceiling and lighting, a feature wall or rich materials, curated decor; false for a plain, bare or "
        "rental-looking room), quality (0-10 for a premium interior design studio's post; be strict). Reply with one "
        'JSON object only, like {"photorealistic": true, "matches_room": true, "distorted_or_broken_objects": false, '
        '"people_present": false, "text_or_logos": false, "premium_designer_look": true, "quality": 8}.',
        [jpeg(img, 88, 1024)]))
    ok = (qa.get("photorealistic") is True and qa.get("matches_room") is True
          and qa.get("distorted_or_broken_objects") is False and qa.get("people_present") is False
          and qa.get("text_or_logos") is False and qa.get("premium_designer_look") is True
          and isinstance(qa.get("quality"), int) and qa["quality"] >= 8)
    if not ok:
        return {"ok": False, "why": "VISION_REJECTED", "qa": qa}
    if label:
        failed = design_check(studio, img, room, label, style)
        if failed:
            return {"ok": False, "why": "DESIGN_RULES_FAILED:" + " | ".join(failed)[:200], "qa": qa, "failed": failed}
    return {"ok": True, "why": "", "qa": qa}


# Rooms that are not an indoor room. The style recipes are written for indoor rooms (velvet, boucle,
# chandeliers); left alone they turned the balcony into an indoor lounge and every image failed the
# balcony checklist (28 Nov 2026). Here the setting is spelled out and the style is translated into
# outdoor-grade pieces, and the indoor false-ceiling line is left out.
ROOM_SETTING = {
    "Balcony": ("an open-air balcony of a high-rise Delhi NCR apartment, open to the sky behind a glass and metal "
                "railing with a city view. The style is interpreted only with weatherproof outdoor pieces: teak, "
                "rattan or powder-coated aluminium outdoor chairs with outdoor cushions, outdoor deck tiles or "
                "textured stone floor, planters with lush plants, warm outdoor wall lights"),
}


PROMPT_MAX = 2000   # the content-studio Worker keeps only the first 2000 characters of an image prompt


def make_image(studio, room, style, scene, label=None, dna=None) -> tuple[Image.Image, list]:
    lead, avoid = "", ""
    if label:   # the image model weighs early words most: the must-haves go first, the must-nots last
        r = DESIGN_RULES[label]
        lead = " featuring " + ", ".join(r["must"])
        avoid = " No " + ", no ".join(a.removeprefix("a ").removeprefix("an ") for a in r["avoid"]) + "."
    setting = ROOM_SETTING.get(label or "")
    place = setting or "in a modern Delhi NCR apartment"
    if dna:   # v2: the day's palette, signature feature, ceiling, light and camera
        look = f"{dna_lines(dna)} "
        ceiling = ""
        camera = (f"Camera: {dna['camera']}, wide-angle architectural photography, vertical composition. "
                  f"Lighting: {dna['light']}, realistic light")
    else:
        look = ""
        ceiling = "" if setting else "Designer false ceiling with cove lighting, "
        camera = "Eye-level wide-angle architectural photography, vertical composition, realistic natural light"
    head = (f"Award-winning interior design magazine photograph of a premium {style} {room}{lead}, {place}, "
            f"designed and styled by a luxury interior design studio. Style: {STYLE_GUIDE[style]}. {look}")
    tail = (f"{avoid} {ceiling}layered textures, curated decor, editorial styling. {camera}, realistic "
            "proportions and materials, high detail, sharp focus. No people, no CCTV cameras. Absolutely no text, letters, logos or "
            "watermarks.")
    room_for_scene = PROMPT_MAX - len(head) - len(tail)
    if len(scene) > room_for_scene:   # the Worker cuts prompts at PROMPT_MAX: shorten the scene, never the rules
        scene = scene[:room_for_scene].rsplit(" ", 1)[0].rstrip(",;") + "."
    prompt = head + scene + tail
    attempts, near = [], None
    for _ in range(MAX_IMAGE_ATTEMPTS):
        img = Image.open(io.BytesIO(studio.image(prompt))).convert("RGB")
        res = qa_image(studio, img, room, label, style)
        attempts.append({"ok": res["ok"], "why": res["why"], "qa": res.get("qa")})
        if res["ok"]:
            return img, attempts
        if near is None and res.get("failed") and all(f.startswith("Clearly looks ") for f in res["failed"]):
            near = img
    if near is not None:
        # every other check passed and only "clearly looks <style>" did not: better than no post that day. 31 Dec
        # 2026 - 1 Jan 2027: three images a day failed only that line and the 2 Jan concept was never made.
        attempts.append({"ok": True, "why": "STYLE_NOT_CLEAR_ACCEPTED", "qa": None})
        return near, attempts
    raise AgentError("IMAGE_REJECTED:" + ",".join(a["why"] for a in attempts))


# ---------------- automatic slide content ----------------
def _integral(a: np.ndarray) -> np.ndarray:
    return np.pad(a.cumsum(0).cumsum(1), ((1, 0), (1, 0)))


def _box_sum(ii, x0, y0, x1, y1):
    return ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def edge_map(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L").filter(ImageFilter.FIND_EDGES), dtype=np.float64) / 255.0


def detail_candidates(img: Image.Image, n=6) -> list[list[int]]:
    w, h = img.size
    bw = int(w * 0.46)
    bh = int(bw / 1.507)
    ii = _integral(edge_map(img))
    cands = []
    for y in range(int(h * 0.08), h - bh, 32):
        for x in range(0, w - bw + 1, 32):
            cands.append((_box_sum(ii, x, y, x + bw, y + bh) / (bw * bh), [x, y, x + bw, y + bh]))
    cands.sort(key=lambda c: -c[0])
    chosen = []
    for _, box in cands:
        if all(_iou(box, c) < 0.05 for c in chosen):
            chosen.append(box)
        if len(chosen) == n:
            break
    return chosen


DETAIL_SCHEMA = {"type": "object", "properties": {
    "clear_design_detail": {"type": "boolean"}, "title": {"type": "string"}, "why": {"type": "string"}},
    "required": ["clear_design_detail", "title", "why"]}


def write_details(studio, img, label) -> list[dict]:
    items = []
    for box in detail_candidates(img):
        crop = img.crop(tuple(box))
        try:
            d = _detail_reply(studio, crop, label)
        except AgentError:
            continue
        title, why = str(d.get("title", "")).strip(), str(d.get("why", "")).strip()
        if d.get("clear_design_detail") is True and 3 <= len(title) <= 34 and 10 <= len(why) <= 100 \
                and not BANNED.search(title + why) and not any(_same_detail(title, i["title"]) for i in items):
            items.append({"box": box, "title": title, "text": why})
        if len(items) == 3:
            return items
    raise AgentError(f"DETAILS_NOT_ENOUGH:{len(items)}")


STOP = {"a", "an", "the", "and", "with", "of", "for", "in", "on", "to"}


def _words(title: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", title.lower()) if w not in STOP}


def _same_detail(a: str, b: str) -> bool:
    """'Fluted panel wardrobe' vs 'Fluted wardrobe panels' -> same detail, keep only one."""
    wa, wb = _words(a), _words(b)
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.6


def _detail_reply(studio, crop, label) -> dict:
    return parse_json(studio.vision(
            f"This is a close crop from an interior design concept of a {label.lower()}. If it clearly shows one "
            "copyable design detail (lighting, joinery, material, storage, furniture, styling), name it. Return JSON: "
            "clear_design_detail, title (max 34 chars, English, e.g. 'Fluted oak wardrobe shutters'), why (max 100 "
            "chars, English, why it works for an Indian home). Describe only what is visible. Reply with one JSON "
            'object only, like {"clear_design_detail": true, "title": "...", "why": "..."}.',
            [jpeg(crop, 88, 800)]))


def swatch_candidates(img: Image.Image, n=6) -> list[list[int]]:
    """Textured, evenly lit squares with colours as different from each other as possible."""
    w, h = img.size
    s = 128
    arr = np.asarray(img, dtype=np.float64)
    ii = _integral(edge_map(img))
    cands = []
    for y in range(int(h * 0.12), h - s + 1, 48):
        for x in range(0, w - s + 1, 48):
            e = _box_sum(ii, x, y, x + s, y + s) / (s * s)
            patch = arr[y:y + s, x:x + s].reshape(-1, 3)
            mean, spread = patch.mean(0), patch.std(0).mean()
            if 0.015 < e < 0.14 and 40 < mean.mean() < 232 and spread < 38:
                cands.append((e, mean, [x, y, x + s, y + s]))
    if len(cands) < n:
        raise AgentError("SWATCHES_NOT_ENOUGH")
    cands.sort(key=lambda c: c[0])
    picks = [cands[len(cands) // 2]]
    while len(picks) < n:
        best, best_d = None, 0.0
        for c in cands:
            if any(_iou(c[2], p[2]) > 0 for p in picks):
                continue
            d = min(float(((c[1] - p[1]) ** 2).sum()) for p in picks)
            if d > best_d:
                best, best_d = c, d
        if best is None or best_d < 150:
            break
        picks.append(best)
    return [p[2] for p in picks]


def _kmeans(x: np.ndarray, k: int, iters=12) -> np.ndarray:
    order = np.argsort(x.mean(1))
    centers = x[order[np.linspace(0, len(x) - 1, k).astype(int)]].copy()
    for _ in range(iters):
        lab = np.argmin(((x[:, None] - centers[None]) ** 2).sum(2), 1)
        for j in range(k):
            if (lab == j).any():
                centers[j] = x[lab == j].mean(0)
    return centers


SWATCH_SCHEMA = {"type": "object", "properties": {"swatches": {"type": "array", "items": {"type": "object", "properties": {
    "letter": {"type": "string"}, "material": {"type": "string", "enum": MATERIALS}, "use": {"type": "string", "enum": USES},
    "confident": {"type": "boolean"}}, "required": ["letter", "material", "use", "confident"]}}}, "required": ["swatches"]}


def write_materials(studio, img) -> list[dict]:
    boxes = swatch_candidates(img)
    sheet = Image.new("RGB", (3 * 260, 2 * 290), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    try:
        lf = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Bold.otf", 26)
    except OSError:
        lf = ImageFont.load_default()
    letters = "ABCDEF"
    for i, b in enumerate(boxes):
        x, y = (i % 3) * 260, (i // 3) * 290
        sheet.paste(img.crop(tuple(b)).resize((250, 250)), (x + 5, y + 35))
        dr.text((x + 10, y + 2), letters[i], fill=(0, 0, 0), font=lf)
    out = parse_json(studio.vision(
        "The first image is a contact sheet of square swatches cut from the second image, an interior design "
        "concept. For each lettered swatch choose the closest material and where it is used in the room, only from "
        "the allowed lists. Set confident=false if the swatch is unclear. Return JSON {swatches:[{letter, material, "
        "use, confident}]}. Allowed materials: " + ", ".join(MATERIALS) + ". Allowed uses: " + ", ".join(USES)
        + ". Reply with the JSON object only.", [jpeg(sheet, 90), jpeg(img, 85, 1024)], None, 700))
    tiles, seen = [], set()
    for s in out.get("swatches", []):
        letter = str(s.get("letter", "")).strip().upper()[:1]
        if letter in letters[:len(boxes)] and s.get("confident") is True and s.get("material") in MATERIALS \
                and s.get("use") in USES and s["material"] not in seen:
            seen.add(s["material"])
            tiles.append({"name": s["material"], "use": s["use"], "box": boxes[letters.index(letter)]})
    if len(tiles) < 3:
        raise AgentError(f"MATERIALS_NOT_ENOUGH:{len(tiles)}")
    return tiles[:6]


def colour_split(img: Image.Image) -> list[dict]:
    small = np.asarray(img.resize((64, 80)), dtype=np.float64).reshape(-1, 3)
    centers = _kmeans(small, 3)
    lab = np.argmin(((small[:, None] - centers[None]) ** 2).sum(2), 1)
    counts = np.bincount(lab, minlength=3)
    order = np.argsort(-counts)
    pct = [int(round(100 * counts[i] / counts.sum())) for i in order]
    pct[0] += 100 - sum(pct)
    out, used = [], set()
    for p, i in zip(pct, order):
        rgb = [int(v) for v in centers[i]]
        name = min(COLOURS, key=lambda n: sum((a - b) ** 2 for a, b in zip(COLOURS[n], rgb)))
        if name in used:
            name = ("Deep " if sum(rgb) < sum(COLOURS[name]) else "Light ") + name.lower()
        used.add(name)
        out.append({"pct": p, "name": name, "rgb": rgb})
    return out


# ---------------- spec ----------------
def captions(brief: dict) -> tuple[str, str]:
    tags = ["DesignInfra", "DelhiNCRInteriors"]
    for t in brief.get("hashtags") or []:
        t = re.sub(r"[^A-Za-z0-9]", "", str(t))
        if 3 <= len(t) <= 30 and t not in tags:
            tags.append(t)
    tags = " ".join("#" + t for t in tags[:7])
    cta = CTA_LINE
    disclosure = BRAND["disclosure"] + " for inspiration."
    carousel = (f"{brief['title']} ✨\n\n{brief['caption_body']}\n\nSwipe karein: problem → solution, 3 details to copy "
                f"aur material palette 👉\n\n{cta}\n\n{disclosure}\n\n{tags}")
    reel = f"{brief['title']} ✨ {brief['subtitle']}\n\n{cta}\n\n{disclosure}\n\n{tags}"
    return carousel, reel


REEL_ORDER = ("sketch_reveal", "detail_tour", "pan")
# The render+drawing formats (split cover, sketch_reveal reel) stay off until the drawing is good
# enough to post: the founder rejected the filter-made drawing on 27 Nov 2026.
DRAWING_FORMATS = False


# From this day on the reels between the 360 days are hook_tips reels (founder, 26 Dec 2026: hook in the first
# second, quick cuts, 3 practical tips, WhatsApp early). Old and new formats alternate day by day, so two weeks
# of views, saves and shares can show which one works.
HOOK_TIPS_FROM = date(2026, 12, 28)
HOOK_TIPS_ON = False   # founder, 27 Dec 2026: the hook_tips reel did not convince; paused (classic reel on
#                        those days) until the new formats (before/after, "5 options") are approved


# From this day on the reel is drawn at random from the new formats (founder, 28 Dec 2026: "Sare format lo random",
# then "purana nahi chahiye, naya chahiye"): every run of len(ROTATION) days shows each format once, in a shuffled
# order, never the same format within two days. Kits made before the switch get their format while their reel has
# not gone out (backfill_formats). A format that cannot be made on its day (no pictures, quota, a check fails)
# falls back to the classic reel.
ROTATION_FROM = date(2026, 12, 29)
ROTATION = rf.KINDS


def rotation_cycle(c: int) -> list[str]:
    """The order of the reel formats in the c-th run of len(ROTATION) days from ROTATION_FROM: shuffled, and
    reshuffled while a format would come back within two days of the run before."""
    prev = [formats_for(ROTATION_FROM - timedelta(days=d))[1] for d in (2, 1)]
    for k in range(c + 1):
        for attempt in range(100):
            order = list(ROTATION)
            random.Random(f"r11-reel-cycle-{k}" + (f"-{attempt}" if attempt else "")).shuffle(order)
            if order[0] not in prev and order[1] != prev[-1]:
                break
        prev = order[-2:]
    return order


def formats_for(day: date) -> tuple[str, str]:
    """Rotate the look of the posts: cover (render+drawing split or classic hero) and reel style. From
    ROTATION_FROM all reel formats in random order (rotation_cycle); before it every other day the 360 view of
    the room (founder, 6 Dec 2026), in between the classic reels or the hook_tips reel."""
    if day >= ROTATION_FROM:
        c, i = divmod((day - ROTATION_FROM).days, len(ROTATION))
        return "hero", rotation_cycle(c)[i]
    n = (day - date(2026, 1, 1)).days
    reel = "room_360" if n % 2 == 0 else ("hook_tips" if HOOK_TIPS_ON and day >= HOOK_TIPS_FROM
                                         else ("detail_tour", "pan")[(n // 2) % 2])
    if not DRAWING_FORMATS:
        return "hero", reel
    return ("split" if n % 2 == 0 else "hero"), REEL_ORDER[n % len(REEL_ORDER)]


def build_spec(kit, image_rel, image_sha, label, brief, details, tiles, split, model, style="",
               cover="hero", reel_style="pan", drawing=None, views=None) -> dict:
    carousel, reel = captions(brief)
    extra = {"drawing": drawing} if drawing else {}
    if views:
        extra["views"] = views
    return {**extra,
        "schema_version": 1, "template": "auto_v1", "cover": cover, "reel_style": reel_style,
        "kit_id": f"r11-kit-{kit}", "status": "AUTO_GENERATED",
        "publishing": False,
        "source": {"path": image_rel, "sha256": image_sha, "provenance": f"AI-generated by the R11 content agent ({model})"},
        "brand": BRAND,
        "hero": {"eyebrow": f"{(style or 'Concept').upper()} · {label.upper()}", "title": brief["title"],
                 "subtitle": brief["subtitle"]},
        "problem_solution": {"eyebrow": "PROBLEM → SOLUTION", "title": brief["fix_title"],
                             "problem": brief["problem"], "solutions": brief["solutions"]},
        "details": {"eyebrow": "WHAT MAKES IT WORK", "title": "3 details to copy", "items": details},
        "materials": {"eyebrow": "MATERIAL PALETTE", "title": "Materials in this look", "tiles": tiles,
                      "split_title": "COLOUR SPLIT", "split": split},
        "cta": {"eyebrow": "FREE CONSULTATION", "title": "Apne ghar ke liye aisa look chahiye?",
                "body": "2BHK · 3BHK · full home interiors across Delhi NCR",
                "primary": "Enquiry form — link in bio", "secondary": f"WhatsApp  {BRAND['whatsapp_display']}"},
        "reel": {"cards": [{"start": 0.3, "end": 2.7, "title": brief["title"], "sub": f"{label} concept"},
                           {"start": 2.9, "end": 5.4, "title": brief["reel_line"], "sub": brief["solutions"][0]}],
                 "end_card": {"title": "Apne ghar ke liye aisa look?", "sub": "Free consultation",
                              "lines": ["Link in bio", f"WhatsApp {BRAND['whatsapp_display']}"]}},
        "reel_caption": reel, "caption": carousel,
    }


def line_drawing(root: Path, studio, img: Image.Image, kit: str, room: str) -> dict | None:
    """AI line drawing of the accepted render for the split cover / sketch_reveal reel, or None when
    it cannot be made or does not pass (code checks + a vision check that it is the same room)."""
    import drawing as dr
    try:
        out, issues = dr.make_drawing(studio, img)
        if issues:
            return None
        v = parse_json(studio.vision(
            f"Image 1 is a photo of a {room} design. Image 2 should be a line drawing of it. Answer with JSON: "
            "clean_line_drawing (true if image 2 is clean black line art on white, without shading, colour or "
            "messy scribbles), same_room (true if image 2 shows the same room, layout and main furniture as image 1), "
            "text_present (true if image 2 contains any letters or numbers). Reply with one JSON object only, like "
            '{"clean_line_drawing": true, "same_room": true, "text_present": false}.',
            [jpeg(img, 85, 768), jpeg(out, 85, 768)]))
    except AgentError:   # quota or model trouble: post without the drawing formats
        return None
    if not (v.get("clean_line_drawing") is True and v.get("same_room") is True and v.get("text_present") is False):
        return None
    rel = f"{CONCEPTS}/{kit}-drawing.jpg"
    out.save(root / rel, "JPEG", quality=92, subsampling=0)
    return {"path": rel, "sha256": hashlib.sha256((root / rel).read_bytes()).hexdigest(),
            "provenance": "AI line drawing of the concept render (FLUX.2 klein 4B)"}


def room_views(root: Path, studio, img: Image.Image, kit: str, room: str, label: str, style: str,
               tiles: list, notes: list | None = None, dna: dict | None = None) -> list[dict] | None:
    """The other three sides of the room for the 360 reel (views.py), saved next to the render; None when
    a side does not pass its checks. Quota or model errors propagate (AgentError): try again later."""
    import views as vw
    left = studio.left("edit") if hasattr(studio, "left") else None
    if left is not None and left < len(vw.sides_for(label)):   # would run out half way: wait for tomorrow's cap
        raise AgentError(f"STUDIO_EDIT_CAP_LOW:{left} left")
    try:
        finishes = vw.describe_finishes(studio, img, parse_json, jpeg)
    except ValueError:
        if notes is not None:
            notes.append({"side": "-", "issues": ["FINISHES_UNREADABLE"]})
        return None
    prompts = vw.side_prompts(room, label, style, STYLE_GUIDE[style], tiles, finishes, ROOM_SETTING.get(label), dna)

    def strict(view):
        res = qa_image(studio, view, room)
        if res["ok"]:
            return []
        qa = res.get("qa") or {}
        bad = [k for k, want in (("photorealistic", True), ("matches_room", True), ("distorted_or_broken_objects", False),
                                 ("people_present", False), ("text_or_logos", False), ("premium_designer_look", True))
               if qa.get(k) is not want]
        return [res["why"] + (f":{','.join(bad)}" if bad else "") + (f":q{qa['quality']}" if "quality" in qa else "")]

    good = vw.make_views(studio, img, room, prompts, parse_json, jpeg, strict, notes)
    if not good:
        return None
    out = []
    for i, (view, side) in enumerate(zip(good, vw.sides_for(label)), 1):
        rel = f"{CONCEPTS}/{kit}-side{i}.jpg"
        view.save(root / rel, "JPEG", quality=92, subsampling=0)
        out.append({"path": rel, "sha256": hashlib.sha256((root / rel).read_bytes()).hexdigest(),
                    "side": side.split(":")[0].removeprefix("the "),
                    "provenance": "AI-generated side of the same room for the 360 reel (FLUX.2 klein 4B)"})
    return out


def make_format_voice(root: Path, kit: str, made: dict, client=None, rel_dir: str = CONCEPTS) -> dict | None:
    """Hindi voiceover lines for a format reel (one per segment), or None when the voice cannot be used today."""
    try:
        return vo.spec_voice(vo.synthesize(root, rel_dir, f"{kit}-{made['format_reel']['kind']}", made["say"], client,
                                           max_secs=10.0))
    except vo.VoiceError as e:
        print(json.dumps({"voice": "skipped", "kit": kit, "why": str(e)[:200]}))
        return None


def make_voice(root: Path, kit: str, ht: dict) -> dict | None:
    """Arjun voiceover lines for a hook_tips kit, or None when Polly cannot be used today (text-only reel)."""
    try:
        return vo.spec_voice(vo.synthesize(root, CONCEPTS, kit, vo.lines_for(ht)))
    except vo.VoiceError as e:
        print(json.dumps({"voice": "skipped", "kit": kit, "why": str(e)}))
        return None


def create_concept(root: Path, studio, day: date, slots: list[str], render_check=None, shift=0,
                   reel_check=None) -> dict:
    kit = f"auto-{day:%Y%m%d}"
    dna = dna_for(day, shift, dna_history(root, kit))
    room, label, style = dna["room"], dna["label"], dna["style"]
    image_rel = f"{CONCEPTS}/{kit}.jpg"
    draft_path = root / DRAFTS / f"{kit}.json"
    draft = load(draft_path, None)
    if draft and (root / image_rel).exists() and draft.get("room") == room and draft.get("style") == style:
        brief, attempts = draft["brief"], draft["image_attempts"]
        dna = draft.get("dna") or dna
        img = Image.open(root / image_rel).convert("RGB")
    else:
        brief = write_brief(studio, room, label, style, dna)
        img, attempts = make_image(studio, room, style, brief["scene"], label, dna)
        (root / CONCEPTS).mkdir(parents=True, exist_ok=True)
        img.save(root / image_rel, "JPEG", quality=92, subsampling=0)
        img = Image.open(root / image_rel).convert("RGB")     # work from the exact saved bytes
        draft = {"room": room, "style": style, "dna": dna, "brief": brief, "image_attempts": attempts, "failures": 0}
        save(draft_path, draft)
    spec_path = root / SPECS / f"{kit}.json"
    try:
        details = write_details(studio, img, label)
        tiles = write_materials(studio, img)
        split = colour_split(img)
        image_sha = hashlib.sha256((root / image_rel).read_bytes()).hexdigest()
        cover, reel_style = formats_for(day)
        drawing = None
        if cover == "split" or reel_style == "sketch_reveal":
            drawing = line_drawing(root, studio, img, kit, room)
            if drawing is None:   # no drawing good enough today: the classic formats instead
                cover, reel_style = "hero", "detail_tour" if reel_style == "sketch_reveal" else reel_style
        views, views_status, notes = None, None, []
        if reel_style == "room_360":
            try:
                views = room_views(root, studio, img, kit, room, label, style, tiles, notes, dna)
                views_status = "made" if views else "failed"
            except AgentError:    # quota or model trouble: classic reel now, views may follow (backfill_views)
                views_status = "quota"
            if not views:
                reel_style = "detail_tour"
        made, format_status = None, None
        if reel_style in rf.KINDS:
            try:
                made = fm.make(sys.modules[__name__], reel_style, root, studio, kit, load(root / LOG, {"concepts": {}}),
                               img=img, room=room, label=label, style=style, brief=brief, tiles=tiles)
                format_status = "made"
            except Exception as e:   # not today (no pictures, quota, a check failed): the classic reel instead
                format_status = f"failed: {type(e).__name__}: {e}"[:160]
                reel_style = "detail_tour"
        ht, hook_status = None, None
        if reel_style == "hook_tips":
            try:
                ht = write_hook_tips(studio, label, style, brief["problem"], details)
            except AgentError as e:   # no valid text today: the classic reel instead
                hook_status = f"failed: {e}"[:160]
                reel_style = "detail_tour"
        spec = build_spec(kit, image_rel, image_sha, label, brief, details, tiles, split, "FLUX.2 klein 9B", style,
                          cover, "detail_tour" if (ht or made) else reel_style, drawing, views)
        if ht:
            spec = apply_hook_tips(spec, ht, make_voice(root, kit, ht) if vo.VOICE_LIVE else None)
        if made:
            spec = fm.apply(spec, made, make_format_voice(root, kit, made) if vo.VOICE_LIVE else None)
        save(spec_path, spec)
        if render_check:          # build the slides once now, so a layout problem fails here, not at post time
            render_check(root, spec_path)
        if (ht or made) and reel_check:   # the reel too: if OCR cannot read it back, the classic reel goes out
            problems = reel_check(root, spec_path)
            if ht:
                hook_status = "made" if not problems else f"failed: {'; '.join(problems)}"[:160]
            else:
                format_status = "made" if not problems else f"failed: {'; '.join(problems)}"[:160]
            if problems:
                spec = build_spec(kit, image_rel, image_sha, label, brief, details, tiles, split, "FLUX.2 klein 9B",
                                  style, cover, "detail_tour", drawing, views)
                save(spec_path, spec)
    except Exception:
        spec_path.unlink(missing_ok=True)
        draft["failures"] = draft.get("failures", 0) + 1
        if draft["failures"] >= MAX_DRAFT_FAILURES:   # start over with a new brief and image next time
            draft_path.unlink(missing_ok=True)
            (root / image_rel).unlink(missing_ok=True)
        else:
            save(draft_path, draft)
        raise
    draft_path.unlink(missing_ok=True)
    # slots: am -> reel, pm -> carousel; a lone free slot always gets the carousel
    sched = load(root / SCHEDULE, {"items": []})
    fmts = {"am": "reel", "pm": "carousel"} if len(slots) == 2 else {slots[0]: "carousel"}
    for slot in slots:
        t, _ = SLOTS[slot]
        sched["items"].append({"id": f"{day:%Y%m%d}-{slot}-{fmts[slot]}", "kit": kit, "format": fmts[slot],
                               "at": datetime.combine(day, t, IST).isoformat()})
    sched["items"].sort(key=lambda i: i["at"])
    save(root / SCHEDULE, sched)
    fmt = {}
    if format_status:
        fmt = {"reel_format": dict(fm.record(made), status=format_status) if made else
               {"kind": formats_for(day)[1], "key": "", "images": [], "status": format_status}}
    return {"kit": kit, "room": room, "style": style, "dna": dna, "title": brief["title"], "slots": slots,
            "image_attempts": attempts, "views": views_status, **({"hook_tips": hook_status} if hook_status else {}),
            **fmt,
            **({"views_issues": [f"{n['side']}: {' | '.join(n['issues'])}"[:160] for n in notes if n["issues"]][-6:]}
               if views_status == "failed" else {})}


# the publish job of a later run (the next :47) is the first that can post an item not yet due now; this run
# commits the rebuilt kit before that (runs of the workflow queue one after another)
VIEWS_LEAD = timedelta(minutes=10)


def backfill_views(root: Path, studio, now: datetime, log: dict) -> str | None:
    """A concept whose day calls for the 360 reel but that has no views yet (made before the 360 reel
    existed, or the AI quota ran out at the time) gets them while its reel has not gone out: one kit per
    run, each kit tried once (a failed side is not retried). Returns the kit that got its views."""
    sched = load(root / SCHEDULE, {"items": []})
    done = load(root / "r11/design_kit/published.json", {"items": {}})["items"]
    tried = log.setdefault("views_tried", [])
    for item in sched["items"]:
        kit = item["kit"]
        if item["format"] != "reel" or not re.fullmatch(r"auto-\d{8}", kit) or kit in tried \
                or done.get(item["id"], {}).get("status") in ("PUBLISHED", "RECOVERED") \
                or datetime.fromisoformat(item["at"]) < now + VIEWS_LEAD \
                or formats_for(datetime.strptime(kit[5:], "%Y%m%d").date())[1] != "room_360":
            continue
        spec_path = root / SPECS / f"{kit}.json"
        info = log["concepts"].get(kit, {})
        if not spec_path.exists() or not info.get("room") or not info.get("style"):
            continue
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        if spec.get("views") or spec.get("reel_style") == "room_360":
            continue
        src = root / spec["source"]["path"]
        if hashlib.sha256(src.read_bytes()).hexdigest() != spec["source"]["sha256"]:
            continue
        label = next((lb for r, lb in ROOMS if r == info["room"]), None)
        img = Image.open(src).convert("RGB")
        notes = []
        views = room_views(root, studio, img, kit, info["room"], label, info["style"], spec["materials"]["tiles"], notes,
                           info.get("dna"))
        tried.append(kit)
        if not views:
            info["views"] = "failed"
            info["views_issues"] = [f"{n['side']}: {' | '.join(n['issues'])}"[:160] for n in notes if n["issues"]][-6:]
            return None
        info["views"] = "made"
        info.pop("views_issues", None)
        spec["views"], spec["reel_style"] = views, "room_360"
        save(spec_path, spec)
        return kit
    return None


def backfill_hook_tips(root: Path, studio, now: datetime, log: dict, reel_check=None) -> str | None:
    """A concept made before its day became a hook_tips day (or before the reel existed) gets the hook and
    tips while its reel has not gone out: one kit per run, each kit tried once. Returns the kit changed."""
    sched = load(root / SCHEDULE, {"items": []})
    done = load(root / "r11/design_kit/published.json", {"items": {}})["items"]
    tried = log.setdefault("hook_tips_tried", [])
    for item in sched["items"]:
        kit = item["kit"]
        if item["format"] != "reel" or not re.fullmatch(r"auto-\d{8}", kit) or kit in tried \
                or done.get(item["id"], {}).get("status") in ("PUBLISHED", "RECOVERED") \
                or datetime.fromisoformat(item["at"]) < now + VIEWS_LEAD \
                or formats_for(datetime.strptime(kit[5:], "%Y%m%d").date())[1] != "hook_tips":
            continue
        spec_path = root / SPECS / f"{kit}.json"
        info = log["concepts"].get(kit, {})
        if not spec_path.exists() or not info.get("room") or not info.get("style"):
            continue
        old = spec_path.read_text(encoding="utf-8")
        spec = json.loads(old)
        if spec.get("reel_style") in ("hook_tips", "room_360") or len(spec["details"]["items"]) < 3:
            continue
        label = next((lb for r, lb in ROOMS if r == info["room"]), None) or info["room"]
        tried.append(kit)
        try:
            ht = write_hook_tips(studio, label, info["style"], spec["problem_solution"]["problem"],
                                 spec["details"]["items"])
        except AgentError as e:
            if "STUDIO_429" in str(e):   # the day's AI quota is used up: try this kit again in a later run
                tried.remove(kit)
            raise
        save(spec_path, apply_hook_tips(spec, ht, make_voice(root, kit, ht) if vo.VOICE_LIVE else None))
        problems = reel_check(root, spec_path) if reel_check else []
        if problems:
            spec_path.write_text(old, encoding="utf-8")       # keep the reel it had
            info["hook_tips"] = f"failed: {'; '.join(problems)}"[:160]
            return None
        info["hook_tips"] = "made"
        return kit
    return None


def backfill_formats(root: Path, studio, now: datetime, log: dict, reel_check=None) -> str | None:
    """A concept made before the switch to the new formats gets its day's format while its reel has not gone out:
    one kit per run, each kit tried once (again later if the AI quota ran out). Returns the kit changed."""
    sched = load(root / SCHEDULE, {"items": []})
    done = load(root / "r11/design_kit/published.json", {"items": {}})["items"]
    tried = log.setdefault("formats_tried", [])
    for item in sched["items"]:
        kit = item["kit"]
        if item["format"] != "reel" or not re.fullmatch(r"auto-\d{8}", kit) or kit in tried \
                or done.get(item["id"], {}).get("status") in ("PUBLISHED", "RECOVERED") \
                or datetime.fromisoformat(item["at"]) < now + VIEWS_LEAD:
            continue
        kind = formats_for(datetime.strptime(kit[5:], "%Y%m%d").date())[1]
        spec_path = root / SPECS / f"{kit}.json"
        info = log["concepts"].get(kit, {})
        if kind not in rf.KINDS or not spec_path.exists() or not info.get("room") or not info.get("style"):
            continue
        old = spec_path.read_text(encoding="utf-8")
        spec = json.loads(old)
        if spec.get("reel_style") in rf.KINDS or not (root / CONCEPTS / f"{kit}.jpg").exists():
            continue
        room = info["room"]
        label = next((lb for r, lb in ROOMS if r == room), None) or room
        tried.append(kit)
        try:
            made = fm.make(sys.modules[__name__], kind, root, studio, kit, log,
                           img=Image.open(root / CONCEPTS / f"{kit}.jpg").convert("RGB"), room=room, label=label,
                           style=info["style"], brief={"title": spec["hero"]["title"]},
                           tiles=spec["materials"]["tiles"])
        except Exception as e:
            if "STUDIO_429" in str(e):   # the day's AI quota is used up: try this kit again in a later run
                tried.remove(kit)
                raise
            info["reel_format"] = {"kind": kind, "key": "", "images": [], "status": f"failed: {type(e).__name__}: {e}"[:160]}
            return None
        save(spec_path, fm.apply(spec, made, make_format_voice(root, kit, made) if vo.VOICE_LIVE else None))
        problems = reel_check(root, spec_path) if reel_check else []
        if problems:
            spec_path.write_text(old, encoding="utf-8")       # keep the reel it had
            info["reel_format"] = dict(fm.record(made), status=f"failed: {'; '.join(problems)}"[:160])
            return None
        info["reel_format"] = dict(fm.record(made), status="made")
        return kit
    return None


VOICE_TRIES = 3


def backfill_voice(root: Path, now: datetime, log: dict, reel_check=None) -> str | None:
    """A format reel that went into its kit without the voice (no key yet, or the service failed) gets it while
    the reel has not gone out: one kit per run, at most VOICE_TRIES tries a kit once a key is there."""
    if not vo.VOICE_LIVE or not os.environ.get("SARVAM_API_KEY", "").strip():
        return None
    sched = load(root / SCHEDULE, {"items": []})
    done = load(root / "r11/design_kit/published.json", {"items": {}})["items"]
    tries = log.setdefault("voice_tries", {})
    for item in sched["items"]:
        kit = item["kit"]
        if item["format"] != "reel" or not re.fullmatch(r"auto-\d{8}", kit) or tries.get(kit, 0) >= VOICE_TRIES \
                or done.get(item["id"], {}).get("status") in ("PUBLISHED", "RECOVERED") \
                or datetime.fromisoformat(item["at"]) < now + VIEWS_LEAD:
            continue
        spec_path = root / SPECS / f"{kit}.json"
        if not spec_path.exists():
            continue
        old = spec_path.read_text(encoding="utf-8")
        spec = json.loads(old)
        fr = spec.get("format_reel")
        say = fm.say_for(fr) if spec.get("reel_style") in rf.KINDS and fr else None
        if not say or spec.get("voice"):
            continue
        tries[kit] = tries.get(kit, 0) + 1
        voice = make_format_voice(root, kit, {"format_reel": fr, "say": say})
        if not voice:
            return None
        spec["voice"] = voice
        spec["format_reel"] = dict(fr, say=say)
        save(spec_path, spec)
        problems = reel_check(root, spec_path) if reel_check else []
        if problems:
            spec_path.write_text(old, encoding="utf-8")       # keep the reel without the voice
            return None
        log["concepts"].get(kit, {})["voice"] = "made"
        return kit
    return None


def run(root: Path, studio, now: datetime, render_check=None, max_new=1, reel_check=None) -> dict:
    sched = load(root / SCHEDULE, {"items": []})
    log = load(root / LOG, {"concepts": {}, "events": []})
    todo = missing_days(sched, now)
    done = []
    for day, slots in todo[:max_new]:
        at = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            rejected = sum(1 for e in log["events"] if e.get("day") == str(day) and "IMAGE_REJECTED" in e.get("error", ""))
            info = create_concept(root, studio, day, slots, render_check, shift=rejected, reel_check=reel_check)
            log["concepts"][info["kit"]] = {"created_at": at, **info}
            log["events"].append({"at": at, "day": str(day), "result": "created", "kit": info["kit"]})
            if info.get("views") == "failed":
                log.setdefault("views_tried", []).append(info["kit"])
            if str(info.get("hook_tips", "")).startswith("failed"):   # not tried again by backfill_hook_tips
                log.setdefault("hook_tips_tried", []).append(info["kit"])
            done.append(info["kit"])
        except Exception as e:  # any failure is logged; posting of existing items is never blocked
            log["events"].append({"at": at, "day": str(day), "result": "failed",
                                  "error": f"{type(e).__name__}: {e}"[:300]})
        log["events"] = log["events"][-60:]
        save(root / LOG, log)
    at = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        kit = backfill_views(root, studio, now, log)
        if kit:
            log["events"].append({"at": at, "result": "views_added", "kit": kit})
    except AgentError as e:   # quota: the kit is tried again in a later run (one note, not an event per hour)
        log["views_later"] = {"at": at, "error": str(e)[:200]}
    except Exception as e:  # never blocks posting
        log["events"].append({"at": at, "result": "views_failed", "error": f"{type(e).__name__}: {e}"[:300]})
    try:
        kit = backfill_hook_tips(root, studio, now, log, reel_check)
        if kit:
            log["events"].append({"at": at, "result": "hook_tips_added", "kit": kit})
    except Exception as e:  # never blocks posting; the kit keeps its classic reel
        if "STUDIO_429" in str(e):   # quota: tried again in a later run (one note, not an event per hour)
            log["hook_tips_later"] = {"at": at, "error": str(e)[:200]}
        else:
            log["events"].append({"at": at, "result": "hook_tips_failed", "error": f"{type(e).__name__}: {e}"[:300]})
    try:
        kit = backfill_formats(root, studio, now, log, reel_check)
        if kit:
            log["events"].append({"at": at, "result": "format_added", "kit": kit})
    except Exception as e:  # never blocks posting; the kit keeps its classic reel
        if "STUDIO_429" in str(e):
            log["formats_later"] = {"at": at, "error": str(e)[:200]}
        else:
            log["events"].append({"at": at, "result": "format_failed", "error": f"{type(e).__name__}: {e}"[:300]})
    try:
        kit = backfill_voice(root, now, log, reel_check)
        if kit:
            log["events"].append({"at": at, "result": "voice_added", "kit": kit})
    except Exception as e:  # never blocks posting; the reel keeps text and music
        log["events"].append({"at": at, "result": "voice_failed", "error": f"{type(e).__name__}: {e}"[:300]})
    log["voice_tries"] = dict(list(log.get("voice_tries", {}).items())[-30:])
    log["formats_tried"] = log.get("formats_tried", [])[-30:]
    log["hook_tips_tried"] = log.get("hook_tips_tried", [])[-30:]
    log["views_tried"] = log.get("views_tried", [])[-30:]
    log["events"] = log["events"][-60:]
    save(root / LOG, log)
    fillers = fill_gaps(root, now)
    if fillers:
        at = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        log["events"].append({"at": at, "result": "filled", "items": fillers})
        log["events"] = log["events"][-60:]
        save(root / LOG, log)
    return {"missing_days": [str(d) for d, _ in todo], "created": done, "filled": fillers,
            "last_event": log["events"][-1] if log["events"] else None}


FILL_WINDOW = timedelta(hours=6)
FILL_MAX_AGE = timedelta(days=14)


def fill_gaps(root: Path, now: datetime) -> list[str]:
    """A slot that is about to come up empty (no new concept could be made in time) gets the
    not-yet-scheduled format of a recent auto kit, e.g. the reel of a concept that only went out
    as a carousel. Keeps the 07:00 / 19:00 rhythm when generation fails or the AI quota is out."""
    sched = load(root / SCHEDULE, {"items": []})
    taken = {datetime.fromisoformat(i["at"]).astimezone(IST).replace(second=0, microsecond=0) for i in sched["items"]}
    kits = sorted({i["kit"] for i in sched["items"] if re.fullmatch(r"auto-\d{8}", i["kit"])}, reverse=True)
    added = []
    today = now.astimezone(IST).date()
    for k in range(2):
        for slot, (t, _) in SLOTS.items():
            at = datetime.combine(today + timedelta(days=k), t, IST)
            if not (now + LEAD <= at <= now + FILL_WINDOW) or at in taken:
                continue
            for kit in kits:
                made = datetime.strptime(kit[5:], "%Y%m%d").replace(tzinfo=IST)
                if now - made > FILL_MAX_AGE or not (root / SPECS / f"{kit}.json").exists():
                    continue
                used = {i["format"] for i in sched["items"] if i["kit"] == kit}
                missing = [f for f in ("reel", "carousel") if f not in used]
                if missing:
                    item = {"id": f"{at:%Y%m%d}-{slot}-{missing[0]}-filler", "kit": kit, "format": missing[0],
                            "at": at.isoformat()}
                    sched["items"].append(item)
                    taken.add(at)
                    added.append(item["id"])
                    break
    if added:
        sched["items"].sort(key=lambda i: i["at"])
        save(root / SCHEDULE, sched)
    return added


def render_check(root: Path, spec_path: Path):
    import build_kit
    with tempfile.TemporaryDirectory() as tmp:
        build_kit.build(root, spec_path, Path(tmp) / "kit", with_reel=False)


def reel_check(root: Path, spec_path: Path) -> list[str]:
    """Build the whole kit once and read the hook_tips or format reel back with OCR, as the reviewer will at
    post time. Problems found here switch the kit to the classic reel, so its posts are never blocked."""
    import build_kit
    import review_kit
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "kit"
        try:
            build_kit.build(root, spec_path, out, with_reel=True)
        except Exception as e:  # e.g. REEL_TEXT_TOO_LONG
            return [f"BUILD:{e}"[:120]]
        issues, _ = review_kit.reel_ocr_check(out, json.loads(spec_path.read_text(encoding="utf-8")))
        return issues


def voice_sample(root: Path, now: datetime, client=None) -> dict:
    """A voiced build of the next hook_tips reel for the founder to hear before VOICE_LIVE is switched on:
    campaigns/r11/samples/<kit>/reel.mp4. The kit itself and its posts do not change."""
    import build_kit
    sched = load(root / SCHEDULE, {"items": []})
    done = load(root / "r11/design_kit/published.json", {"items": {}})["items"]
    kits = [i["kit"] for i in sched["items"] if i["format"] == "reel"
            and done.get(i["id"], {}).get("status") not in ("PUBLISHED", "RECOVERED")
            and datetime.fromisoformat(i["at"]) > now] + \
           [i["kit"] for i in reversed(sched["items"]) if i["format"] == "reel"]
    kit = next((k for k in kits if (root / SPECS / f"{k}.json").exists()
                and json.loads((root / SPECS / f"{k}.json").read_text(encoding="utf-8")).get("hook_tips")), None)
    if not kit:
        raise AgentError("NO_HOOK_TIPS_KIT")
    spec = json.loads((root / SPECS / f"{kit}.json").read_text(encoding="utf-8"))
    rel = f"campaigns/r11/samples/{kit}"
    lines = vo.synthesize(root, rel, kit, vo.lines_for(spec["hook_tips"]), client)
    spec["voice"] = vo.spec_voice(lines)
    save(root / rel / "spec.json", spec)
    with tempfile.TemporaryDirectory() as tmp:
        m = build_kit.build(root, root / rel / "spec.json", Path(tmp) / "kit", with_reel=True)
        (root / rel / "reel.mp4").write_bytes((Path(tmp) / "kit" / "reel.mp4").read_bytes())
    reel = next(o for o in m["outputs"] if o["kind"] == "reel")
    return {"kit": kit, "sample": f"{rel}/reel.mp4", "seconds": reel["seconds"], "voice": vo.VOICE["speaker"],
            "lines": [ln["text"] for ln in lines]}


SAMPLES = "campaigns/r11/samples/formats"


def format_samples(root: Path, studio, kinds=rf.KINDS, voice_client=None, pexels=None) -> dict:
    """One sample reel of each new format from the newest concept, with the Hindi voice if it can be used, for
    the founder to see before the formats go live (campaigns/r11/samples/formats). Posts nothing; the schedule,
    the kits and the concept log do not change."""
    import build_kit
    import review_kit
    log = load(root / LOG, {"concepts": {}})
    base_kit = next((k for k in sorted(log["concepts"], reverse=True)
                     if (root / SPECS / f"{k}.json").exists() and (root / CONCEPTS / f"{k}.jpg").exists()), None)
    if not base_kit:
        raise AgentError("NO_CONCEPT_FOR_SAMPLES")
    base = json.loads((root / SPECS / f"{base_kit}.json").read_text(encoding="utf-8"))
    info = log["concepts"][base_kit]
    room = info["room"]
    label = next((lb for r, lb in ROOMS if r == room), room)
    img = Image.open(root / CONCEPTS / f"{base_kit}.jpg").convert("RGB")
    (root / SAMPLES).mkdir(parents=True, exist_ok=True)
    report = {"base_kit": base_kit}
    voice_error = None
    if voice_client is None:
        try:
            voice_client = vo.Sarvam()
        except vo.VoiceError as e:
            voice_error = str(e)
    for kind in kinds:
        entry = {}
        try:
            made = fm.make(sys.modules[__name__], kind, root, studio, f"sample-{kind}", log, img=img, room=room,
                           label=label, style=info.get("style", ""), brief={"title": base["hero"]["title"]},
                           tiles=base["materials"]["tiles"], pexels=pexels, save_dir=SAMPLES,
                           after_rel=f"{CONCEPTS}/{base_kit}.jpg")
            voice = None
            if voice_client is not None:
                voice = make_format_voice(root, "sample", made, voice_client, SAMPLES)
            spec = fm.apply(dict(base, kit_id=f"r11-sample-{kind}"), made, voice)
            spec_path = root / SAMPLES / f"{kind}.json"
            save(spec_path, spec)
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "kit"
                m = build_kit.build(root, spec_path, out, with_reel=True)
                (root / SAMPLES / f"{kind}.mp4").write_bytes((out / "reel.mp4").read_bytes())
                issues, _ = review_kit.reel_ocr_check(out, spec)
            reel = next(o for o in m["outputs"] if o["kind"] == "reel")
            entry = {"ok": True, "key": made["format_reel"]["key"], "seconds": reel["seconds"], "voice": reel["voice"],
                     "ocr_issues": issues, "caption": made["caption"]}
        except Exception as e:   # one failed format must not hide the others
            entry = {"ok": False, "error": f"{type(e).__name__}: {e}"[:400]}
        report[kind] = entry
    if voice_error:
        report["voice_error"] = voice_error
    save(root / SAMPLES / "report.json", report)
    return report


def main():
    root = HERE.parents[1]
    sys.path.insert(0, str(HERE))
    if "--format-samples" in sys.argv:
        out = format_samples(root, Studio())
        print(json.dumps(out, ensure_ascii=False)[:4000])
        return
    if "--voice-sample" in sys.argv:
        try:
            out = voice_sample(root, datetime.now(timezone.utc))
        except (AgentError, vo.VoiceError) as e:
            print(json.dumps({"ok": False, "error": str(e)}))
            sys.exit(1)
        print(json.dumps({"ok": True, **out}, ensure_ascii=False))
        return
    out = run(root, Studio(), datetime.now(timezone.utc), render_check, reel_check=reel_check)
    print(json.dumps({"ok": True, **out}, ensure_ascii=False))


if __name__ == "__main__":
    main()
