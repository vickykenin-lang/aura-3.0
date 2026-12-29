"""Content of the new reel formats (founder, 28 Dec 2026: "Sare format lo random"): what each reel shows and
says. reel_formats.py draws it.

  options      "Aapka bedroom kaunsa?": 4-5 of our past concepts of one room, each a different style
  psychology   "Interior ki dark psychology": a written topic (topic_bank.py), pictures from our concepts
  contractor   "Contractor se kaise nipatein": a written topic, pictures from our concepts
  before_after the day's concept, after a plain "before" of the same room drawn by the edit model
  world_style  a design style of the world: stock photos from Pexels (credited), then one of our concepts
               restyled in it by the edit model ("Indian ghar mein")

Each function takes the content agent module (ca) for its helpers, so there is no import loop. Anything
that cannot be made today raises FormatUnavailable and the kit keeps its classic reel.
"""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

from PIL import Image

import reel_formats as rf
import stock
import topic_bank as tb

PLAIN = re.compile(r"^[A-Za-z0-9 ,.'?!+-]+$")
NUM_HI = ["एक", "दो", "तीन", "चार", "पाँच"]
ROOM_WORD = {"Living room": "living room", "Bedroom": "bedroom", "Kitchen": "kitchen", "Dining": "dining",
             "Kids room": "kids room", "Wardrobe": "wardrobe", "Pooja unit": "pooja unit", "Home office": "home office",
             "Balcony": "balcony", "Foyer": "foyer", "TV wall": "TV wall", "Guest room": "guest room",
             "Powder room": "powder room", "Bar unit": "bar unit"}
# the "options" reel compares concepts of one kind of room; master and guest bedrooms count as one
FAMILY = {"Guest room": "Bedroom", "TV wall": "Living room"}
BEFORE_FURNITURE = {
    "Bedroom": "a basic old wooden double bed with a plain bedsheet", "Guest room": "a basic old wooden bed with a plain bedsheet",
    "Kids room": "a basic single bed and a plain study table", "Living room": "a basic old wooden sofa with faded cushions",
    "TV wall": "a small TV on a plain low table", "Dining": "a plain old dining table with four basic chairs",
    "Kitchen": "plain old white kitchen cabinets and a black granite counter",
    "Wardrobe": "a plain old steel almirah against the wall", "Home office": "a plain table and a basic chair",
    "Foyer": "a plain shoe rack by the door", "Balcony": "two plastic chairs on plain grey tiles",
    "Powder room": "a plain white washbasin with a small mirror", "Pooja unit": "a small plain wooden shelf",
    "Bar unit": "a plain low cabinet"}


class FormatUnavailable(Exception):
    pass


# ---------- the library of our past concepts ----------
def label_of(ca, room: str) -> str | None:
    return next((lb for r, lb in ca.ROOMS if r == room), None)


def library(ca, root: Path, log: dict) -> list[dict]:
    """Our concepts on disk, newest first: the render of each kit (and its 360 sides, marked "side")."""
    out = []
    for kit, info in sorted(log.get("concepts", {}).items(), reverse=True):
        label = label_of(ca, info.get("room", ""))
        rel = f"{ca.CONCEPTS}/{kit}.jpg"
        spec_path = root / ca.SPECS / f"{kit}.json"
        if not label or not (root / rel).exists() or not spec_path.exists():
            continue
        spec = ca.load(spec_path, {})
        tiles = [t.get("name", "") for t in spec.get("materials", {}).get("tiles", [])]
        base = {"kit": kit, "label": label, "style": info.get("style", ""), "title": spec.get("hero", {}).get("title", ""),
                "tiles": [t for t in tiles if PLAIN.fullmatch(t or "")]}
        out.append({**base, "path": rel})
        for v in spec.get("views") or []:
            if (root / v["path"]).exists():
                out.append({**base, "path": v["path"], "side": True})
    return out


