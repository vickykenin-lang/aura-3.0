import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import build_kit  # noqa: E402
import content_agent as ca  # noqa: E402
import review_kit  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

IST = ca.IST
BRIEF = {"title": "Calm Japandi living", "subtitle": "Oak, linen and soft light for a restful family room",
         "scene": "A Japandi living room with a low oak sofa, linen cushions, a round jute rug, a slatted oak TV wall, "
                  "paper pendant light, large window with sheer curtains, warm beige walls and a few ceramic vases.",
         "fix_title": "Clutter-free living room", "problem": "Living room mein saman bikhra rehta hai aur jagah choti lagti hai",
         "solutions": ["Closed oak storage hides daily clutter", "Low furniture keeps sightlines open",
                       "One rug zones the seating clearly"],
         "reel_line": "Oak · linen · jute", "caption_body": "Japandi look: natural oak, linen aur soft light. Tip: "
         "TV wall mein closed storage rakhein taaki living room hamesha neat dikhe.",
         "hashtags": ["JapandiInterior", "LivingRoomDesign", "bad tag!"]}


HOOK = {"hook": "Living room chhota lagta hai?", "tips": [
    {"text": "TV wall par oak slats lagao", "say": "TV wall par oak slats lagao, wall unchi aur warm lagti hai."},
    {"text": "Ek bada jute rug bichhao", "say": "Ek bada jute rug bichhao, seating ek zone mein aa jaati hai."},
    {"text": "Closed storage mein saman rakho", "say": "Closed storage mein saman rakho, room hamesha neat dikhega."}]}


class FakePolly:
    """Stand-in for boto3's Polly client: a tone of about 0.2 s per word, as MP3 at 24 kHz."""
    def __init__(self, error=None):
        self.error, self.calls = error, []

    def synthesize_speech(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise RuntimeError(self.error)
        import subprocess
        secs = max(0.6, 0.2 * len(kw["Text"].split()))
        mp3 = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={secs}",
                              "-ar", "24000", "-ac", "1", "-f", "mp3", "-"], capture_output=True, check=True).stdout
        return {"AudioStream": io.BytesIO(mp3)}


