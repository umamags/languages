#!/usr/bin/env python3
"""
Generate MP3 audio for the consonants and sentences in src/data/*.js.

Speech is synthesized the same way as quiz-app/utils/download_unsplash/text_to_audio.py:
macOS's built-in `say` writes AIFF, and ffmpeg converts it to MP3.
Kannada, Telugu and Tamil use native macOS voices.

macOS has no Malayalam voice, so Malayalam falls back to gTTS (Google
Text-to-Speech), which needs network access and `pip install gtts`.

Files that already exist and are larger than the 30-byte silent placeholders
written by create_mock_audio.py are kept. Use --force to regenerate everything.

Run from the project root, because paths are relative to the current directory:
    python python/generate_audio.py
    python python/generate_audio.py --only kannada
    python python/generate_audio.py --force
    python python/generate_audio.py --dry-run
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AUDIO_DIR = Path("public/audio")
DATA_DIR = Path("src/data")

# create_mock_audio.py writes 30-byte silent MP3s; anything this small is replaced.
PLACEHOLDER_MAX_BYTES = 64

DEFAULT_RATE = 175  # words per minute; `say`'s own default

LANGUAGE_CONFIG = {
    "malayalam": {"lang_code": "ml", "voice": None},  # no macOS voice -> gTTS
    "kannada": {"lang_code": "kn", "voice": "Soumya"},
    "telugu": {"lang_code": "te", "voice": "Geeta"},
    "tamil": {"lang_code": "ta", "voice": "Vani"},
}


def load_language_data(language_id):
    """Parse src/data/<language>.js, which is `export default { ...JSON... };`."""
    path = DATA_DIR / f"{language_id}.js"
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"^\s*export\s+default\s*", "", text)
    text = text.strip().rstrip(";")
    return json.loads(text)


def require_tools(language_ids):
    needed = ["ffmpeg"]
    if any(LANGUAGE_CONFIG[lid]["voice"] for lid in language_ids):
        needed.append("say")
    missing = [tool for tool in needed if shutil.which(tool) is None]
    if missing:
        print(f"Error: required tool(s) not found on PATH: {', '.join(missing)}")
        if "say" in missing:
            print("`say` ships with macOS -- Kannada, Telugu and Tamil need it.")
        if "ffmpeg" in missing:
            print("Install ffmpeg, e.g. `brew install ffmpeg`.")
        sys.exit(1)


def synthesize_say(text, mp3_path, voice, rate=DEFAULT_RATE):
    """macOS `say` -> AIFF -> MP3 via ffmpeg."""
    fd, aiff_path = tempfile.mkstemp(suffix=".aiff")
    os.close(fd)
    try:
        subprocess.run(
            ["say", "-v", voice, "-r", str(rate), "-o", aiff_path, text],
            check=True, capture_output=True, text=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", aiff_path,
             "-codec:a", "libmp3lame", "-qscale:a", "2", str(mp3_path)],
            check=True, capture_output=True, text=True,
        )
        return True
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or "").strip().splitlines()
        print(f"    synthesis failed: {stderr[-1] if stderr else e}")
        return False
    finally:
        if os.path.exists(aiff_path):
            os.remove(aiff_path)


def synthesize_gtts(text, mp3_path, lang_code):
    try:
        from gtts import gTTS
    except ImportError:
        print("    gTTS is not installed: run `pip install gtts`")
        return False
    try:
        gTTS(text=text, lang=lang_code, slow=False).save(str(mp3_path))
        return True
    except Exception as e:
        print(f"    gTTS failed: {e}")
        return False


def make_audio(text, mp3_path, language_id):
    config = LANGUAGE_CONFIG[language_id]
    if config["voice"]:
        return synthesize_say(text, mp3_path, config["voice"])
    return synthesize_gtts(text, mp3_path, config["lang_code"])


def needs_audio(mp3_path, force):
    if force or not mp3_path.exists():
        return True
    return mp3_path.stat().st_size <= PLACEHOLDER_MAX_BYTES


def generate_consonant_audio(language_id, consonants, force):
    print(f"\n📢 Generating consonant audio for {language_id.upper()}...")
    done = skipped = failed = 0
    for cons in consonants:
        mp3_path = AUDIO_DIR / f"{cons['audioId']}-consonant.mp3"
        if not needs_audio(mp3_path, force):
            skipped += 1
            continue
        if make_audio(cons["native"], mp3_path, language_id):
            done += 1
            print(f"  ✓ {cons['audioId']}")
        else:
            failed += 1
            print(f"  ✗ {cons['audioId']}")
    print(f"  consonants: {done} generated, {skipped} kept, {failed} failed")
    return failed


def generate_sentence_audio(language_id, sentences, force):
    print(f"\n🗣️  Generating sentence audio for {language_id.upper()}...")
    done = skipped = failed = 0
    for category, items in sentences.items():
        for idx, sentence in enumerate(items):
            mp3_path = AUDIO_DIR / f"{language_id}-{category}-{idx}.mp3"
            if not needs_audio(mp3_path, force):
                skipped += 1
                continue
            if make_audio(sentence["native"], mp3_path, language_id):
                done += 1
                print(f"  ✓ {category} ({idx + 1}/{len(items)})")
            else:
                failed += 1
                print(f"  ✗ {category} ({idx + 1}/{len(items)})")
    print(f"  sentences: {done} generated, {skipped} kept, {failed} failed")
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=sorted(LANGUAGE_CONFIG), help="Process just this language")
    parser.add_argument("--force", action="store_true", help="Regenerate files even if they already exist")
    parser.add_argument("--dry-run", action="store_true", help="List what would be generated; write nothing")
    args = parser.parse_args()

    language_ids = [args.only] if args.only else list(LANGUAGE_CONFIG)
    if not args.dry_run:
        require_tools(language_ids)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("🎓 Language Learning App - Audio Generator")
    print("=" * 60)

    total_failed = 0
    for language_id in language_ids:
        print(f"\n{'=' * 60}\nProcessing: {language_id.upper()}\n{'=' * 60}")
        try:
            data = load_language_data(language_id)
        except FileNotFoundError:
            print(f"✗ File not found: {DATA_DIR / (language_id + '.js')}")
            total_failed += 1
            continue

        if args.dry_run:
            pending = [
                p for p in
                [AUDIO_DIR / f"{c['audioId']}-consonant.mp3" for c in data["consonants"]]
                + [AUDIO_DIR / f"{language_id}-{cat}-{i}.mp3"
                   for cat, items in data["sentences"].items() for i in range(len(items))]
                if needs_audio(p, args.force)
            ]
            print(f"would generate {len(pending)} file(s) via "
                  f"{LANGUAGE_CONFIG[language_id]['voice'] or 'gTTS'}")
            continue

        total_failed += generate_consonant_audio(language_id, data["consonants"], args.force)
        total_failed += generate_sentence_audio(language_id, data["sentences"], args.force)

    print(f"\n{'=' * 60}")
    print("✅ Audio generation complete!" if not total_failed else f"⚠️  Finished with {total_failed} failure(s).")
    print(f"📁 Audio files saved to: {AUDIO_DIR}")
    print(f"{'=' * 60}\n")
    if total_failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