def history(log: dict) -> list[dict]:
    """The format reels made so far, oldest first: {"kit", "kind", "key", "images"}."""
    rows = [dict(info["reel_format"], kit=kit) for kit, info in sorted(log.get("concepts", {}).items())
            if isinstance(info.get("reel_format"), dict) and info["reel_format"].get("kind")]
    return rows


def _entry(root: Path, rel: str, credit: str | None = None) -> dict:
    e = {"path": rel, "sha256": hashlib.sha256((root / rel).read_bytes()).hexdigest()}
    if credit:
        e["credit"] = credit
    return e


def _usage(hist: list[dict]) -> dict:
    """How recently each picture was used in a format reel (higher = more recent)."""
    used = {}
    for i, h in enumerate(hist):
        for p in h.get("images", []):
            used[p] = i + 1
    return used


def pick_pictures(lib: list[dict], wants: list[tuple], hist: list[dict]) -> list[dict]:
    """One picture per item, never twice in a reel: a concept of one of the item's rooms if there is one, a
    picture not used in a format reel before, then the better room, a render before a 360 side, the one used
    longest ago."""
    used = _usage(hist)
    taken, out = set(), []
    for rooms in wants:
        best = None
        for e in lib:
            if e["path"] in taken:
                continue
            fit = e["label"] in rooms
            rank = rooms.index(e["label"]) if fit else len(rooms) + tb.ANY.index(e["label"]) \
                if e["label"] in tb.ANY else 99
            key = (not fit, used.get(e["path"], 0) > 0, rank, e.get("side", False), used.get(e["path"], 0))
            if best is None or key < best[0]:
                best = (key, e)
        if best is None:
            raise FormatUnavailable("FORMAT_NOT_ENOUGH_PICTURES")
        taken.add(best[1]["path"])
        out.append(best[1])
    return out


def _next(bank: list[dict], key: str, hist: list[dict], kind: str) -> list[dict]:
    """Bank entries in the order to try: never used first (bank order), then the longest unused."""
    last = {h["key"]: i for i, h in enumerate(hist) if h["kind"] == kind}
    return sorted(bank, key=lambda t: (t[key] in last, last.get(t[key], -1)))


def _caption(ca, head: str, lines: list[str], tail: str = "", tags=("DesignInfra", "DelhiNCRInteriors",
                                                                    "InteriorDesign", "HomeDecorIndia")) -> str:
    body = "\n".join(lines)
    disclosure = ca.BRAND["disclosure"] + " for inspiration."
    extra = f"\n\n{tail}" if tail else ""
    return (f"{head}\n\n{body}{extra}\n\n{ca.CTA_LINE}\n\n{disclosure}\n\n" + " ".join("#" + t for t in tags))


# ---------- options ----------
def options_say(word: str, titles: list[str]) -> list[str]:
    n = len(titles)
    return ([f"आपका {word} कौन सा? {NUM_HI[n - 1]} style देखो, और comment में number बताओ।"]
            + [f"नंबर {NUM_HI[i]}: {t}।" for i, t in enumerate(titles)]
            + [f"कौन सा पसंद आया? Comment में एक से {NUM_HI[n - 1]} तक number लिखो।"])