def shuffled(img, k, n=4):
    """A stand-in for another side of the room: the render's tiles in another order (same palette,
    different layout)."""
    import random
    w, h = img.size
    tw, th = w // n, h // n
    tiles = [img.crop((c * tw, r * th, (c + 1) * tw, (r + 1) * th)) for r in range(n) for c in range(n)]
    random.Random(k).shuffle(tiles)
    out = Image.new("RGB", (tw * n, th * n))
    for i, t in enumerate(tiles):
        out.paste(t, ((i % n) * tw, (i // n) * th))
    return out.resize((w, h))


FINISHES = {"walls": "warm white matte paint", "floor": "light oak wide planks", "ceiling": "white cove false ceiling",
            "curtains": "white linen sheers", "wood": "light oak", "upholstery": "beige linen", "metal": "none",
            "lighting": "warm cove light"}


class FakeStudio:
    def __init__(self, brief=None, qa=None, image_fail=0, design_fail=0):
        self.brief, self.qa, self.calls = brief or BRIEF, qa, []
        self.view_prompts, self.copy_views, self.view_error = [], False, None
        self.other_floor = False
        self.design_fail = design_fail
        self.image_fail = image_fail
        src = Image.open(REPO_ROOT / "campaigns/r11/first-post.jpg").convert("RGB")
        buf = io.BytesIO()
        build_kit.cover(src, (1024, 1280)).save(buf, "JPEG", quality=92)
        self.img = buf.getvalue()

    def text(self, messages, schema=None, max_tokens=900, temperature=0.8):
        self.calls.append("text")
        if schema is ca.JUDGE_SCHEMA:
            self.calls.append("judge")
            problems = self.judge.pop(0) if getattr(self, "judge", None) else []
            return json.dumps({"ok": not problems, "problems": problems})
        if schema is ca.HOOK_SCHEMA:
            self.calls.append("hook")
            if "Edit this draft" in messages[-1]["content"] and getattr(self, "edited", None):
                return json.dumps(self.edited)
            if getattr(self, "hook", None):
                return json.dumps(self.hook)
            room = re.search(r"names the room as '([^']+)'", messages[-1]["content"]).group(1)
            return json.dumps(dict(HOOK, hook=f"{room.capitalize()} chhota lagta hai?"))
        return json.dumps(self.brief)

    def image(self, prompt, width=1024, height=1280, reference=None):
        self.calls.append("image")
        self.last_prompt = prompt
        return self.img

    def view(self, prompt, reference=None, width=1024, height=1280):
        if self.view_error:
            raise ca.AgentError(self.view_error)
        self.calls.append("view")
        self.view_prompts.append(prompt)
        src = Image.open(io.BytesIO(self.img)).convert("RGB")
        out = src if self.copy_views else shuffled(src, self.calls.count("view"))
        buf = io.BytesIO()
        out.resize((width, height)).save(buf, "JPEG", quality=92)
        return buf.getvalue()

    def drawing(self, prompt, reference, width=1024, height=1280):
        self.calls.append("drawing")
        page = Image.new("RGB", (width, height), "white")
        if not getattr(self, "blank_drawing", False):
            d = ImageDraw.Draw(page)
            for x in range(20, width, 40):
                d.line([(x, 0), (x, height)], fill="black", width=3)
        buf = io.BytesIO()
        page.save(buf, "JPEG", quality=92)
        return buf.getvalue()

    def vision(self, prompt, images, schema=None, max_tokens=500):
        self.calls.append("vision")
        if "Describe the finishes" in prompt:
            return json.dumps(FINISHES)
        if "should show another side of the same room" in prompt:
            return json.dumps({"same_design": True, "different_view": True, "same_floor": not self.other_floor,
                               "photorealistic": True, "distorted_or_broken_objects": False, "people_present": False,
                               "text_present": False})
        if "should be a line drawing" in prompt:
            return json.dumps({"clean_line_drawing": True, "same_room": True, "text_present": False})
        if "designer checklist" in prompt:
            n = len(re.findall(r"(?m)^\d+\. ", prompt))
            checks = [True] * n
            if self.design_fail > 0:
                self.design_fail -= 1
                checks[0] = False
            return json.dumps({"checks": checks})
        if "quality checker" in prompt:
            if self.image_fail > 0:
                self.image_fail -= 1
                return json.dumps({"photorealistic": True, "matches_room": True, "distorted_or_broken_objects": True,
                                   "people_present": False, "text_or_logos": False, "premium_designer_look": True,
                                   "quality": 8})
            return json.dumps(self.qa or {"photorealistic": True, "matches_room": True, "distorted_or_broken_objects": False,
                                          "people_present": False, "text_or_logos": False, "premium_designer_look": True,
                                          "quality": 8})
        if "close crop" in prompt:
            n = self.calls.count("vision")
            names = ["Fluted oak shutters", "Brass pendant light", "Jute area rug", "Linen sofa cushions",
                     "Marble side table", "Cane console doors", "Sheer linen drapes", "Terrazzo floor inlay"]
            return json.dumps({"clear_design_detail": True, "title": names[n % len(names)],
                               "why": "Adds warmth and keeps the room easy to maintain every day."})
        mats = ["Linen fabric", "Oak wood", "Matte plaster", "Jute", "Sheer curtain", "Marble"]
        return json.dumps({"swatches": [{"letter": "ABCDEF"[i], "material": m, "use": "Wall", "confident": True}
                                        for i, m in enumerate(mats)]})


def ca_views():
    import views
    return views


class ContentAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        rel = "governance/publishing_target.json"
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / rel, self.root / rel)
        ca.save(self.root / ca.SCHEDULE, {"items": [   # fixed fixture, independent of the live schedule
            {"id": "p001-carousel", "kit": "p001-warm-modern-luxury", "format": "carousel", "at": "2026-11-22T19:00:00+05:30"},
            {"id": "p001-reel", "kit": "p001-warm-modern-luxury", "format": "reel", "at": "2026-11-24T19:00:00+05:30"}]})

    def tearDown(self):
        self.tmp.cleanup()

    def sched(self):
        return json.loads((self.root / ca.SCHEDULE).read_text(encoding="utf-8"))["items"]

    def test_c1_missing_days_respects_taken_slots(self):
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        days = ca.missing_days(json.loads((self.root / ca.SCHEDULE).read_text()), now)
        self.assertEqual([(str(d), s) for d, s in days],
                         [("2026-11-23", ["pm"]), ("2026-11-24", ["am"]), ("2026-11-25", ["am", "pm"])])

    def test_c2_full_concept_builds_and_passes_review(self):
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        out = ca.run(self.root, FakeStudio(), now, ca.render_check)
        self.assertEqual(out["created"], ["auto-20261123"])
        spec_path = self.root / ca.SPECS / "auto-20261123.json"
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        self.assertEqual(spec["template"], "auto_v1")
        self.assertIn("+91 82879 00789", spec["caption"])
        self.assertIn("Design concept for inspiration.", spec["caption"])
        self.assertNotIn("AI-generated", spec["caption"] + spec["reel_caption"] + spec["brand"]["disclosure"])
        self.assertIn("#JapandiInterior", spec["caption"])
        tags = spec["caption"].rsplit("\n\n", 1)[1].split()
        self.assertTrue(all(__import__("re").fullmatch(r"#[A-Za-z0-9]+", x) for x in tags), tags)
        self.assertLessEqual(len(tags), 7)
        self.assertEqual(sum(p["pct"] for p in spec["materials"]["split"]), 100)
        self.assertEqual(len(spec["details"]["items"]), 3)
        # today only the 19:00 slot is free -> a lone carousel
        items = [i for i in self.sched() if i["kit"] == "auto-20261123"]
        self.assertEqual([(i["format"], i["at"]) for i in items], [("carousel", "2026-11-23T19:00:00+05:30")])
        out_dir = Path(self.tmp.name) / "kit"
        build_kit.build(self.root, spec_path, out_dir, with_reel=False)
        r = review_kit.review(out_dir, spec_path)
        self.assertEqual(r["deterministic_issues"], [], r["ocr"])
        self.assertEqual(r["verdict"], "READY_CODE_CHECKED")

    def test_c3_two_slots_reel_morning_carousel_evening(self):
        now = datetime(2026, 11, 25, 3, 0, tzinfo=IST)
        ca.run(self.root, FakeStudio(), now, ca.render_check)
        items = [(i["format"], i["at"]) for i in self.sched() if i["kit"] == "auto-20261125"]
        self.assertEqual(items, [("reel", "2026-11-25T07:00:00+05:30"), ("carousel", "2026-11-25T19:00:00+05:30")])
        self.assertEqual(ca.run(self.root, FakeStudio(), now, ca.render_check)["created"], ["auto-20261126"])

    def test_c4_bad_brief_retried_then_logged(self):
        bad = dict(BRIEF, problem="Sirf ₹2 lakh mein poora living room! " * 2)
        st = FakeStudio(brief=bad)
        out = ca.run(self.root, st, datetime(2026, 11, 23, 10, 30, tzinfo=IST), ca.render_check)
        self.assertEqual(out["created"], [])
        self.assertIn("BRIEF_INVALID", out["last_event"]["error"])
        self.assertEqual(st.calls.count("text"), 3)
        self.assertEqual([i for i in self.sched() if i["kit"].startswith("auto")], [])

    def test_c5_image_rejected_then_accepted(self):
        st = FakeStudio(image_fail=2)
        out = ca.run(self.root, st, datetime(2026, 11, 23, 10, 30, tzinfo=IST), ca.render_check)
        self.assertEqual(out["created"], ["auto-20261123"])
        self.assertEqual(st.calls.count("image"), 3)
        log = json.loads((self.root / ca.LOG).read_text())
        self.assertEqual([a["ok"] for a in log["concepts"]["auto-20261123"]["image_attempts"]], [False, False, True])

    def test_c6_image_rejected_three_times_writes_nothing(self):
        st = FakeStudio(image_fail=3)
        out = ca.run(self.root, st, datetime(2026, 11, 23, 10, 30, tzinfo=IST), ca.render_check)
        self.assertEqual(out["created"], [])
        self.assertIn("IMAGE_REJECTED", out["last_event"]["error"])
        self.assertFalse((self.root / ca.SPECS / "auto-20261123.json").exists())

    def test_c6b_draft_reused_after_late_failure(self):
        class Flaky(FakeStudio):
            def __init__(self):
                super().__init__()
                self.crop_calls = 0

            def vision(self, prompt, images, schema=None, max_tokens=500):
                if "close crop" in prompt:
                    self.crop_calls += 1
                    if self.crop_calls <= 6:          # first run: no usable detail at all
                        return '{"clear_design_detail": \t\t\n'
                return super().vision(prompt, images, schema, max_tokens)
        st = Flaky()
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        out = ca.run(self.root, st, now, ca.render_check)
        self.assertIn("DETAILS_NOT_ENOUGH", out["last_event"]["error"])
        self.assertTrue((self.root / ca.DRAFTS / "auto-20261123.json").exists())
        self.assertTrue((self.root / ca.CONCEPTS / "auto-20261123.jpg").exists())
        out = ca.run(self.root, st, now, ca.render_check)
        self.assertEqual(out["created"], ["auto-20261123"])
        self.assertEqual((st.calls.count("text"), st.calls.count("image")), (1, 1))   # brief + image reused
        self.assertFalse((self.root / ca.DRAFTS / "auto-20261123.json").exists())

    def test_c6c_plain_room_rejected(self):
        plain = {"photorealistic": True, "matches_room": True, "distorted_or_broken_objects": False,
                 "people_present": False, "text_or_logos": False, "premium_designer_look": False, "quality": 9}
        out = ca.run(self.root, FakeStudio(qa=plain), datetime(2026, 11, 23, 10, 30, tzinfo=IST), ca.render_check)
        self.assertIn("IMAGE_REJECTED", out["last_event"]["error"])

    def test_c6e_design_checklist_gate(self):
        st = FakeStudio(design_fail=3)
        out = ca.run(self.root, st, datetime(2026, 11, 23, 10, 30, tzinfo=IST), ca.render_check)
        self.assertIn("IMAGE_REJECTED", out["last_event"]["error"])
        log = json.loads((self.root / ca.LOG).read_text())
        self.assertTrue(all(e.get("result") != "created" for e in log["events"]))
        st = FakeStudio(design_fail=1)
        out = ca.run(self.root, st, datetime(2026, 11, 23, 10, 30, tzinfo=IST), ca.render_check)
        self.assertEqual(out["created"], ["auto-20261123"])
        attempts = json.loads((self.root / ca.LOG).read_text())["concepts"]["auto-20261123"]["image_attempts"]
        self.assertTrue(attempts[0]["why"].startswith("DESIGN_RULES_FAILED:Shows "))
        self.assertTrue(attempts[1]["ok"])

    def test_c6f_every_room_has_rules(self):
        self.assertEqual(set(ca.DESIGN_RULES), {label for _, label in ca.ROOMS})
        kids = ca.checklist("Kids room")
        self.assertIn("Shows a bed for the child (single, bunk or day bed)", kids)
        self.assertIn("Does NOT show a crystal or glass chandelier", kids)

    def test_c6g_gap_filled_with_unposted_format(self):
        sched = json.loads((self.root / ca.SCHEDULE).read_text())
        sched["items"].append({"id": "20261124-am-carousel", "kit": "auto-20261124", "format": "carousel",
                               "at": "2026-11-24T07:00:00+05:30"})
        ca.save(self.root / ca.SCHEDULE, sched)
        ca.save(self.root / ca.SPECS / "auto-20261124.json", {"kit_id": "r11-kit-auto-20261124"})
        quota = FakeStudio()
        quota.text = lambda *a, **k: (_ for _ in ()).throw(ca.AgentError("STUDIO_502:ai_error:4006 quota"))
        # 19:00 slot is 11 h away: too early to fill, the agent keeps trying for a new concept
        out = ca.run(self.root, quota, datetime(2026, 11, 25, 8, 0, tzinfo=IST), ca.render_check)
        self.assertEqual(out["filled"], [])
        # 5 h before the slot and still no concept: the unposted reel of 24 Nov fills it
        out = ca.run(self.root, quota, datetime(2026, 11, 25, 14, 0, tzinfo=IST), ca.render_check)
        self.assertEqual(out["filled"], ["20261125-pm-reel-filler"])
        item = [i for i in self.sched() if i["id"] == "20261125-pm-reel-filler"][0]
        self.assertEqual((item["kit"], item["format"], item["at"]), ("auto-20261124", "reel", "2026-11-25T19:00:00+05:30"))
        # nothing left to reuse from that kit: next gap stays empty rather than repeating a post
        out = ca.run(self.root, quota, datetime(2026, 11, 26, 2, 0, tzinfo=IST), ca.render_check)
        self.assertEqual(out["filled"], [])

    def test_c6h_theme_drives_prompt_checklist_and_eyebrow(self):
        st = FakeStudio()
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        dna = ca.dna_for(now.date())
        label, style = dna["label"], dna["style"]
        ca.run(self.root, st, now, ca.render_check)
        self.assertIn(ca.STYLE_GUIDE[style], st.last_prompt)
        self.assertNotIn("warm cove lighting", st.last_prompt)
        self.assertTrue(st.last_prompt.index(ca.DESIGN_RULES[label]["must"][0]) < st.last_prompt.index("Style:"))
        spec = json.loads((self.root / ca.SPECS / "auto-20261123.json").read_text())
        self.assertEqual(spec["hero"]["eyebrow"], f"{style.upper()} · {label.upper()}")
        self.assertTrue(ca.checklist(label, style)[-1].startswith(f"Clearly looks {style} in style"))
        self.assertLessEqual({"Vibrant", "Modern luxury", "Contemporary", "Minimalist", "High-end",
                              "Heritage classic", "Warm modern"}, set(ca.STYLES))   # the founder's themes stay
        self.assertEqual(set(ca.PALETTES), set(ca.STYLES))

    def test_c6i_formats_rotate(self):
        from datetime import date
        days = [date(2026, 12, 1) + timedelta(days=k) for k in range(6)]
        seen = {ca.formats_for(d) for d in days}
        self.assertEqual(seen, {("hero", "room_360"), ("hero", "detail_tour"), ("hero", "pan")})   # drawing formats off
        # the 360 reel every other day, the classic reels in between
        self.assertTrue(all((ca.formats_for(a)[1] == "room_360") != (ca.formats_for(b)[1] == "room_360")
                            for a, b in zip(days, days[1:])))
        with mock.patch.object(ca, "DRAWING_FORMATS", True):
            seen = {ca.formats_for(d) for d in days}
        self.assertEqual({c for c, _ in seen}, {"split", "hero"})
        self.assertEqual({r for _, r in seen}, {"sketch_reveal", "detail_tour", "pan"})
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        ca.run(self.root, FakeStudio(), now, ca.render_check)
        spec = json.loads((self.root / ca.SPECS / "auto-20261123.json").read_text())
        self.assertEqual((spec["cover"], spec["reel_style"]), ca.formats_for(now.date()))

    def test_c6j_balcony_is_outdoors(self):
        st = FakeStudio()
        ca.make_image(st, "balcony sit-out", "Modern luxury", "A sit-out.", "Balcony")
        p = st.last_prompt
        self.assertIn(ca.ROOM_SETTING["Balcony"], p)
        self.assertNotIn("false ceiling", p)
        self.assertLess(p.index("outdoor seating"), p.index("Style:"))
        ca.make_image(st, "living room", "Modern luxury", "A lounge.", "Living room")
        self.assertIn("in a modern Delhi NCR apartment", st.last_prompt)
        self.assertIn("Designer false ceiling with cove lighting", st.last_prompt)

    def test_c6k_drawing_formats_use_ai_drawing_or_fall_back(self):
        from datetime import date
        day = next(date(2026, 11, 23) + timedelta(days=k) for k in range(6)
                   if ca.REEL_ORDER[((date(2026, 11, 23) + timedelta(days=k)) - date(2026, 1, 1)).days % 3] == "sketch_reveal")
        now = datetime.combine(day, datetime.min.time(), IST).replace(hour=1)
        kit = f"auto-{day:%Y%m%d}"
        with mock.patch.object(ca, "DRAWING_FORMATS", True):
            st = FakeStudio()
            ca.run(self.root, st, now, ca.render_check)
            spec = json.loads((self.root / ca.SPECS / f"{kit}.json").read_text())
            self.assertEqual(spec["reel_style"], "sketch_reveal")
            self.assertEqual(spec["drawing"]["path"], f"{ca.CONCEPTS}/{kit}-drawing.jpg")
            self.assertTrue((self.root / spec["drawing"]["path"]).exists())
            self.assertIn("drawing", st.calls)
        # a blank drawing fails the checks: same day goes out in the classic formats, no drawing file
        self.setUp()
        with mock.patch.object(ca, "DRAWING_FORMATS", True):
            st = FakeStudio()
            st.blank_drawing = True
            ca.run(self.root, st, now, ca.render_check)
            spec = json.loads((self.root / ca.SPECS / f"{kit}.json").read_text())
            self.assertEqual((spec["cover"], spec["reel_style"]), ("hero", "detail_tour"))
            self.assertNotIn("drawing", spec)

    def test_c6m_room_360_day_gets_three_sides(self):
        now = datetime(2026, 11, 25, 3, 0, tzinfo=IST)      # 25 Nov: a 360 day, reel at 07:00
        self.assertEqual(ca.formats_for(now.date())[1], "room_360")
        st = FakeStudio()
        ca.run(self.root, st, now, ca.render_check)
        kit = "auto-20261125"
        spec_path = self.root / ca.SPECS / f"{kit}.json"
        spec = json.loads(spec_path.read_text())
        self.assertEqual(spec["reel_style"], "room_360")
        self.assertEqual([v["path"] for v in spec["views"]], [f"{ca.CONCEPTS}/{kit}-side{i}.jpg" for i in (1, 2, 3)])
        made = json.loads((self.root / ca.LOG).read_text())["concepts"][kit]["dna"]
        label, style = made["label"], made["style"]
        import views as vw
        self.assertEqual([v["side"] for v in spec["views"]],
                         [s.split(":")[0].removeprefix("the ") for s in vw.sides_for(label)])
        self.assertEqual(st.calls.count("view"), 3)
        self.assertTrue(all("light oak wide planks" in p and ca.STYLE_GUIDE[style] in p for p in st.view_prompts))
        # v2: the sides follow the render's palette and light (auto-20261213: evening render, sides drawn in
        # "natural light" failed the palette check)
        self.assertTrue(all(f"Colour palette: {made['palette']}" in p and f"lighting: {made['light']}" in p
                            and "natural light" not in p for p in st.view_prompts))
        self.assertEqual(json.loads((self.root / ca.LOG).read_text())["concepts"][kit]["views"], "made")
        out = Path(self.tmp.name) / "kit"
        build_kit.build(self.root, spec_path, out, with_reel=False)      # the sides load (hashes match)
        self.assertEqual(review_kit.review(out, spec_path)["deterministic_issues"], [])

    def test_c6n_sides_that_copy_the_render_fall_back_once(self):
        now = datetime(2026, 11, 25, 3, 0, tzinfo=IST)
        st = FakeStudio()
        st.copy_views = True                                  # the "other side" is the same photo: rejected
        ca.run(self.root, st, now, ca.render_check)
        kit = "auto-20261125"
        spec = json.loads((self.root / ca.SPECS / f"{kit}.json").read_text())
        self.assertEqual(spec["reel_style"], "detail_tour")
        self.assertNotIn("views", spec)
        self.assertEqual(st.calls.count("view"), ca_views().ATTEMPTS)   # gave up on the first side
        self.assertFalse(list((self.root / ca.CONCEPTS).glob(f"{kit}-side*")))
        log = json.loads((self.root / ca.LOG).read_text())
        self.assertEqual((log["concepts"][kit]["views"], log["views_tried"]), ("failed", [kit]))
        self.assertEqual(len(log["concepts"][kit]["views_issues"]), ca_views().ATTEMPTS)   # why, for each try
        self.assertIn("VIEW_SAME_LAYOUT_AS_RENDER", log["concepts"][kit]["views_issues"][0])
        st2 = FakeStudio()                                    # a failed kit is not tried again
        ca.run(self.root, st2, now, ca.render_check)
        self.assertEqual(st2.calls.count("view"), 0)

    def test_c6q_side_with_another_floor_is_rejected(self):
        # auto-20261213 (12 Dec): the sides passed every check with a wood floor under a terracotta render
        now = datetime(2026, 11, 25, 3, 0, tzinfo=IST)
        st = FakeStudio()
        st.other_floor = True
        ca.run(self.root, st, now, ca.render_check)
        kit = "auto-20261125"
        spec = json.loads((self.root / ca.SPECS / f"{kit}.json").read_text())
        self.assertEqual(spec["reel_style"], "detail_tour")
        self.assertNotIn("views", spec)
        issues = json.loads((self.root / ca.LOG).read_text())["concepts"][kit]["views_issues"]
        self.assertTrue(issues and all("VISION_SAME_FLOOR" in i for i in issues), issues)

    def test_c6o_sides_added_later_after_quota(self):
        now = datetime(2026, 11, 25, 3, 0, tzinfo=IST)
        kit = "auto-20261125"
        spec_path = self.root / ca.SPECS / f"{kit}.json"
        st = FakeStudio()
        st.view_error = "STUDIO_429:daily_cap_reached"
        out = ca.run(self.root, st, now, ca.render_check)
        # the Worker says 2 edits left today: not even started (no finishes call, no half-made sides)
        low = FakeStudio()
        low.left = lambda kind: 2
        log = json.loads((self.root / ca.LOG).read_text())
        with self.assertRaisesRegex(ca.AgentError, "EDIT_CAP_LOW"):
            ca.backfill_views(self.root, low, now, {"concepts": log["concepts"]})
        self.assertEqual(low.calls, [])
        self.assertEqual(out["created"], [kit])
        self.assertEqual(json.loads(spec_path.read_text())["reel_style"], "detail_tour")
        log = json.loads((self.root / ca.LOG).read_text())
        self.assertEqual(log["concepts"][kit]["views"], "quota")
        self.assertNotIn(kit, log.get("views_tried", []))
        self.assertIn("daily_cap_reached", log["views_later"]["error"])
        # too close to the 07:00 reel, or already posted: left alone
        late = FakeStudio()
        self.assertIsNone(ca.backfill_views(self.root, late, datetime(2026, 11, 25, 6, 55, tzinfo=IST), {"concepts": log["concepts"]}))
        ca.save(self.root / "r11/design_kit/published.json",
                {"items": {"20261125-am-reel": {"status": "PUBLISHED"}}})
        self.assertIsNone(ca.backfill_views(self.root, late, now, {"concepts": log["concepts"]}))
        self.assertEqual(late.calls.count("view"), 0)
        (self.root / "r11/design_kit/published.json").unlink()
        # an earlier try's rejections (a retry after a fixed check) do not outlive the sides that pass
        log["concepts"][kit]["views_issues"] = ["the TV wall: VIEW_PALETTE_CHANGED:52"]
        ca.save(self.root / ca.LOG, log)
        # quota back: the next run gives the pending reel its sides
        st2 = FakeStudio()
        ca.run(self.root, st2, now, ca.render_check)
        spec = json.loads(spec_path.read_text())
        self.assertEqual((spec["reel_style"], len(spec["views"])), ("room_360", 3))
        self.assertEqual(json.loads((self.root / ca.LOG).read_text())["concepts"][kit]["views"], "made")
        self.assertNotIn("views_issues", json.loads((self.root / ca.LOG).read_text())["concepts"][kit])
        self.assertEqual(st2.calls.count("view"), 3)
        dna = json.loads((self.root / ca.LOG).read_text())["concepts"][kit]["dna"]   # backfill reads the logged DNA
        self.assertTrue(all(f"Colour palette: {dna['palette']}" in p and f"lighting: {dna['light']}" in p
                            for p in st2.view_prompts))
        log = json.loads((self.root / ca.LOG).read_text())
        self.assertIn({"at": "2026-11-24T21:30:00Z", "result": "views_added", "kit": kit}, log["events"])
        build_kit.build(self.root, spec_path, Path(self.tmp.name) / "kit", with_reel=False)

    def test_c6p_outward_side_compared_with_the_part_of_the_render_it_shows(self):
        import numpy as np
        import views as vw

        def bands(cols, across):
            a = np.zeros((640, 512, 3))
            for i, c in enumerate(cols):
                if across:
                    a[:, i * 512 // len(cols):(i + 1) * 512 // len(cols)] = c
                else:
                    a[i * 640 // len(cols):(i + 1) * 640 // len(cols)] = c
            return Image.fromarray(a.astype("uint8"))

        sky, city = (170, 200, 235), (140, 160, 175)
        render = bands([sky, city, (150, 100, 55), (225, 215, 195)], True)   # railing and city on the left
        out = bands([sky, city, sky, city], False)                           # the railing side: sky and city
        other = bands([(20, 120, 60), (30, 90, 50), (200, 200, 190)], False)  # another design
        pal = lambda issues: [i for i in issues if i.startswith("VIEW_PALETTE_CHANGED")]  # noqa: E731
        self.assertTrue(pal(vw.check_view(render, out)))
        self.assertEqual(pal(vw.check_view(render, out, True)), [])
        self.assertTrue(pal(vw.check_view(render, other, True)))
        balcony = vw.side_prompts("balcony sit-out", "Balcony", "Minimalist", ca.STYLE_GUIDE["Minimalist"], [],
                                  FINISHES["walls"], ca.ROOM_SETTING["Balcony"])
        self.assertEqual([vw.outward(p) for p in balcony], [True, False, False])
        for label in vw.SIDES:
            if label != "Balcony":
                self.assertFalse(any(vw.outward(p) for p in vw.side_prompts(
                    "room", label, "Minimalist", ca.STYLE_GUIDE["Minimalist"], [], FINISHES["walls"])), label)
        self.assertTrue(all("realistic natural light" in p and "Colour palette" not in p for p in balcony))  # v1
        # a feature room's sides do not repeat the feature (auto-20261213: a TV on all four sides)
        feature = {"Wardrobe": "wardrobe", "Pooja unit": "pooja", "TV wall": "tv", "Bar unit": "bar unit"}
        self.assertEqual(set(feature), set(vw.SIDE_ROOM))
        for room, label in ca.ROOMS:
            for p in vw.side_prompts(room, label, "Minimalist", ca.STYLE_GUIDE["Minimalist"], [], FINISHES["walls"]):
                if label in feature:
                    self.assertNotRegex(p.lower(), rf"\b{feature[label]}\b", label)
                else:
                    self.assertIn(f" {room} ", p, label)          # the other rooms keep their own name
        # every v2 side prompt keeps its no-text rule inside the Worker's 2000 characters, at the longest
        # finishes describe_finishes can return (60 characters each) and the four longest materials
        finishes = "; ".join(f"{k} " + "x" * 60 for k in vw.FINISHES)
        tiles = [{"name": m, "use": max(ca.USES, key=len)} for m in sorted(ca.MATERIALS, key=len)[-4:]]
        longest = max(len(p) for room, label in ca.ROOMS for style in ca.STYLES
                      for pal in ca.PALETTES[style] for light in ca.LIGHTS
                      for p in vw.side_prompts(room, label, style, ca.STYLE_GUIDE[style], tiles, finishes,
                                               ca.ROOM_SETTING.get(label), {"palette": pal, "light": light}))
        self.assertLessEqual(longest, ca.PROMPT_MAX)

    def test_c6l_rejected_topic_moves_to_another_room(self):
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        first = ca.dna_for(now.date())
        st = FakeStudio(design_fail=ca.MAX_IMAGE_ATTEMPTS)          # every image of the first room fails
        out = ca.run(self.root, st, now, ca.render_check)
        self.assertIn("IMAGE_REJECTED", out["last_event"]["error"])
        out = ca.run(self.root, FakeStudio(), now, ca.render_check)
        self.assertEqual(out["created"], ["auto-20261123"])
        log = json.loads((self.root / ca.LOG).read_text())
        made = log["concepts"]["auto-20261123"]
        self.assertEqual(made["dna"], ca.dna_for(now.date(), 1))
        self.assertNotEqual(made["room"], first["room"])

    def test_c7_brief_rules(self):
        self.assertEqual(ca.check_brief(BRIEF), [])
        for field, value in (("title", "x" * 27), ("caption_body", "Visit www.example.com"),
                             ("problem", "Only 50% cost"), ("solutions", ["a", "b"])):
            self.assertTrue(ca.check_brief(dict(BRIEF, **{field: value})), field)

    def test_c7b_near_duplicate_details_dropped(self):
        self.assertTrue(ca._same_detail("Fluted panel wardrobe", "Fluted wardrobe panels"))
        self.assertFalse(ca._same_detail("Ornate floral patterned rug", "Fluted panel wardrobe"))
        self.assertFalse(ca._same_detail("Cove light + backlit wall panel", "Walnut slats + long low console"))

    def test_c9_design_dna_varies_from_day_to_day(self):
        start, history = datetime(2026, 12, 13).date(), []
        for k in range(60):
            day = start + timedelta(days=k)
            dna = ca.dna_for(day, 0, history)
            self.assertEqual(dna, ca.dna_for(day, 0, list(history)))          # a retry redraws nothing
            for key, window in ca.DNA_WINDOW.items():
                recent = [h[key] for h in history[-window:]]
                if dna[key] is not None and key != "palette":
                    self.assertNotIn(dna[key], recent, (str(day), key))
            self.assertIn(dna["palette"], ca.PALETTES[dna["style"]])
            self.assertIn(dna["hero"], [h for h, unsuited in ca.HEROES if dna["label"] not in unsuited])
            self.assertEqual(dna["ceiling"] is None, dna["label"] in ca.ROOM_SETTING)
            history.append(dna)
        self.assertEqual({h["style"] for h in history}, set(ca.STYLES))
        self.assertEqual({h["camera"] for h in history}, set(ca.CAMERAS))
        self.assertGreater(len({h["palette"] for h in history}), 25)

    def test_c9b_dna_reaches_brief_and_prompt_within_the_worker_limit(self):
        st = FakeStudio()
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        ca.run(self.root, st, now, ca.render_check)
        dna = json.loads((self.root / ca.LOG).read_text())["concepts"]["auto-20261123"]["dna"]
        self.assertEqual(dna, ca.dna_for(now.date()))
        for part in ("palette", "hero", "camera", "light"):
            self.assertIn(dna[part], st.last_prompt, part)
        self.assertNotIn("Designer false ceiling with cove lighting", st.last_prompt)
        # the next day keeps away from today's choices (history read from the concept log)
        nxt = ca.dna_for(now.date() + timedelta(days=1), 0, ca.dna_history(self.root, "auto-20261124"))
        self.assertNotEqual((nxt["style"], nxt["camera"]), (dna["style"], dna["camera"]))
        self.assertNotEqual(nxt["style"], dna["style"])
        # a 700-character scene, every room and theme: the prompt fits the Worker's limit and keeps its rules
        scene = ("A long scene sentence with many furnishing words, " * 20)[:700]
        for _, label in ca.ROOMS:
            for style in ca.STYLES:
                d = dict(ca.dna_for(now.date(), 0), label=label, style=style, palette=ca.PALETTES[style][0],
                         ceiling=None if label in ca.ROOM_SETTING else ca.CEILINGS[-1])
                ca.make_image(st, "a fairly long room name here", style, scene, label, d)
                self.assertLessEqual(len(st.last_prompt), ca.PROMPT_MAX, (label, style))
                self.assertTrue(st.last_prompt.endswith("logos or watermarks."), (label, style))
                self.assertIn(ca.DESIGN_RULES[label]["avoid"][-1].removeprefix("a ").removeprefix("an "),
                              st.last_prompt)

    def test_c9c_samples_follow_the_coming_days_dna(self):
        import samples
        now = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        ca.run(self.root, FakeStudio(), now, ca.render_check)          # auto-20261123 is in the log
        sched_before = (self.root / ca.SCHEDULE).read_text()
        out = Path(self.tmp.name) / "samples"
        report = samples.samples(self.root, FakeStudio(), out, 2)
        self.assertEqual(list(report), ["2026-11-24", "2026-11-25"])
        made = json.loads((self.root / ca.LOG).read_text())["concepts"]["auto-20261123"]["dna"]
        first = ca.dna_for(datetime(2026, 11, 24).date(), 0, [made])
        self.assertEqual(report["2026-11-24"]["dna"], first)
        self.assertEqual(report["2026-11-25"]["dna"], ca.dna_for(datetime(2026, 11, 25).date(), 0, [made, first]))
        self.assertTrue(all((out / e["image"]).exists() for e in report.values()))
        self.assertEqual((self.root / ca.SCHEDULE).read_text(), sched_before)   # nothing scheduled

    # ---------- hook_tips reel (founder, 26 Dec 2026) ----------
    @mock.patch.object(ca, "HOOK_TIPS_ON", True)
    def test_c10a_hook_tips_alternate_with_360_from_28_dec(self):
        from datetime import date
        before = [ca.formats_for(date(2026, 12, 20) + timedelta(days=k))[1] for k in range(8)]
        self.assertNotIn("hook_tips", before)
        days = [date(2026, 12, 28) + timedelta(days=k) for k in range(14)]
        reels = [ca.formats_for(d)[1] for d in days]
        self.assertEqual(set(reels), {"hook_tips", "room_360"})
        self.assertTrue(all((a == "hook_tips") != (b == "hook_tips") for a, b in zip(reels, reels[1:])))
        self.assertEqual(ca.formats_for(date(2026, 12, 28))[1], "hook_tips")

    def test_c10g_hook_tips_paused_gives_classic_reels(self):
        from datetime import date
        self.assertFalse(ca.HOOK_TIPS_ON)
        reels = [ca.formats_for(date(2026, 12, 28) + timedelta(days=k))[1] for k in range(8)]
        self.assertNotIn("hook_tips", reels)
        self.assertEqual(reels[0::2], ["detail_tour", "pan", "detail_tour", "pan"])
        self.assertEqual(set(reels[1::2]), {"room_360"})

    @mock.patch.object(ca, "HOOK_TIPS_ON", True)
    def test_c10b_hook_tips_rules(self):
        self.assertEqual(ca.check_hook_tips(HOOK), [])
        bad = [dict(HOOK, hook="Sirf 2 lakh mein naya ghar?"), dict(HOOK, hook="Vastu ke hisaab se ghar?"),
               dict(HOOK, hook="Ghar mein luck chahiye?"), dict(HOOK, hook="Naya ghar 😍?"),
               dict(HOOK, hook="Living room chhota lagta hai, kya karein, kaise karein?"),
               dict(HOOK, tips=HOOK["tips"][:2]), dict(HOOK, tips=[HOOK["tips"][0]] * 3),
               dict(HOOK, tips=[dict(HOOK["tips"][0], say="Ye sabse sasta tareeka hai, pakka chalega.")] + HOOK["tips"][1:]),
               dict(HOOK, tips=[dict(HOOK["tips"][0], text="घर में पैनल लगाओ")] + HOOK["tips"][1:]),
               # what the model wrote for 28 Dec 2026 before the designer edit: misspelt, vague, not an instruction
               dict(HOOK, hook="Etna kam storage?"), dict(HOOK, hook="Storage kam hai"),
               dict(HOOK, tips=[dict(HOOK["tips"][0], text="Gold bed frame")] + HOOK["tips"][1:]),
               dict(HOOK, tips=[dict(HOOK["tips"][0], say="Gold table lamp lagao, warm ambiance milti hai")] + HOOK["tips"][1:])]
        for b in bad:
            self.assertTrue(ca.check_hook_tips(b), b)
        # other shapes the text model returns are accepted
        odd = {"reel": {"hook": HOOK["hook"], "tips": {str(i): {"tip": t["text"], "reason": "", "spoken": t["say"]}
                                                       for i, t in enumerate(HOOK["tips"], 1)}}}
        self.assertEqual(ca.check_hook_tips(ca.tidy_hook_tips(odd)), [])
        # the designer edit is kept when it passes the checks, the draft when it does not
        st = FakeStudio()
        st.edited = ca.HOOK_EXAMPLE
        self.assertEqual(ca.write_hook_tips(st, "Guest room", "Modern luxury", "x", [{"title": "a", "text": "b"}] * 3),
                         ca.HOOK_EXAMPLE)
        st.edited = dict(ca.HOOK_EXAMPLE, hook="Etna plain room?")
        draft = dict(HOOK, hook="Guest room chhota lagta hai?")
        self.assertEqual(ca.write_hook_tips(st, "Guest room", "Modern luxury", "x", [{"title": "a", "text": "b"}] * 3), draft)
        # the hook must name its own room and no other (28 Dec 2026: "Drawing room" for a guest room)
        self.assertTrue(ca.check_hook_tips(dict(HOOK, hook="Drawing room itna chhota hai?"), "Guest room"))
        self.assertTrue(ca.check_hook_tips(dict(HOOK, hook="Bedroom aur kitchen dono chhote?"), "Bedroom"))
        self.assertEqual(ca.check_hook_tips(dict(HOOK, hook="Guest bedroom chhota hai?"), "Guest room"), [])
        # the designer review: a problem is fixed once, a second rejection means no hook_tips reel today
        st = FakeStudio()
        st.judge = [["tip 1 says the panel makes the room look smaller"]]
        self.assertEqual(ca.write_hook_tips(st, "Guest room", "Modern luxury", "x", [{"title": "a", "text": "b"}] * 3), draft)
        self.assertEqual(st.calls.count("judge"), 2)
        st = FakeStudio()
        st.judge = [["wrong room"], ["still wrong"]]
        with self.assertRaisesRegex(ca.AgentError, "HOOK_TIPS_REJECTED_BY_REVIEW"):
            ca.write_hook_tips(st, "Guest room", "Modern luxury", "x", [{"title": "a", "text": "b"}] * 3)

    def hook_day(self, studio=None, check=True):
        """A concept for 30 Dec 2026 (a hook_tips day, both slots free), built like the live agent does."""
        now = datetime(2026, 12, 29, 3, 0, tzinfo=IST)
        ca.save(self.root / ca.SCHEDULE, {"items": [
            {"id": "20261229-am-reel", "kit": "auto-20261229", "format": "reel", "at": "2026-12-29T07:00:00+05:30"},
            {"id": "20261229-pm-carousel", "kit": "auto-20261229", "format": "carousel", "at": "2026-12-29T19:00:00+05:30"}]})
        st = studio or FakeStudio()
        out = ca.run(self.root, st, now, ca.render_check, reel_check=ca.reel_check if check else None)
        return st, out, self.root / ca.SPECS / "auto-20261230.json"

    @mock.patch.object(ca, "HOOK_TIPS_ON", True)
    def test_c10c_hook_tips_concept_builds_reads_back_and_passes_review(self):
        secs = build_kit.SECS
        build_kit.SECS = 4.0          # short reel keeps the test fast; the shots keep their proportions
        try:
            st, out, spec_path = self.hook_day()
            self.assertEqual(out["created"], ["auto-20261230"])
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            self.assertEqual(spec["reel_style"], "hook_tips")
            ht = spec["hook_tips"]
            self.assertEqual(ht["tips"], HOOK["tips"])
            self.assertTrue(ht["hook"].endswith(" chhota lagta hai?"), ht["hook"])
            self.assertEqual(ca.hook_room_issues(ht["hook"], spec["hero"]["eyebrow"].split(" · ")[1].capitalize()), [])
            self.assertNotIn("voice", spec)                       # VOICE_LIVE is off until the founder approves
            cap = spec["reel_caption"]
            for line in [ht["hook"]] + [t["say"] for t in HOOK["tips"]] + ["+91 82879 00789", "Bio link",
                                                                               "Design concept for inspiration."]:
                self.assertIn(line, cap)
            self.assertEqual(json.loads((self.root / ca.LOG).read_text())["concepts"]["auto-20261230"]["hook_tips"], "made")
            out_dir = Path(self.tmp.name) / "kit"
            build_kit.build(self.root, spec_path, out_dir, with_reel=True)
            r = review_kit.review(out_dir, spec_path)
            self.assertEqual(r["deterministic_issues"], [], r["ocr"])
            self.assertEqual(len([k for k in r["ocr"] if k.startswith("reel@")]), 4)
            reel = next(o for o in json.loads((out_dir / "kit.json").read_text())["outputs"] if o["kind"] == "reel")
            self.assertLess(reel["ocr_frames"][0]["t"], 1.0)
            # the hook is on screen from the very first frame
            import subprocess
            frame = Path(self.tmp.name) / "first.png"
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(out_dir / "reel.mp4"), "-frames:v", "1", str(frame)],
                           check=True)
            self.assertTrue(review_kit.found(ht["hook"], review_kit.reel_band_text(frame, "hook")))
        finally:
            build_kit.SECS = secs

    @mock.patch.object(ca, "HOOK_TIPS_ON", True)
    def test_c10d_bad_hook_text_falls_back_to_classic_reel(self):
        st = FakeStudio()
        st.hook = dict(HOOK, hook="Sirf 2 lakh mein naya ghar?")
        st, out, spec_path = self.hook_day(st, check=False)
        self.assertEqual(out["created"], ["auto-20261230"])
        self.assertEqual(st.calls.count("hook"), 3)
        spec = json.loads(spec_path.read_text())
        self.assertEqual(spec["reel_style"], "detail_tour")
        self.assertNotIn("hook_tips", spec)
        self.assertIn("HOOK_TIPS_INVALID", json.loads((self.root / ca.LOG).read_text())["concepts"]["auto-20261230"]["hook_tips"])
        # a reel OCR cannot read back: the classic reel, the posts are never blocked
        with mock.patch.object(ca, "reel_check", lambda root, p: ["OCR_TEXT_MISSING:reel@1.0:x"]):
            st2 = FakeStudio()
            (self.root / ca.SCHEDULE).unlink()
            shutil.rmtree(self.root / ca.SPECS)
            (self.root / ca.LOG).unlink()
            st2, out, spec_path = self.hook_day(st2)
        self.assertEqual(json.loads(spec_path.read_text())["reel_style"], "detail_tour")

    @mock.patch.object(ca, "HOOK_TIPS_ON", True)
    def test_c10e_existing_kit_gets_hook_tips_before_its_reel(self):
        st, out, spec_path = self.hook_day(check=False)
        kit = "auto-20261230"
        classic = json.loads(spec_path.read_text())
        classic["reel_style"] = "detail_tour"
        for k in ("hook_tips", "voice"):
            classic.pop(k, None)
        ca.save(spec_path, classic)
        log = json.loads((self.root / ca.LOG).read_text())
        now = datetime(2026, 12, 29, 9, 0, tzinfo=IST)
        # too close to its 07:00 reel, or already posted: left alone
        late = FakeStudio()
        self.assertIsNone(ca.backfill_hook_tips(self.root, late, datetime(2026, 12, 30, 6, 55, tzinfo=IST), log))
        ca.save(self.root / "r11/design_kit/published.json", {"items": {"20261230-am-reel": {"status": "PUBLISHED"}}})
        self.assertIsNone(ca.backfill_hook_tips(self.root, late, now, log))
        self.assertEqual(late.calls, [])
        (self.root / "r11/design_kit/published.json").unlink()
        # the day's AI quota used up: the kit is tried again in a later run
        busy = FakeStudio()
        busy.text = lambda *a, **k: (_ for _ in ()).throw(ca.AgentError("STUDIO_429:daily_cap_reached"))
        with self.assertRaisesRegex(ca.AgentError, "STUDIO_429"):
            ca.backfill_hook_tips(self.root, busy, now, log)
        self.assertNotIn(kit, log.get("hook_tips_tried", []))
        # a reel that does not read back keeps the classic reel, and the kit is not tried again
        self.assertIsNone(ca.backfill_hook_tips(self.root, FakeStudio(), now, log, lambda r, p: ["OCR_TEXT_MISSING"]))
        self.assertEqual(json.loads(spec_path.read_text()), classic)
        self.assertIn(kit, log["hook_tips_tried"])
        log["hook_tips_tried"] = []
        st2 = FakeStudio()
        self.assertEqual(ca.backfill_hook_tips(self.root, st2, now, log, lambda r, p: []), kit)
        spec = json.loads(spec_path.read_text())
        self.assertEqual((spec["reel_style"], spec["hook_tips"]["tips"]), ("hook_tips", HOOK["tips"]))
        self.assertIn(spec["hook_tips"]["hook"], spec["reel_caption"])
        self.assertEqual(spec["caption"], classic["caption"])        # the carousel is untouched
        self.assertEqual(st2.calls.count("hook"), 2)                   # draft + designer edit
        self.assertEqual(log["concepts"][kit]["hook_tips"], "made")

    @mock.patch.object(ca, "HOOK_TIPS_ON", True)
    def test_c10f_voice_sample_and_timing(self):
        import voice as vo
        st, out, spec_path = self.hook_day(check=False)
        polly = FakePolly()
        res = ca.voice_sample(self.root, datetime(2026, 12, 29, 9, 0, tzinfo=IST), polly)
        self.assertEqual(res["kit"], "auto-20261230")
        self.assertEqual([c["VoiceId"] for c in polly.calls], ["Arjun"] * 5)
        self.assertEqual({(c["Engine"], c["LanguageCode"]) for c in polly.calls}, {("generative", "hi-IN")})
        hook = json.loads(spec_path.read_text())["hook_tips"]["hook"]
        self.assertEqual(res["lines"][0], f"{hook} {vo.PROMISE_SAY}")
        self.assertEqual(res["lines"][4], vo.CTA_SAY)
        sample = json.loads((self.root / "campaigns/r11/samples/auto-20261230/spec.json").read_text())
        starts, total = build_kit.hook_timeline(sample)
        said = [ln["seconds"] for ln in sample["voice"]["lines"]]
        self.assertTrue(all(starts[i + 1] - starts[i] >= said[i] + 0.25 for i in range(4)), (starts, said))
        self.assertGreaterEqual(total - starts[4], said[4])
        self.assertAlmostEqual(res["seconds"], total, places=2)
        self.assertTrue((self.root / res["sample"]).stat().st_size > 100_000)
        self.assertNotIn("voice", json.loads(spec_path.read_text()))   # the kit itself is unchanged
        # a key Polly does not accept: an error, nothing half-made in the kit
        with self.assertRaisesRegex(vo.VoiceError, "VOICE_UNAVAILABLE"):
            ca.voice_sample(self.root, datetime(2026, 12, 29, 9, 0, tzinfo=IST), FakePolly("UnrecognizedClientException"))

    def test_c8_topic_rotation_has_no_repeat_within_14_days(self):
        start = datetime(2026, 11, 23).date()
        topics = [ca.topic_for(start + timedelta(days=k)) for k in range(len(ca.ROOMS))]
        self.assertEqual(len({t[0] for t in topics}), len(ca.ROOMS))


if __name__ == "__main__":
    unittest.main()
