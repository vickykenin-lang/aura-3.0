#!/usr/bin/env python3
"""Hinglish voiceover for the hook_tips reel (founder, 26 Dec 2026: "AI ki achhi si voice, jo bhi best
voice hai Hindi ke liye, usko add kar do"; his own cloned voice replaces it once he sends a recording).

Amazon Polly, generative engine, voice Arjun: a male voice that reads Hindi and Indian English, also
mixed in one sentence and in Roman script. One MP3 per spoken line, so the reel can cut on each line.

VOICE_LIVE stays False until the founder approves a sample reel with this voice. Until then kits are
text-only and a voiced build is only made on request (content_agent.py --voice-sample).
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

VOICE = {"engine": "generative", "voice_id": "Arjun", "language": "hi-IN", "format": "mp3", "rate": "24000"}
VOICE_LIVE = False
MAX_LINE_SECS = 5.5        # a longer line cannot sit on its shot; the reel then goes out text-only
PROMISE_SAY = "Ye teen cheezein note kar lo."
CTA_SAY = "Aisa design apne ghar mein chahiye? WhatsApp par message karo."


class VoiceError(Exception):
    pass


def lines_for(ht: dict) -> list[str]:
    """What is said, one line per shot: hook, the three tips, the call to action. Numbers are not read out:
    the WhatsApp number is on screen."""
    return [f"{ht['hook']} {PROMISE_SAY}"] + [t["say"] for t in ht["tips"]] + [CTA_SAY]


def seconds(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise VoiceError("VOICE_UNREADABLE")
    return float(json.loads(r.stdout)["format"]["duration"])


def polly_client():
    import boto3
    return boto3.client("polly", region_name=(os.environ.get("AWS_REGION") or "us-east-1").strip())


def synthesize(root: Path, rel_dir: str, stem: str, lines: list[str], client=None) -> list[dict]:
    """Speak each line into <rel_dir>/<stem>-voice<i>.mp3. Raises VoiceError when Polly cannot be used
    (for example an invalid AWS key) or a line comes out too long for its shot."""
    if client is None:
        try:
            client = polly_client()
        except Exception as e:  # boto3 missing or no region: no voice today
            raise VoiceError(f"VOICE_UNAVAILABLE:{type(e).__name__}") from None
    (root / rel_dir).mkdir(parents=True, exist_ok=True)
    out = []
    for i, text in enumerate(lines, 1):
        try:
            r = client.synthesize_speech(Engine=VOICE["engine"], VoiceId=VOICE["voice_id"],
                                         LanguageCode=VOICE["language"], OutputFormat=VOICE["format"],
                                         SampleRate=VOICE["rate"], Text=text)
            audio = r["AudioStream"].read()
        except Exception as e:  # credentials, quota or service trouble: report, never crash the agent
            code = getattr(e, "response", {}).get("Error", {}).get("Code") or type(e).__name__
            raise VoiceError(f"VOICE_UNAVAILABLE:{code}") from None
        rel = f"{rel_dir}/{stem}-voice{i}.mp3"
        (root / rel).write_bytes(audio)
        secs = seconds(root / rel)
        if not 0.4 <= secs <= MAX_LINE_SECS:
            raise VoiceError(f"VOICE_LINE_LENGTH:{i}:{secs:.1f}s")
        out.append({"path": rel, "sha256": hashlib.sha256(audio).hexdigest(), "seconds": round(secs, 3),
                    "text": text})
    return out


def spec_voice(lines: list[dict]) -> dict:
    return {"engine": VOICE["engine"], "voice_id": VOICE["voice_id"], "language": VOICE["language"],
            "provenance": f"AI voice (Amazon Polly {VOICE['engine']}, {VOICE['voice_id']})", "lines": lines}