def make_options(ca, root: Path, log: dict) -> dict:
    lib = [e for e in library(ca, root, log) if not e.get("side")]
    hist = history(log)
    groups = {}
    for e in lib:
        groups.setdefault(FAMILY.get(e["label"], e["label"]), []).append(e)
    last = {h["key"]: i for i, h in enumerate(hist) if h["kind"] == "options"}
    best = None
    for fam, entries in groups.items():
        picked, styles = [], set()
        for e in entries:                                 # newest first, one per style
            s = e["style"].strip().lower()
            if s and s not in styles and PLAIN.fullmatch(e["style"]):
                styles.add(s)
                picked.append(e)
        if len(picked) < 4:
            continue
        key = (fam in last, last.get(fam, -1), -len(picked))
        if best is None or key < best[0]:
            best = (key, fam, picked[:5])
    if not best:
        raise FormatUnavailable("FORMAT_NO_ROOM_WITH_4_STYLES")
    _, fam, picked = best
    n = len(picked)
    word = ROOM_WORD.get(fam, fam.lower())
    images = [_entry(root, e["path"]) for e in picked]
    items = []
    for i, e in enumerate(picked):
        style = e["style"].strip()
        style = style[:1].upper() + style[1:]
        mats = " + ".join(e["tiles"][:2]) or "Design concept"
        items.append({"image": i, "tag": f"Style {i + 1}", "title": style, "sub": mats})
    fr = {"kind": "options", "key": fam, "images": images,
          "hook": {"eyebrow": f"{n} options", "title": f"Aapka {word} kaunsa?",
                   "sub": f"{n} style, comment karo 1 se {n}", "images": [1 % n, 3 % n, 0]},
          "items": items, "ask": {"grid": True, "title": "Kaunsa pasand?", "sub": f"Comment karo 1 se {n}"}}
    say = options_say(word, [it["title"] for it in items])
    caption = _caption(ca, f"Aapka {word} kaunsa? 1 se {n} comment karo 👇",
                       [f"{i + 1}. {it['title']}: {it['sub']}" for i, it in enumerate(items)],
                       tags=("DesignInfra", "DelhiNCRInteriors", "InteriorDesign", f"{fam.replace(' ', '')}Design"))
    return {"format_reel": fr, "say": say, "caption": caption}


# ---------- written topics ----------
def make_topic(ca, root: Path, log: dict, kind: str) -> dict:
    lib = library(ca, root, log)
    hist = history(log)
    for topic in _next(tb.SERIES[kind], "id", hist, kind):
        try:
            pics = pick_pictures(lib, [it["rooms"] for it in topic["items"]], hist)
        except FormatUnavailable:
            continue
        images = [_entry(root, e["path"]) for e in pics]
        items = [{"image": i, "tag": it["tag"], "title": it["title"], "sub": it["sub"], "count": it["count"]}
                 for i, it in enumerate(topic["items"])]
        title, sub = topic["ask"]
        fr = {"kind": kind, "key": topic["id"], "images": images,
              "hook": {"eyebrow": tb.SERIES_EYEBROW[kind], "title": topic["title"], "sub": topic["sub"],
                       "images": [0, 1, 2]},
              "items": items, "ask": {"title": title, "sub": sub, "image": len(images) - 1}}
        say = [topic["say"]] + [it["say"] for it in topic["items"]] + [topic["ask_say"]]
        lines = [f"{it['tag']}: {it['title']}. {it['sub']}" for it in topic["items"]]
        tail = (topic.get("note", "") + "\n\n" if topic.get("note") else "") + f"{title} {sub} 👇"
        caption = _caption(ca, f"{topic['title']} {topic['sub']} 👇", lines, tail,
                           tags=("DesignInfra", "DelhiNCRInteriors", "InteriorTips",
                                 "HomeInteriors" if kind == "psychology" else "HomeRenovation"))
        return {"format_reel": fr, "say": say, "caption": caption}
    raise FormatUnavailable("FORMAT_NO_TOPIC_WITH_PICTURES")


# ---------- before / after ----------
BEFORE_QA = {"type": "object", "properties": {
    "same_room_and_camera": {"type": "boolean"}, "plain_undesigned_room": {"type": "boolean"},
    "photorealistic": {"type": "boolean"}, "people_present": {"type": "boolean"}, "text_or_logos": {"type": "boolean"}},
    "required": ["same_room_and_camera", "plain_undesigned_room", "photorealistic", "people_present", "text_or_logos"]}


