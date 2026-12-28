#!/usr/bin/env python3
"""R11 Design Kit reviewer (agent A4).

Checks a built kit before it can be published automatically:
  1. Deterministic: every file matches kit.json sha256, slides are 1080x1350 JPEG
     under 8 MB, reel is 1080x1920 H.264/AAC 30 fps, caption carries the WhatsApp
     number, the disclosure and at most 30 hashtags; OCR (Tesseract) reads every
     slide back and must find each intended line and the exact WhatsApp number.
  2. Vision (optional, --nova): Amazon Nova reads all slides and must report no
     spelling mistakes, readable text and the exact WhatsApp number.

Writes review.json next to the kit. It never publishes anything.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import subprocess
import tempfile
import sys
from pathlib import Path

from PIL import Image

REVIEWER_VERSION = 5   # bump when checks change, so committed kits are re-reviewed
MAX_JPEG = 8 * 1024 * 1024
MAX_CAPTION = 2200
MAX_TAGS = 30
DEFAULT_MODEL = "us.amazon.nova-2-lite-v1:0"


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check_files(out: Path, spec: dict) -> list[str]:
    issues = []
    manifest = json.loads((out / "kit.json").read_text(encoding="utf-8"))
    if manifest.get("publishing") is not False:
        issues.append("MANIFEST_PUBLISHING_NOT_FALSE")
    if manifest["source"]["sha256"] != spec["source"]["sha256"]:
        issues.append("SOURCE_SHA_DIFFERS_FROM_SPEC")
    slides = [o for o in manifest["outputs"] if o["kind"] == "carousel_slide"]
    if len(slides) != 5:
        issues.append(f"SLIDE_COUNT:{len(slides)}")
    for o in manifest["outputs"]:
        p = out / o["file"]
        if not p.exists():
            issues.append(f"MISSING:{o['file']}")
            continue
        if sha256(p) != o["sha256"]:
            issues.append(f"SHA_MISMATCH:{o['file']}")
        if o["kind"] == "carousel_slide":
            with Image.open(p) as im:
                if im.format != "JPEG" or im.size != (1080, 1350) or im.mode != "RGB":
                    issues.append(f"SLIDE_FORMAT:{o['file']}:{im.format}:{im.size}:{im.mode}")
            if p.stat().st_size > MAX_JPEG:
                issues.append(f"SLIDE_TOO_BIG:{o['file']}")
        if o["kind"] == "reel":
            issues += check_reel(p)
    return issues


def check_reel(p: Path) -> list[str]:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate:format=duration",
                        "-of", "json", str(p)], capture_output=True, text=True)
    if r.returncode != 0:
        return ["REEL_UNREADABLE"]
    info = json.loads(r.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
    issues = []
    if (v.get("codec_name"), v.get("width"), v.get("height"), v.get("pix_fmt"), v.get("r_frame_rate")) != \
            ("h264", 1080, 1920, "yuv420p", "30/1"):
        issues.append("REEL_VIDEO_FORMAT")
    if a.get("codec_name") != "aac":
        issues.append("REEL_AUDIO_FORMAT")
    if not 3 <= float(info["format"]["duration"]) <= 90:
        issues.append("REEL_DURATION")
    vol = subprocess.run(["ffmpeg", "-v", "info", "-i", str(p), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                         capture_output=True, text=True)
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", vol.stderr)
    if not m or float(m.group(1)) < -35:
        issues.append("REEL_SILENT")
    return issues


def check_caption(caption: str, spec: dict) -> list[str]:
    issues = []
    if len(caption) > MAX_CAPTION:
        issues.append("CAPTION_TOO_LONG")
    if len(re.findall(r"#\w+", caption)) > MAX_TAGS:
        issues.append("TOO_MANY_HASHTAGS")
    if spec["brand"]["whatsapp_display"] not in caption:
        issues.append("CAPTION_MISSING_WHATSAPP")
    if spec["brand"]["disclosure"] not in caption:
        issues.append("CAPTION_MISSING_DISCLOSURE")
    if "bio" not in caption.lower():
        issues.append("CAPTION_MISSING_BIO_LINK_CTA")
    return issues


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _tesseract(path, psm=3) -> str:
    try:
        r = subprocess.run(["tesseract", str(path), "stdout", "--psm", str(psm)], capture_output=True, text=True,
                           timeout=120)
    except subprocess.TimeoutExpired:
        raise RuntimeError("tesseract timed out") from None
    if r.returncode != 0:
        raise RuntimeError("tesseract failed")
    return r.stdout


def ocr_text(path: Path) -> str:
    """Two reads: the slide as is, and 2x upscaled with stretched contrast. Thin display type
    (e.g. 'Wardrobe' in Inter Display Light) is often misread at 1x and read cleanly at 2x."""
    from PIL import ImageOps
    with Image.open(path) as im:
        big = ImageOps.autocontrast(im.convert("L").resize((im.width * 2, im.height * 2), Image.LANCZOS), cutoff=1)
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        big.save(f.name)
        second = _tesseract(f.name)
    return _tesseract(path) + "\n" + second


def expected_text(spec: dict) -> dict:
    p, d, m, c, b = spec.get("plan"), spec["details"], spec["materials"], spec["cta"], spec["brand"]
    return {
        1: ([spec["hero"]["title"], b["disclosure"]] if spec.get("cover") == "split"
            else [spec["hero"]["title"], spec["hero"]["subtitle"], b["disclosure"]]),
        2: ([p["title"], p["path_text"], p["note"]] + [x["text"] for x in p["markers"]]) if p else
           [spec["problem_solution"]["title"], spec["problem_solution"]["problem"]] + spec["problem_solution"]["solutions"],
        3: [d["title"]] + [t for x in d["items"] for t in (x["title"], x["text"])],
        4: [m["title"]] + [t for x in m["tiles"] for t in (x["name"], x["use"])] + [x["name"] for x in m["split"]],
        5: [c["title"], c["body"], c["primary"], c["secondary"], b["handle"]],
    }


def found(target: str, ocr: str, threshold=0.9) -> bool:
    t, o = _norm(target), _norm(ocr)
    if not t or t in o:
        return True
    # tolerate small OCR slips, but only inside one window where the line should be
    m = difflib.SequenceMatcher(None, t, o, autojunk=False).find_longest_match(0, len(t), 0, len(o))
    start = max(0, m.b - m.a - 4)
    window = o[start:start + len(t) + 8]
    blocks = difflib.SequenceMatcher(None, t, window, autojunk=False).get_matching_blocks()
    return sum(bl.size for bl in blocks) / len(t) >= threshold


def ocr_check(out: Path, spec: dict, reader=ocr_text) -> tuple[list[str], dict]:
    """Read every slide back with OCR and confirm the intended text is really on it."""
    issues, report = [], {}
    try:
        texts = {i: reader(out / f"slide{i}.jpg") for i in range(1, 6)}
    except (OSError, RuntimeError):
        return ["OCR_UNAVAILABLE"], report
    for i, targets in expected_text(spec).items():
        missing = [t for t in targets if not found(t, texts[i])]
        report[f"slide{i}"] = {"checked": len(targets), "missing": missing}
        issues += [f"OCR_TEXT_MISSING:slide{i}:{t[:40]}" for t in missing]
    phone = re.sub(r"\D", "", spec["brand"]["whatsapp_display"])
    if phone not in re.sub(r"\D", "", texts[5]):
        issues.append("OCR_PHONE_NOT_ON_SLIDE5")
    return issues, report


# Where the hook_tips reel draws its text (build_kit: hook_layer, tip_layer, phone_layer), as crop boxes
REEL_BANDS = {"hook": (40, 330, 1040, 860), "tip": (40, 1230, 1000, 1530), "phone": (70, 190, 1000, 280)}


def reel_band_text(frame: Path, band) -> str:
    """OCR of one text band of a reel frame (a REEL_BANDS name or an (x0, y0, x1, y1) box), read as one block
    of text: twice (stretched contrast, and the white text isolated from the photo behind it). The small
    WhatsApp line is read at 2x."""
    from PIL import ImageOps
    with Image.open(frame) as im:
        crop = im.convert("L").crop(REEL_BANDS[band] if isinstance(band, str) else tuple(band))
    if band == "phone":
        crop = crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS)
    texts = []
    for v in (ImageOps.autocontrast(crop, cutoff=1), crop.point(lambda p: 0 if p > 200 else 255)):
        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            v.save(f.name)
            texts.append(_tesseract(f.name, psm=6))
    return "\n".join(texts)


def reel_ocr_check(out: Path, spec: dict, reader=reel_band_text) -> tuple[list[str], dict]:
    """hook_tips and the list / before-after reels: read the text and the WhatsApp number back from the video
    frames listed in kit.json (ocr_frames). The classic reel styles carry no text to check here."""
    manifest = json.loads((out / "kit.json").read_text(encoding="utf-8"))
    reel = next((o for o in manifest["outputs"] if o["kind"] == "reel"), None)
    if not reel or not reel.get("ocr_frames"):
        return [], {}
    issues, report = [], {}
    phone = re.sub(r"\D", "", spec["brand"]["whatsapp_display"])
    with tempfile.TemporaryDirectory() as tmp:
        for fr in reel["ocr_frames"]:
            frame = Path(tmp) / f"f{fr['t']}.png"
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(fr["t"]), "-i", str(out / reel["file"]),
                                "-frames:v", "1", str(frame)], capture_output=True)
            if r.returncode != 0 or not frame.exists():
                return ["REEL_FRAME_UNREADABLE"], report
            try:
                text = reader(frame, fr.get("box") or ("tip" if fr["phone"] else "hook"))
                number = reader(frame, "phone") if fr["phone"] else ""
            except (OSError, RuntimeError):
                return ["OCR_UNAVAILABLE"], report
            missing = [t for t in fr["texts"] if not found(t, text)]
            report[f"reel@{fr['t']}"] = {"checked": len(fr["texts"]), "missing": missing}
            issues += [f"OCR_TEXT_MISSING:reel@{fr['t']}:{t[:40]}" for t in missing]
            if fr["phone"] and phone not in re.sub(r"\D", "", number):
                issues.append(f"OCR_PHONE_NOT_ON_REEL@{fr['t']}")
    return issues, report


def nova_review(out: Path, spec: dict, converse=None) -> dict:
    prompt = (
        "You are the quality reviewer for an Instagram carousel by an interior design studio. "
        "Five slides follow in order. Check every word you can read on the slides. Return JSON only: "
        '{"pass":boolean,"quality_score":0-10,"spelling_errors":["exact wrong words"],'
        '"text_readable":boolean,"same_room_across_slides":boolean,'
        '"whatsapp_number_seen":"the phone number exactly as printed, or empty",'
        '"issues":["specific problems"]}. Hinglish words such as "Apne ghar ke liye aisa look chahiye" '
        "are intended and are not spelling errors.")
    content = [{"text": prompt}]
    for i in range(1, 6):
        content.append({"image": {"format": "jpeg", "source": {"bytes": (out / f"slide{i}.jpg").read_bytes()}}})
    if converse is None:
        import boto3
        client = boto3.client("bedrock-runtime", region_name=(os.environ.get("AWS_REGION") or "us-east-1").strip())
        model = (os.environ.get("AWS_BEDROCK_MODEL_ID") or DEFAULT_MODEL).strip()

        def converse(msgs):
            r = client.converse(modelId=model, messages=msgs,
                                inferenceConfig={"maxTokens": 800, "temperature": 0.0})
            return "".join(p.get("text", "") for p in r["output"]["message"]["content"])
    try:
        text = converse([{"role": "user", "content": content}])
    except Exception as exc:  # provider down or credentials invalid: report, never crash
        code = getattr(exc, "response", {}).get("Error", {}).get("Code") or type(exc).__name__
        return {"ok": False, "unavailable": True, "issues": [f"NOVA_UNAVAILABLE:{code}"]}
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"ok": False, "issues": ["NOVA_NO_JSON"], "raw": text[:400]}
    qa = json.loads(m.group(0))
    want = spec["brand"]["whatsapp_display"].replace(" ", "")
    seen = str(qa.get("whatsapp_number_seen", "")).replace(" ", "")
    ok = (qa.get("pass") is True and isinstance(qa.get("quality_score"), (int, float))
          and qa["quality_score"] >= 7 and not qa.get("spelling_errors")
          and qa.get("text_readable") is True and qa.get("same_room_across_slides") is True
          and seen == want)
    return {"ok": ok, "qa": qa}


def review(out: Path, spec_path: Path, use_nova=False, converse=None, reader=ocr_text) -> dict:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    issues = check_files(out, spec)
    ocr_issues, ocr_report = ocr_check(out, spec, reader) if not issues else ([], {})
    issues += ocr_issues
    if not issues and (out / "reel.mp4").exists():
        reel_issues, reel_report = reel_ocr_check(out, spec)
        issues += reel_issues
        ocr_report.update(reel_report)
    for name in ("caption.txt", "reel_caption.txt"):
        cap = out / name
        if name == "reel_caption.txt" and not (out / "reel.mp4").exists():
            continue
        issues += [f"{i}:{name}" for i in check_caption(cap.read_text(encoding="utf-8") if cap.exists() else "", spec)]
    result = {"kit_id": spec["kit_id"], "deterministic_issues": issues, "ocr": ocr_report, "vision": None}
    if use_nova and not issues:
        result["vision"] = nova_review(out, spec, converse)
    # Text on every slide is drawn by code and read back by OCR; those checks are the gate.
    # Nova is an extra eye: if it runs and objects, the kit is blocked; if it cannot run, it is noted.
    if issues:
        verdict = "REJECTED"
    elif result["vision"] is None or result["vision"].get("unavailable"):
        verdict = "READY_CODE_CHECKED"
    else:
        verdict = "READY_VISION_CHECKED" if result["vision"]["ok"] else "REJECTED_BY_VISION_REVIEW"
    result["verdict"] = verdict
    result["reviewer_version"] = REVIEWER_VERSION
    result["publishing"] = False
    (out / "review.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--out", required=True)
    ap.add_argument("--nova", action="store_true")
    a = ap.parse_args()
    r = review(Path(a.out), Path(a.spec), a.nova)
    print(json.dumps({"kit_id": r["kit_id"], "verdict": r["verdict"],
                      "issues": r["deterministic_issues"],
                      "vision": (r["vision"] or {}).get("qa") or (r["vision"] or {}).get("issues")}, ensure_ascii=False))
    sys.exit(0 if r["verdict"].startswith("READY") else 3)


if __name__ == "__main__":
    main()
