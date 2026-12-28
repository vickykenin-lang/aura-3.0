#!/usr/bin/env python3
"""Hindi voiceover for the reels (founder, 26 Dec 2026: "AI ki achhi si voice, jo bhi best voice hai Hindi
ke liye, usko add kar do"; his own cloned voice replaces it once he sends a recording).

Sarvam AI Bulbul (founder, 28 Dec 2026: key saved as the GitHub secret SARVAM, read as SARVAM_API_KEY). Amazon Polly was the
first choice but the founder's AWS account sits in an organization whose policy denies Polly. One audio file
per spoken line, so a reel can cut on each line.

VOICE_LIVE: on since 28 Dec 2026 (founder: "naya chahiye ... aur bolne wala"). When the voice cannot be used on
a day (no key, quota, a line too long), that reel goes out with text and music only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.sarvam.ai/text-to-speech"
VOICE = {"provider": "Sarvam AI", "model": "bulbul:v3", "speaker": "shubh", "language": "hi-IN", "pace": 1.0,
         "rate": 24000}
VOICE_LIVE = True
MAX_LINE_SECS = 7.0        # a longer line makes a slow shot; the reel then goes out text-only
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


class Sarvam:
    """Text to speech over Sarvam's REST API. The key is read from the environment and only ever sent in the
    request header; errors carry the HTTP status and Sarvam's message, never the key."""

    def __init__(self, key: str | None = None):
        self.key = (key if key is not None else os.environ.get("SARVAM_API_KEY", "")).strip()
        if not self.key:
            raise VoiceError("VOICE_UNAVAILABLE:NO_SARVAM_KEY")
        self.lang_field = "target_language_code"

    def _post(self, body: dict) -> dict:
        req = urllib.request.Request(API, data=json.dumps(body, ensure_ascii=False).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "api-subscription-key": self.key,
                                              "User-Agent": "designinfra-content-agent/1.0"})
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read().decode())

    def tts(self, text: str) -> bytes:
        base = {"text": text, "model": VOICE["model"], "speaker": VOICE["speaker"]}
        extra = {"pace": VOICE["pace"], "speech_sample_rate": VOICE["rate"], "output_audio_codec": "mp3"}
        tries = [{**base, self.lang_field: VOICE["language"], **extra}, {**base, self.lang_field: VOICE["language"]},
                 {**base, "language_code": VOICE["language"]}]
        last = ""
        for body in tries:
            try:
                data = self._post(body)
            except urllib.error.HTTPError as e:
                raw = e.read().decode(errors="replace")[:300]
                last = f"SARVAM_{e.code}:{raw}"
                if e.code in (400, 422):      # a field the API does not take: try the plainer request
                    continue
                raise VoiceError(f"VOICE_UNAVAILABLE:{last}") from None
            except (urllib.error.URLError, TimeoutError, ValueError) as e:
                raise VoiceError(f"VOICE_UNAVAILABLE:SARVAM_NETWORK:{type(e).__name__}") from None
            audios = data.get("audios") or []
            if not audios:
                raise VoiceError("VOICE_UNAVAILABLE:SARVAM_NO_AUDIO")
            if "language_code" in body:
                self.lang_field = "language_code"
            return base64.b64decode(audios[0])
        raise VoiceError(f"VOICE_UNAVAILABLE:{last}"[:400])


def synthesize(root: Path, rel_dir: str, stem: str, lines: list[str], client=None,
               max_secs: float = MAX_LINE_SECS) -> list[dict]:
    """Speak each line into <rel_dir>/<stem>-voice<i>.mp3 (or .wav). Raises VoiceError when the voice cannot
    be used today (no key, quota, service trouble) or a line comes out too long for its shot."""
    if client is None:
        client = Sarvam()
    (root / rel_dir).mkdir(parents=True, exist_ok=True)
    out = []
    for i, text in enumerate(lines, 1):
        try:
            audio = client.tts(text)
        except VoiceError:
            raise
        except Exception as e:  # service trouble: report, never crash the agent
            raise VoiceError(f"VOICE_UNAVAILABLE:{type(e).__name__}") from None
        ext = "wav" if audio[:4] == b"RIFF" else "mp3"
        rel = f"{rel_dir}/{stem}-voice{i}.{ext}"
        (root / rel).write_bytes(audio)
        secs = seconds(root / rel)
        if not 0.4 <= secs <= max_secs:
            raise VoiceError(f"VOICE_LINE_LENGTH:{i}:{secs:.1f}s")
        out.append({"path": rel, "sha256": hashlib.sha256(audio).hexdigest(), "seconds": round(secs, 3),
                    "text": text})
    return out


def spec_voice(lines: list[dict]) -> dict:
    return {"provider": VOICE["provider"], "model": VOICE["model"], "speaker": VOICE["speaker"],
            "language": VOICE["language"],
            "provenance": f"AI voice ({VOICE['provider']} {VOICE['model']}, {VOICE['speaker']})", "lines": lines}