def make_before_after(ca, root: Path, studio, kit: str, img: Image.Image, room: str, label: str, style: str,
                      brief: dict, tiles: list, attempts: int = 2, save_dir: str | None = None,
                      after_rel: str | None = None) -> dict:
    import drawing
    furniture = BEFORE_FURNITURE.get(label, "a few basic old pieces of furniture")
    prompt = (f"Edit of the reference photo: show this exact {room} BEFORE any interior design work, as a plain, "
              "ordinary Indian apartment room. Keep the same camera position, angle and lens, the same room shape, the "
              "same windows and doors in the same places and the same floor area. Remove the false ceiling, cove "
              "lights, feature wall, panels, decor, rugs and designer furniture. Instead: plain off-white painted "
              "walls with slight marks, a flat white ceiling with one simple white tube light, plain beige vitrified "
              f"floor tiles, {furniture}, thin plain curtains. Daylight, realistic photo, no people, no text.")
    notes = []
    for _ in range(attempts):
        before = Image.open(io.BytesIO(studio.view(prompt, drawing.reference_jpeg(img)))).convert("RGB")
        if len(ca.ocr_words(before)) >= 2:
            notes.append("TEXT_IN_IMAGE")
            continue
        qa = ca.parse_json(studio.vision(
            f"Image 1 is a designed {room}. Image 2 should show the same {room} before the interior work. Answer "
            "with JSON: same_room_and_camera (true if image 2 has the same room shape, the same windows and doors "
            "in the same places and the same camera view as image 1), plain_undesigned_room (true if image 2 looks "
            "like a plain ordinary room without false ceiling, feature wall or designer decor), photorealistic, "
            "people_present, text_or_logos. Reply with one JSON object only.",
            [ca.jpeg(img, 85, 768), ca.jpeg(before, 85, 768)], BEFORE_QA))
        if (qa.get("same_room_and_camera") is True and qa.get("plain_undesigned_room") is True
                and qa.get("photorealistic") is True and qa.get("people_present") is False
                and qa.get("text_or_logos") is False):
            break
        notes.append("BEFORE_REJECTED:" + ",".join(
            [k for k in ("same_room_and_camera", "plain_undesigned_room", "photorealistic") if qa.get(k) is not True]
            + [k for k in ("people_present", "text_or_logos") if qa.get(k) is not False]))
    else:
        raise FormatUnavailable("FORMAT_BEFORE_REJECTED:" + "|".join(notes)[:160])
    rel = f"{save_dir or ca.CONCEPTS}/{kit}-before.jpg"
    before.save(root / rel, "JPEG", quality=92, subsampling=0)
    title = brief.get("title", "") if PLAIN.fullmatch(brief.get("title", "") or "") else f"{style} {label}"
    mats = " + ".join(t["name"] for t in tiles[:3] if PLAIN.fullmatch(t.get("name", ""))) or "Design concept"
    fr = {"kind": "before_after", "key": label, "images": [_entry(root, rel), _entry(root, after_rel or f"{ca.CONCEPTS}/{kit}.jpg")],
          "before_image": 0, "after_image": 1, "before_tag": "SAADHA KAMRA", "after_tag": "DESIGN CONCEPT",
          "hook": {"eyebrow": "Before / after", "title": "Is saadhe kamre ko kya bana sakte hain?",
                   "sub": "Dekho design ke baad"},
          "after": {"title": title, "sub": mats},
          "ask": {"title": "Aapka kaunsa kamra badalna hai?", "sub": "Comment mein batao"}}
    say = ["इस सादे कमरे को क्या बना सकते हैं? देखो।", f"ये है हमारा design concept: {title}।",
           "आपका कौन सा कमरा बदलना है? Comment में बताओ।"]
    caption = _caption(ca, f"Saadhe kamre se {title} tak ✨",
                       [f"Pehle: ek saadha {ROOM_WORD.get(label, 'kamra')}.", f"Baad mein: design concept, {mats}."],
                       "Aapka kaunsa kamra badalna hai? Comment mein batao 👇",
                       tags=("DesignInfra", "DelhiNCRInteriors", "BeforeAndAfter", "InteriorDesign"))
    return {"format_reel": fr, "say": say, "caption": caption}


