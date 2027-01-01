import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import build_kit  # noqa: E402
import review_kit  # noqa: E402

SPEC = HERE / "kits" / "p001-warm-modern-luxury.json"


def line_art(path, size=(1024, 1280)):
    """A stand-in for the AI line drawing: black lines on white paper."""
    import hashlib
    from PIL import Image, ImageDraw
    page = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(page)
    for x in range(20, size[0], 40):
        d.line([(x, 0), (x, size[1])], fill="black", width=3)
    page.save(path, "JPEG", quality=92)
    return {"path": str(path), "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(), "provenance": "test"}


def side_views(tmp):
    """Stand-ins for the AI sides of the room: the render cut into tiles and shuffled (same palette,
    different layout), one shuffle per side."""
    import hashlib
    import random
    from PIL import Image
    src = Image.open(ROOT / json.loads(SPEC.read_text(encoding="utf-8"))["source"]["path"]).convert("RGB")
    w, h = src.size
    tw, th = w // 4, h // 4
    out = []
    for k, side in enumerate(("wardrobe wall", "window side", "entrance side"), 1):
        tiles = [src.crop((c * tw, r * th, (c + 1) * tw, (r + 1) * th)) for r in range(4) for c in range(4)]
        random.Random(k).shuffle(tiles)
        page = Image.new("RGB", (tw * 4, th * 4))
        for i, t in enumerate(tiles):
            page.paste(t, ((i % 4) * tw, (i // 4) * th))
        path = Path(tmp) / f"side{k}.jpg"
        page.save(path, "JPEG", quality=90)
        out.append({"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "side": side,
                    "provenance": "test"})
    return out


def write_spec(tmp, mutate=None, drawing=False, views=False):
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    if drawing:
        spec["drawing"] = line_art(Path(tmp) / "drawing.jpg")
    if views:
        spec["views"] = side_views(tmp)
    if mutate:
        mutate(spec)
    p = Path(tmp) / "spec.json"
    p.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return p


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "kit"
        cls.manifest = build_kit.build(ROOT, SPEC, cls.out, with_reel=bool(os.environ.get("RUN_REEL")))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_b1_outputs(self):
        names = [o["file"] for o in self.manifest["outputs"]]
        self.assertEqual(names[:5], [f"slide{i}.jpg" for i in range(1, 6)])
        self.assertIn("caption.txt", names)
        self.assertFalse(self.manifest["publishing"])

    def test_b2_deterministic_review_passes(self):
        r = review_kit.review(self.out, SPEC)
        self.assertEqual(r["deterministic_issues"], [])
        self.assertEqual(r["verdict"], "READY_CODE_CHECKED")

    def test_b3_split_sums_to_100(self):
        self.assertEqual(sum(p["pct"] for p in self.manifest["colour_split"]), 100)

    def test_b4_nova_pass_and_fail(self):
        good = {"pass": True, "quality_score": 8, "spelling_errors": [], "text_readable": True,
                "same_room_across_slides": True, "whatsapp_number_seen": "+91 82879 00789", "issues": []}
        r = review_kit.review(self.out, SPEC, True, converse=lambda m: "```json\n" + json.dumps(good) + "\n```")
        self.assertEqual(r["verdict"], "READY_VISION_CHECKED")
        for bad in ({"spelling_errors": ["Warrm"]}, {"whatsapp_number_seen": "+91 82879 00780"},
                    {"quality_score": 6}, {"text_readable": False}):
            r = review_kit.review(self.out, SPEC, True, converse=lambda m, b=bad: json.dumps({**good, **b}))
            self.assertEqual(r["verdict"], "REJECTED_BY_VISION_REVIEW", bad)
        r = review_kit.review(self.out, SPEC, True, converse=lambda m: "sorry")
        self.assertEqual(r["verdict"], "REJECTED_BY_VISION_REVIEW")

    def test_b4b_nova_unavailable(self):
        class Denied(Exception):
            response = {"Error": {"Code": "UnrecognizedClientException"}}

        def boom(msgs):
            raise Denied("bad token")
        r = review_kit.review(self.out, SPEC, True, converse=boom)
        self.assertEqual(r["verdict"], "READY_CODE_CHECKED")
        self.assertEqual(r["vision"]["issues"], ["NOVA_UNAVAILABLE:UnrecognizedClientException"])

    def test_b5_nova_gets_five_images(self):
        seen = {}

        def fake(msgs):
            seen["n"] = sum(1 for c in msgs[0]["content"] if "image" in c)
            return "{}"
        review_kit.review(self.out, SPEC, True, converse=fake)
        self.assertEqual(seen["n"], 5)

    def test_b7_ocr_reads_back_every_line(self):
        r = review_kit.review(self.out, SPEC)
        self.assertEqual(sum(v["checked"] for v in r["ocr"].values()), 39)   # no "Design concept" on slide 1 (1 Jan 2027)
        self.assertTrue(all(v["missing"] == [] for v in r["ocr"].values()))
        real = {i: review_kit.ocr_text(self.out / f"slide{i}.jpg") for i in range(1, 6)}

        def wrong(path):   # slide 5 printed with a different phone number, slide 2 lost a line
            text = real[int(path.stem[-1])]
            return text.replace("82879", "82897").replace("Clear walking path", "") if path.stem in ("slide5", "slide2") else text
        r = review_kit.review(self.out, SPEC, reader=wrong)
        self.assertEqual(r["verdict"], "REJECTED")
        self.assertIn("OCR_PHONE_NOT_ON_SLIDE5", r["deterministic_issues"])
        self.assertTrue(any(i.startswith("OCR_TEXT_MISSING:slide2:Clear walking path") for i in r["deterministic_issues"]))

        def missing(path):
            raise OSError("tesseract not installed")
        r = review_kit.review(self.out, SPEC, reader=missing)
        self.assertEqual((r["verdict"], r["deterministic_issues"]), ("REJECTED", ["OCR_UNAVAILABLE"]))

    @unittest.skipUnless(os.environ.get("RUN_REEL"), "set RUN_REEL=1 to render the reel")
    def test_b6_reel_format(self):
        self.assertEqual(review_kit.check_reel(self.out / "reel.mp4"), [])


class ReelAudioTests(unittest.TestCase):
    def test_a1_silent_reel_rejected_music_accepted(self):
        import subprocess
        import music
        with tempfile.TemporaryDirectory() as tmp:
            silent = Path(tmp) / "silent.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=1080x1920:r=30:d=4",
                            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "4", "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", str(silent)], check=True)
            self.assertIn("REEL_SILENT", review_kit.check_reel(silent))
            wav = Path(tmp) / "m.wav"
            music.write_wav(wav, music.render("r11-kit-test", 4))
            loud = Path(tmp) / "music.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=1080x1920:r=30:d=4",
                            "-i", str(wav), "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                            str(loud)], check=True)
            self.assertEqual(review_kit.check_reel(loud), [])

    def test_a3_ragas_and_instruments_rotate_and_all_play(self):
        import subprocess
        from datetime import date, timedelta
        import music
        days = [(date(2026, 11, 30) + timedelta(days=k)).strftime("%Y%m%d") for k in range(12)]
        ps = [music.params(f"r11-kit-auto-{d}") for d in days]
        ragas = [p["raga"] for p in ps]
        self.assertEqual(set(ragas), set(music.RAGA_ORDER))        # 12 days, 12 different ragas
        self.assertEqual({p["lead"] for p in ps[:5]}, set(music.LEADS))
        self.assertTrue(all(a != b for a, b in zip(ragas, ragas[1:])))     # never the same two days running
        self.assertTrue(all(a["lead"] != b["lead"] for a, b in zip(ps, ps[1:])))
        with tempfile.TemporaryDirectory() as tmp:
            for d in days[:6]:
                wav, mp4 = Path(tmp) / f"{d}.wav", Path(tmp) / f"{d}.mp4"
                music.write_wav(wav, music.render(f"r11-kit-auto-{d}", 4))
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=1080x1920:r=30:d=4",
                                "-i", str(wav), "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                                str(mp4)], check=True)
                self.assertEqual(review_kit.check_reel(mp4), [], music.params(f"r11-kit-auto-{d}")["genre"])

    def test_a4_tune_fills_the_longer_reels(self):
        import numpy as np
        import music
        for style in build_kit.REEL_STYLES:
            if style == "hook_tips":   # short on purpose (founder, 26 Dec 2026: quick cuts, ~10 s)
                self.assertTrue(8 <= build_kit.reel_seconds(style) <= 12)
                continue
            self.assertGreaterEqual(build_kit.reel_seconds(style), 12, style)
            self.assertLessEqual(build_kit.reel_seconds(style), 20, style)
        self.assertEqual(build_kit.reel_seconds("room_360"), 16.9)
        a = music.render("r11-kit-auto-20261207", 19.0)
        self.assertEqual(a.shape, (int(19.0 * music.SR), 2))
        # music plays through the reel, not only at the start: every 2 s window has sound until the fade
        win = int(2 * music.SR)
        rms = [float(np.sqrt((a[i:i + win] ** 2).mean())) for i in range(0, len(a) - 2 * win, win)]
        self.assertGreater(min(rms), 0.02, rms)

    def test_a2_music_is_deterministic_and_varies_by_kit(self):
        import music
        a, b, c = music.render("r11-kit-x", 3), music.render("r11-kit-x", 3), music.render("r11-kit-y", 3)
        self.assertTrue((a == b).all())
        self.assertFalse(a.shape == c.shape and (a == c).all())


class FormatTests(unittest.TestCase):
    def test_f1_split_cover_passes_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = write_spec(tmp, lambda s: s.update(cover="split"), drawing=True)
            out = Path(tmp) / "kit"
            build_kit.build(ROOT, spec, out, with_reel=False)
            r = review_kit.review(out, spec)
            self.assertEqual(r["deterministic_issues"], [], r["ocr"])

    def test_f2_drawing_formats_need_the_ai_drawing(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = write_spec(tmp, lambda s: s.update(cover="split"))
            with self.assertRaisesRegex(build_kit.KitError, "DRAWING_REQUIRED"):
                build_kit.build(ROOT, spec, Path(tmp) / "kit", with_reel=False)
            spec = write_spec(tmp, lambda s: (s.update(cover="split"), s["drawing"].update(sha256="0" * 64)),
                              drawing=True)
            with self.assertRaisesRegex(build_kit.KitError, "DRAWING_SHA256_MISMATCH"):
                build_kit.build(ROOT, spec, Path(tmp) / "kit", with_reel=False)
            self.assertFalse(hasattr(build_kit, "sketch"))   # the rejected filter drawing is gone

    @unittest.skipUnless(os.environ.get("RUN_REEL"), "set RUN_REEL=1 to render reels")
    def test_f3_every_reel_style_renders(self):
        import subprocess
        for style in build_kit.REEL_STYLES:
            with tempfile.TemporaryDirectory() as tmp:
                spec = write_spec(tmp, lambda s, st=style: s.update(reel_style=st), drawing=True, views=True)
                out = Path(tmp) / "kit"
                build_kit.build(ROOT, spec, out, with_reel=True)
                self.assertEqual(review_kit.check_reel(out / "reel.mp4"), [], style)
                secs = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                             "csv=p=0", str(out / "reel.mp4")], capture_output=True, text=True,
                                            check=True).stdout)
                self.assertAlmostEqual(secs, build_kit.reel_seconds(style), delta=0.2, msg=style)

    def test_f5_room_360_needs_the_sides(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = write_spec(tmp, lambda s: s.update(reel_style="room_360"))
            with self.assertRaisesRegex(build_kit.KitError, "VIEWS_REQUIRED"):
                build_kit.build(ROOT, spec, Path(tmp) / "kit", with_reel=True)
            spec = write_spec(tmp, lambda s: s.update(reel_style="room_360"), views=True)
            Path(json.loads(spec.read_text())["views"][1]["path"]).write_bytes(b"changed")
            with self.assertRaisesRegex(build_kit.KitError, "VIEW_SHA256_MISMATCH"):
                build_kit.build(ROOT, spec, Path(tmp) / "kit", with_reel=False)

    def test_f6_360_reel_does_not_write_360(self):
        # founder, 11 Dec 2026: "360 likhne ki bhi zarurat nhi hai": the turning room says it on its own
        from unittest import mock
        import music
        texts, real_card, real_tag = [], build_kit.card_layer, build_kit._tag_layer

        def card(title, sub, disclosure=None):
            texts.extend([title, sub])
            return real_card(title, sub, disclosure)

        def tag(text):
            texts.append(text)
            return real_tag(text)

        class Stop(Exception):
            pass
        with tempfile.TemporaryDirectory() as tmp:
            spec = write_spec(tmp, lambda s: s.update(reel_style="room_360"), views=True)
            with mock.patch.object(build_kit, "card_layer", card), mock.patch.object(build_kit, "_tag_layer", tag), \
                    mock.patch.object(music, "write_wav", side_effect=Stop), self.assertRaises(Stop):
                build_kit.build(ROOT, spec, Path(tmp) / "kit", with_reel=True)   # stops once the text is laid out
        self.assertGreaterEqual(len(texts), 10)
        self.assertEqual([t for t in texts if "360" in t], [])

    def test_f4_unknown_reel_style_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = write_spec(tmp, lambda s: s.update(reel_style="spin"))
            with self.assertRaisesRegex(build_kit.KitError, "UNKNOWN_REEL_STYLE"):
                build_kit.build(ROOT, spec, Path(tmp) / "kit", with_reel=True)


class DrawingTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.render = Image.open(ROOT / "campaigns/r11/first-post.jpg").convert("RGB")

    def test_d1_checks_tell_drawing_from_photo(self):
        import drawing
        from PIL import Image, ImageDraw
        self.assertIn("DRAWING_NOT_ON_WHITE_PAPER", drawing.check_drawing(self.render))
        self.assertIn("DRAWING_HAS_NO_LINES", drawing.check_drawing(Image.new("RGB", (400, 500), "white")))
        page = Image.new("RGB", (400, 500), "white")
        d = ImageDraw.Draw(page)
        for x in range(20, 400, 40):
            d.line([(x, 0), (x, 500)], fill="black", width=3)
        self.assertEqual(drawing.check_drawing(page), [])
        red = page.copy()
        ImageDraw.Draw(red).rectangle([0, 0, 200, 250], fill=(200, 30, 30))
        self.assertIn("DRAWING_HAS_COLOUR", drawing.check_drawing(red))

    def test_d2_make_drawing_sends_small_reference(self):
        import io
        import drawing
        from PIL import Image
        seen = {}

        class Fake:
            def drawing(self, prompt, reference, width, height):
                seen.update(ref=Image.open(io.BytesIO(reference)).size, out=(width, height), prompt=prompt)
                buf = io.BytesIO()
                Image.new("RGB", (width, height), "white").save(buf, "JPEG")
                return buf.getvalue()
        out, issues = drawing.make_drawing(Fake(), self.render)
        self.assertLess(max(seen["ref"]), 512)
        self.assertTrue(all(v % 16 == 0 and v <= 1024 for v in seen["out"]))
        self.assertEqual(out.size, self.render.size)
        self.assertEqual(issues, ["DRAWING_HAS_NO_LINES"])
        self.assertIn("image 0", seen["prompt"])


class GuardTests(unittest.TestCase):
    def build(self, mutate):
        with tempfile.TemporaryDirectory() as tmp:
            build_kit.build(ROOT, write_spec(tmp, mutate), Path(tmp) / "kit", with_reel=False)

    def assertKitError(self, mutate, code):
        with self.assertRaises(build_kit.KitError) as ctx:
            self.build(mutate)
        self.assertTrue(str(ctx.exception).startswith(code), str(ctx.exception))

    def test_g1_source_hash(self):
        self.assertKitError(lambda s: s["source"].update(sha256="0" * 64), "SOURCE_SHA256_MISMATCH")

    def test_g2_box_outside_image(self):
        self.assertKitError(lambda s: s["details"]["items"][0].update(box=[0, 0, 5000, 100]), "BOX_OUTSIDE_IMAGE")

    def test_g3_title_overflow(self):
        self.assertKitError(lambda s: s["plan"].update(title="word " * 40), "TEXT_OVERFLOW")

    def test_g4_split_not_100(self):
        self.assertKitError(lambda s: s["materials"]["split"][0].update(pct=50), "SPLIT_NOT_100")

    def test_g5_legend_too_long(self):
        self.assertKitError(lambda s: s["plan"]["markers"][0].update(text="A very long legend line " * 3),
                            "LEGEND_TOO_LONG")


class ReviewGuardTests(unittest.TestCase):
    def test_r1_tamper_and_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "kit"
            build_kit.build(ROOT, SPEC, out, with_reel=False)
            with open(out / "slide3.jpg", "ab") as f:
                f.write(b"x")
            (out / "caption.txt").write_text("No phone here #a", encoding="utf-8")
            r = review_kit.review(out, SPEC)
            self.assertEqual(r["verdict"], "REJECTED")
            for code in ("SHA_MISMATCH:slide3.jpg", "CAPTION_MISSING_WHATSAPP:caption.txt",
                         "CAPTION_MISSING_DISCLOSURE:caption.txt"):
                self.assertIn(code, r["deterministic_issues"])

    def test_r2_hashtag_limit(self):
        spec = json.loads(SPEC.read_text(encoding="utf-8"))
        cap = spec["caption"] + " " + " ".join(f"#t{i}" for i in range(30))
        self.assertIn("TOO_MANY_HASHTAGS", review_kit.check_caption(cap, spec))


if __name__ == "__main__":
    unittest.main()