# ---------- styles of the world ----------
STOCK_QA = {"type": "object", "properties": {
    "home_room": {"type": "boolean"}, "people_present": {"type": "boolean"}, "religious_place_or_art": {"type": "boolean"},
    "text_or_logos": {"type": "boolean"}, "photorealistic": {"type": "boolean"}, "shows_style": {"type": "boolean"},
    "quality": {"type": "integer"}, "features_seen": {"type": "array", "items": {"type": "integer"}}},
    "required": ["home_room", "people_present", "religious_place_or_art", "text_or_logos", "photorealistic",
                 "shows_style", "quality", "features_seen"]}
STOCK_LOOKS = 12                                   # stock photos judged (vision calls) per world style reel, at most
ORD_HI = ("पहली पहचान", "दूसरी", "तीसरी")


def _stock_seen(ca, studio, im: Image.Image, ws: dict) -> set[int] | None:
    """None when the photo must not be shown: not a room of a home in that style, anybody in it (even reflected),
    anything religious, text. Otherwise the style's signature features (0-based) clearly visible in it, so each
    frame only says what its photo shows. 29 Dec 2026: a palace mirror with the photographer reflected in it and a
    church altar got through a looser check, and "Arch" was said over a photo without an arch."""
    if len(ca.ocr_words(im)) >= 2:
        return None
    sig = ws["signature"]
    marks = ", ".join(t.lower() for t, _, _ in sig)
    feats = "; ".join(f"{i + 1}. {t}: {sub}" for i, (t, sub, _) in enumerate(sig))
    qa = ca.parse_json(studio.vision(
        f"Judge this photo for an interior design studio's reel about {ws['name']} style for homes. Return JSON: "
        "home_room (true only if it shows a room of a home or apartment: living room, bedroom, dining, kitchen, "
        "bathroom; false for a museum, palace hall, church, temple, hotel lobby, shop, restaurant or office), "
        "people_present (true if any real person or part of one is visible anywhere, including a person reflected "
        "in a mirror, glass or window, such as the photographer; look closely at every mirror), "
        "religious_place_or_art (true if it shows a church, temple, mosque, altar, tomb, crucifix, idol or other "
        "religious art), text_or_logos (any letters, signage, plaque or watermark), photorealistic, shows_style "
        f"(true if it clearly shows {ws['name']} style, e.g. {marks}), quality (0-10, be strict), features_seen "
        f"(the numbers of these {ws['name']} features that are clearly and unmistakably visible in the photo, [] if "
        f"none: {feats}). Reply with one JSON object only.", [ca.jpeg(im, 88, 1280)], STOCK_QA))
    ok = (qa.get("home_room") is True and qa.get("people_present") is False
          and qa.get("religious_place_or_art") is False and qa.get("text_or_logos") is False
          and qa.get("photorealistic") is True and qa.get("shows_style") is True
          and isinstance(qa.get("quality"), int) and qa["quality"] >= 7)
    if not ok:
        return None
    return {n - 1 for n in qa.get("features_seen") or [] if isinstance(n, int) and 1 <= n <= len(sig)}


def _style_ok(ca, studio, im: Image.Image, ws: dict) -> bool:
    return _stock_seen(ca, studio, im, ws) is not None


def make_world_style(ca, root: Path, studio, kit: str, log: dict, pexels=None, max_looks: int = 8,
                     save_dir: str | None = None) -> dict:
    import drawing
    lib = [e for e in library(ca, root, log) if not e.get("side")]
    hist = history(log)
    used_photos = {pid for h in hist for pid in h.get("stock_ids", [])}
    pexels = pexels or stock.Pexels()
    budget = STOCK_LOOKS
    for ws in _next(tb.WORLD_STYLES, "id", hist, "world_style"):
        base = next((e for room in ws["room"] for e in lib if e["label"] == room), None)
        if base is None:
            continue
        try:
            photos = stock.candidates(pexels.search(ws["query"]), used_photos)
        except stock.StockError as e:
            raise FormatUnavailable(str(e)) from None
        sig = ws["signature"]
        looked = []                                 # (photo, image, features seen in it)
        for p in photos[:max_looks]:
            if budget <= 0:
                break
            try:
                im = stock.to_image(pexels.download(p))
            except stock.StockError:
                continue
            budget -= 1
            seen = _stock_seen(ca, studio, im, ws)
            if seen:
                looked.append((p, im, seen))
            if len(looked) >= 3 and set().union(*(f for _, _, f in looked)) == set(range(len(sig))):
                break
        # each feature gets a photo that shows it, a different photo where there is one; a feature no photo shows
        # is left out of the reel
        pick, uses = {}, {}
        for f in range(len(sig)):
            opts = [k for k, (_, _, fs) in enumerate(looked) if f in fs]
            if opts:
                pick[f] = min(opts, key=lambda k: (uses.get(k, 0), k))
                uses[pick[f]] = uses.get(pick[f], 0) + 1
        order = sorted(set(pick.values()), key=lambda k: min(f for f, v in pick.items() if v == k))
        if len(pick) < 2 or len(order) < 2:
            if budget <= 0:
                break
            continue
        chosen = [(looked[k][0], looked[k][1]) for k in order]
        at = {k: i for i, k in enumerate(order)}
        feats = sorted(pick)
        room = next(r for r, lb in ca.ROOMS if lb == base["label"])
        ref = Image.open(root / base["path"]).convert("RGB")
        prompt = (f"Edit of the reference photo: redesign this exact {room} of a Delhi NCR apartment in "
                  f"{ws['restyle']}. Keep the same camera angle, the same room shape and the same windows. Award-"
                  "winning interior design magazine photograph, photorealistic, premium, realistic proportions. "
                  "No people, no text, no logos.")
        concept = None
        for _ in range(2):
            out = Image.open(io.BytesIO(studio.view(prompt, drawing.reference_jpeg(ref)))).convert("RGB")
            if ca.qa_image(studio, out, room)["ok"] and _style_ok(ca, studio, out, ws):
                concept = out
                break
        if concept is None:
            raise FormatUnavailable(f"FORMAT_RESTYLE_REJECTED:{ws['id']}")
        images = []
        for i, (p, im) in enumerate(chosen, 1):
            rel = f"{save_dir or ca.CONCEPTS}/{kit}-stock{i}.jpg"
            im.save(root / rel, "JPEG", quality=90)
            images.append(_entry(root, rel, stock.credit_line(p)))
        rel = f"{save_dir or ca.CONCEPTS}/{kit}-world.jpg"
        concept.save(root / rel, "JPEG", quality=92, subsampling=0)
        images.append(_entry(root, rel))
        c = len(images) - 1
        items = [{"image": at[pick[f]], "tag": f"Pehchaan {n + 1}", "title": sig[f][0], "sub": sig[f][1]}
                 for n, f in enumerate(feats)]
        items.append({"image": c, "tag": "Indian ghar mein", "title": "Humara concept", "sub": ws["indian"],
                      "count": False})
        fr = {"kind": "world_style", "key": ws["id"], "images": images,
              "hook": {"eyebrow": "Duniya ke styles", "title": f"{ws['name']} style ka raaz",
                       "sub": "Aur Indian ghar mein kaise laayein", "images": [0, 1 % len(chosen), c]},
              "items": items, "ask": {"title": "Aapke ghar mein kaunsa style?", "sub": "Comment mein batao", "image": c},
              "stock_ids": [p["id"] for p, _ in chosen]}
        say = ([f"{ws['name']} style का राज़, और Indian घर में इसे कैसे लाएँ।"]
               + [f"{ORD_HI[n]}: {sig[f][2].split(':', 1)[1].strip()}" for n, f in enumerate(feats)]
               + [ws["indian_say"], "आपके घर में कौन सा style है? Comment में बताओ।"])
        names = sorted({stock.credit_name(p) or "Pexels photographers" for p, _ in chosen})
        caption = _caption(ca, f"{ws['name']} style ka raaz, aur Indian ghar mein kaise laayein ✨",
                           [f"{n + 1}. {sig[f][0]}: {sig[f][1]}" for n, f in enumerate(feats)]
                           + [f"Indian ghar mein: {ws['indian']}"],
                           f"Photos: {', '.join(names)} on Pexels (pexels.com). Last picture: our design concept.\n\n"
                           "Aapke ghar mein kaunsa style? Comment mein batao 👇",
                           tags=("DesignInfra", "DelhiNCRInteriors", f"{ws['name'].replace(' ', '')}Style", "InteriorDesign"))
        return {"format_reel": fr, "say": say, "caption": caption}
    raise FormatUnavailable("FORMAT_NO_WORLD_STYLE_TODAY")


# ---------- one entry point ----------
def make(ca, kind: str, root: Path, studio, kit: str, log: dict, img=None, room=None, label=None, style=None,
         brief=None, tiles=None, pexels=None, save_dir=None, after_rel=None) -> dict:
    if kind == "options":
        made = make_options(ca, root, log)
    elif kind in ("psychology", "contractor"):
        made = make_topic(ca, root, log, kind)
    elif kind == "before_after":
        made = make_before_after(ca, root, studio, kit, img, room, label, style, brief or {}, tiles or [],
                                 save_dir=save_dir, after_rel=after_rel)
    elif kind == "world_style":
        made = make_world_style(ca, root, studio, kit, log, pexels, save_dir=save_dir)
    else:
        raise FormatUnavailable(f"FORMAT_UNKNOWN:{kind}")
    check_text(made["format_reel"])
    return made


def check_text(fr: dict) -> None:
    """Text drawn on the reel must be plain Latin (Inter has no Devanagari; OCR reads it back)."""
    texts = [fr["hook"]["title"], fr["hook"]["sub"], fr["ask"]["title"], fr["ask"]["sub"]]
    for it in fr.get("items", []):
        texts += [it["title"], it["sub"], it.get("tag", "")]
    if fr["kind"] == "before_after":
        texts += [fr["after"]["title"], fr["after"]["sub"]]
    bad = [t for t in texts if t and not PLAIN.fullmatch(t)]
    if bad:
        raise FormatUnavailable("FORMAT_TEXT_NOT_PLAIN:" + bad[0][:40])


def apply(spec: dict, made: dict, voice: dict | None = None) -> dict:
    """The kit's reel becomes the format reel; the carousel stays as it is."""
    fr = {k: v for k, v in made["format_reel"].items() if k not in ("key", "stock_ids")}
    fr["say"] = list(made["say"])          # kept, so the voice can be added later (backfill_voice)
    spec = dict(spec, reel_style=made["format_reel"]["kind"], format_reel=fr, reel_caption=made["caption"])
    spec.pop("voice", None)
    if voice:
        spec["voice"] = voice
    return spec


def say_for(fr: dict) -> list[str] | None:
    """The spoken lines of a format reel: stored with it, or (kits made before they were stored) rebuilt from
    the topic bank. None when they cannot be rebuilt."""
    if fr.get("say"):
        return list(fr["say"])
    kind = fr.get("kind")
    if kind == "options":
        m = re.fullmatch(r"Aapka (.+) kaunsa\?", fr["hook"]["title"])
        return options_say(m.group(1), [it["title"] for it in fr["items"]]) if m else None
    if kind in tb.SERIES:
        topic = next((t for t in tb.SERIES[kind] if t["title"] == fr["hook"]["title"]), None)
        if topic and [it["title"] for it in topic["items"]] == [it["title"] for it in fr["items"]]:
            return [topic["say"]] + [it["say"] for it in topic["items"]] + [topic["ask_say"]]
    return None


def record(made: dict) -> dict:
    """What the concept log keeps about the reel (format history: topics, pictures and photos used)."""
    fr = made["format_reel"]
    out = {"kind": fr["kind"], "key": fr["key"], "images": [i["path"] for i in fr["images"]]}
    if fr.get("stock_ids"):
        out["stock_ids"] = fr["stock_ids"]
    return out


__all__ = ["make", "apply", "record", "FormatUnavailable", "library", "history", "rf"]
