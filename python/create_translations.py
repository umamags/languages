#!/usr/bin/env python3
"""
Translate English sentences from src/input/*.md into every language in src/data/*.js.

Each markdown file is one category (general.md -> "general"). Its sentences are
bullet lines, for example:

    - How are you?

For each language, a sentence is "already translated" when an entry with the same
English text (trimmed, case-insensitive, trailing punctuation ignored) exists in
that language's file under the same category. Only the missing sentences are sent
to the chosen AI provider (Claude or OpenAI), which returns the native and Hindi (hi)
translations.

New entries are appended to the end of each category, so existing sentence
indices (and therefore existing audio file names) never shift. Only the
"sentences" block of each src/data/<language>.js file is changed; the rest of
the file stays byte-for-byte identical.

Provider: set DEFAULT_PROVIDER below, or override per run with --provider.
  anthropic -> needs ANTHROPIC_API_KEY and the `anthropic` package
  openai    -> needs OPENAI_API_KEY and the `openai` package

Run from the project root:
    python python/create_translations.py --dry-run                  # show what is missing; no API calls, no writes
    python python/create_translations.py                            # translate with DEFAULT_PROVIDER
    python python/create_translations.py --provider openai          # translate with OpenAI this run
    python python/create_translations.py --only tamil --provider anthropic
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

INPUT_DIR = Path("src/input")
DATA_DIR = Path("src/data")

# Which AI provider does the translating: "anthropic" or "openai".
# Change this one line to switch the default; --provider overrides it for a single run.
DEFAULT_PROVIDER = "anthropic"

PROVIDERS = {
    "anthropic": {"model": "claude-sonnet-5-5", "key_env": "ANTHROPIC_API_KEY", "package": "anthropic"},
    "openai": {"model": "gpt-6-luna", "key_env": "OPENAI_API_KEY", "package": "openai"},
}

LANGUAGES = {
    "malayalam": {"name": "Malayalam", "script": (0x0D00, 0x0D7F)},
    "kannada": {"name": "Kannada", "script": (0x0C80, 0x0CFF)},
    "telugu": {"name": "Telugu", "script": (0x0C00, 0x0C7F)},
    "tamil": {"name": "Tamil", "script": (0x0B80, 0x0BFF)},
}
DEVANAGARI = (0x0900, 0x097F)

INDENT_ENTRY = "      "  # entries sit inside "sentences" -> category array
INDENT_CATEGORY = "    "


# ---------------------------------------------------------------- reading input

def normalize(text):
    """Key used to decide whether a sentence is already translated."""
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text.rstrip(".?!").rstrip()


def read_markdown_sentences():
    """Return {category: [english sentence, ...]} in file order, without duplicates."""
    categories = {}
    for md_path in sorted(INPUT_DIR.glob("*.md")):
        category = md_path.stem.lower()
        seen = set()
        sentences = []
        for line in md_path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*[-*]\s+(.*\S)\s*$", line)
            if not m:
                continue
            en = m.group(1)
            key = normalize(en)
            if key in seen:
                continue
            seen.add(key)
            sentences.append(en)
        categories[category] = sentences
    return categories


def load_language_data(language_id):
    """Parse src/data/<language>.js, which is `export default { ...JSON... };`."""
    text = (DATA_DIR / f"{language_id}.js").read_text(encoding="utf-8")
    body = re.sub(r"^\s*export\s+default\s*", "", text).strip().rstrip(";")
    return json.loads(body)


def find_missing(data, md_categories):
    """Return [(category, english), ...] that this language's data does not have yet."""
    existing = data.get("sentences", {})
    missing = []
    for category, sentences in md_categories.items():
        have = {normalize(entry["en"]) for entry in existing.get(category, [])}
        for en in sentences:
            if normalize(en) not in have:
                missing.append((category, en))
    return missing


# ---------------------------------------------------------------- translation

def make_client(provider):
    """Create the SDK client for the chosen provider, or exit with a clear message."""
    info = PROVIDERS[provider]
    if not os.environ.get(info["key_env"]):
        print(f"Error: {info['key_env']} is not set (needed for --provider {provider}).")
        sys.exit(1)
    try:
        if provider == "anthropic":
            import anthropic
            return anthropic.Anthropic()
        import openai
        return openai.OpenAI()
    except ImportError:
        print(f"Error: the {info['package']} package is not installed: run `pip install {info['package']}`.")
        sys.exit(1)


def ask_model(client, provider, system, user):
    """Send one prompt to the provider and return the reply text."""
    model = PROVIDERS[provider]["model"]
    if provider == "anthropic":
        response = client.messages.create(
            model=model,
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(block.text for block in response.content if block.type == "text")
    response = client.chat.completions.create(
        model=model,
        max_completion_tokens=4000,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    return response.choices[0].message.content or ""


def translate_batch(client, provider, language_id, english_sentences):
    """Ask the AI for native + Hindi translations, in order. Returns a list aligned with the input."""
    name = LANGUAGES[language_id]["name"]
    system = (
        f"You translate everyday spoken English into {name} for a beginner's phrasebook. "
        f"Use the natural, colloquial wording a native {name} speaker would use in conversation. "
        f"Write the {name} text only in the {name} script: no Latin letters, no transliteration, "
        "and no words from other scripts. Write the Hindi text only in Devanagari. "
        "Keep the punctuation of the English sentence: do not add a final full stop, "
        "danda (।) or other punctuation the English does not have. "
        "Reply with only a JSON array and nothing else."
    )
    user = (
        f"Translate each English sentence below into {name} (key \"native\") and Hindi (key \"hi\"). "
        "Return a JSON array of objects with exactly these two keys, in the same order, "
        f"with exactly {len(english_sentences)} objects.\n\n"
        + json.dumps(english_sentences, ensure_ascii=False)
    )
    text = ask_model(client, provider, system, user)
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        raise ValueError(f"no JSON array in response: {text[:200]!r}")
    results = json.loads(text[start:end + 1])
    if len(results) != len(english_sentences):
        raise ValueError(f"expected {len(english_sentences)} translations, got {len(results)}")
    return results


def in_range(ch, rng):
    return rng[0] <= ord(ch) <= rng[1]


def is_valid(language_id, result):
    """Reject translations that are empty, mixed-script, or in the wrong script."""
    native = str(result.get("native", "")).strip()
    hindi = str(result.get("hi", "")).strip()
    if not native or not hindi:
        return False
    if re.search(r"[A-Za-z]", native):
        return False
    if not any(in_range(ch, LANGUAGES[language_id]["script"]) for ch in native):
        return False
    if re.search(r"[A-Za-z]", hindi):
        return False
    if not any(in_range(ch, DEVANAGARI) for ch in hindi):
        return False
    return True


# ---------------------------------------------------------------- writing JS

def find_closing(text, open_idx):
    """Index of the bracket that closes the one at open_idx, skipping string contents."""
    opener = text[open_idx]
    closer = {"{": "}", "[": "]"}[opener]
    depth = 0
    in_string = False
    i = open_idx
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced brackets in data file")


def render_entry(entry):
    lines = [
        "{",
        f'{INDENT_ENTRY}  "native": {json.dumps(entry["native"], ensure_ascii=False)},',
        f'{INDENT_ENTRY}  "en": {json.dumps(entry["en"], ensure_ascii=False)},',
        f'{INDENT_ENTRY}  "hi": {json.dumps(entry["hi"], ensure_ascii=False)}',
        f"{INDENT_ENTRY}}}",
    ]
    return "\n".join(lines)


def sentences_span(text):
    """(open, close) indices of the braces of the "sentences" object."""
    key = text.index('"sentences"')
    open_idx = text.index("{", key)
    return open_idx, find_closing(text, open_idx)


def add_entries(text, category, entries):
    """Append entries to one category in the sentences block, creating the category if needed."""
    if not entries:
        return text
    rendered = [render_entry(e) for e in entries]
    open_b, close_b = sentences_span(text)
    block = text[open_b:close_b]
    cat_match = re.search(r'"%s"\s*:\s*\[' % re.escape(category), block)

    if cat_match:
        arr_open = open_b + cat_match.end() - 1
        arr_close = find_closing(text, arr_open)
        last_obj_end = text.rfind("}", arr_open, arr_close)
        if last_obj_end == -1:  # empty array
            body = "\n" + INDENT_ENTRY + (",\n" + INDENT_ENTRY).join(rendered) + "\n" + INDENT_CATEGORY
            return text[:arr_open + 1] + body + text[arr_close:]
        insertion = ",\n" + INDENT_ENTRY + (",\n" + INDENT_ENTRY).join(rendered)
        return text[:last_obj_end + 1] + insertion + text[last_obj_end + 1:]

    # New category: add after the last existing category array.
    last_arr_end = text.rfind("]", open_b, close_b)
    new_cat = (
        f',\n{INDENT_CATEGORY}"{category}": [\n'
        + INDENT_ENTRY + (",\n" + INDENT_ENTRY).join(rendered)
        + f"\n{INDENT_CATEGORY}]"
    )
    return text[:last_arr_end + 1] + new_cat + text[last_arr_end + 1:]


def render_sentences_block(categories):
    """Render the whole sentences object, in the same layout as the data files."""
    parts = []
    for category, entries in categories.items():
        items = ",\n".join(INDENT_ENTRY + render_entry(e) for e in entries)
        parts.append(f'{INDENT_CATEGORY}"{category}": [\n{items}\n{INDENT_CATEGORY}]')
    return "{\n" + ",\n".join(parts) + "\n  }"


def regenerate_language(client, provider, language_id, md_categories):
    """Re-translate every markdown sentence and rewrite the sentences block. All or nothing."""
    name = LANGUAGES[language_id]["name"]
    pairs = [(c, en) for c, sents in md_categories.items() for en in sents]
    print(f"\nRegenerating all {len(pairs)} sentence(s) for {name}...")
    try:
        results = translate_batch(client, provider, language_id, [en for _, en in pairs])
    except Exception as e:
        print(f"  ✗ request failed: {e}")
        return 1

    categories = {c: [] for c in md_categories}
    bad = 0
    for (category, en), result in zip(pairs, results):
        if not is_valid(language_id, result):
            print(f"  ✗ rejected (wrong script or empty): [{category}] {en} -> {result}")
            bad += 1
            continue
        categories[category].append({"native": result["native"].strip(), "en": en, "hi": result["hi"].strip()})
        print(f"  ✓ [{category}] {en} -> {result['native'].strip()}")
    if bad:
        print(f"  not writing {name}: {bad} bad translation(s); the existing file is unchanged")
        return bad

    path = DATA_DIR / f"{language_id}.js"
    text = path.read_text(encoding="utf-8")
    before = json.loads(re.sub(r"^\s*export\s+default\s*", "", text).strip().rstrip(";"))
    open_b, close_b = sentences_span(text)
    updated = text[:open_b] + render_sentences_block(categories) + text[close_b + 1:]

    # Verify: the sentences are exactly what we intended and everything else is unchanged.
    after = json.loads(re.sub(r"^\s*export\s+default\s*", "", updated).strip().rstrip(";"))
    if after["sentences"] != categories or after["consonants"] != before["consonants"] \
            or after["vowels"] != before["vowels"]:
        raise RuntimeError(f"{language_id}: verification failed; not writing")
    path.write_text(updated, encoding="utf-8")
    print(f"  rewrote sentences block in {language_id}.js ({len(pairs)} entries)")
    return 0


def write_language(language_id, additions):
    """Apply additions ({category: [entry, ...]}) to the language file. Verified after writing."""
    path = DATA_DIR / f"{language_id}.js"
    original = path.read_text(encoding="utf-8")
    before = load_language_data(language_id)["sentences"]

    updated = original
    for category, entries in additions.items():
        updated = add_entries(updated, category, entries)

    # Verify: parse the result and check that the old entries are unchanged and the new ones are present.
    after = json.loads(re.sub(r"^\s*export\s+default\s*", "", updated).strip().rstrip(";"))["sentences"]
    for category, items in before.items():
        if after.get(category, [])[:len(items)] != items:
            raise RuntimeError(f"{language_id}: existing entries in '{category}' changed; not writing")
    for category, entries in additions.items():
        if after.get(category, [])[-len(entries):] != entries:
            raise RuntimeError(f"{language_id}: new entries for '{category}' are missing; not writing")

    path.write_text(updated, encoding="utf-8")


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=sorted(LANGUAGES), help="Process just this language")
    parser.add_argument("--dry-run", action="store_true", help="Show what is missing; no API calls, no writes")
    parser.add_argument(
        "--regenerate", action="store_true",
        help="Re-translate ALL sentences from src/input and rewrite each sentences block "
             "(replaces existing translations; default mode only adds missing ones)",
    )
    parser.add_argument(
        "--provider", choices=sorted(PROVIDERS), default=DEFAULT_PROVIDER,
        help=f"AI provider to translate with (default {DEFAULT_PROVIDER}; "
             + ", ".join(f"{p}={info['model']}" for p, info in PROVIDERS.items()) + ")",
    )
    args = parser.parse_args()
    provider = args.provider

    md_categories = read_markdown_sentences()
    if not md_categories:
        print(f"No markdown files found in {INPUT_DIR}")
        sys.exit(1)

    language_ids = [args.only] if args.only else list(LANGUAGES)

    plan = {}
    for language_id in language_ids:
        if args.regenerate:
            plan[language_id] = [(c, en) for c, sents in md_categories.items() for en in sents]
        else:
            plan[language_id] = find_missing(load_language_data(language_id), md_categories)
        print(f"{LANGUAGES[language_id]['name']}: {len(plan[language_id])} sentence(s) to translate")
        for category, en in plan[language_id]:
            print(f"  [{category}] {en}")

    if args.dry_run:
        return
    if not any(plan.values()):
        print("Nothing to translate: every sentence in src/input already exists in each language.")
        return

    print(f"\nProvider: {provider} ({PROVIDERS[provider]['model']})")
    client = make_client(provider)

    failures = 0
    for language_id in language_ids:
        if args.regenerate:
            failures += regenerate_language(client, provider, language_id, md_categories)
            continue
        missing = plan[language_id]
        if not missing:
            continue
        print(f"\nTranslating {len(missing)} sentence(s) into {LANGUAGES[language_id]['name']}...")
        try:
            results = translate_batch(client, provider, language_id, [en for _, en in missing])
        except Exception as e:
            print(f"  ✗ request failed: {e}")
            failures += 1
            continue

        additions = {}
        for (category, en), result in zip(missing, results):
            if not is_valid(language_id, result):
                print(f"  ✗ rejected (wrong script or empty): [{category}] {en} -> {result}")
                failures += 1
                continue
            additions.setdefault(category, []).append(
                {"native": result["native"].strip(), "en": en, "hi": result["hi"].strip()}
            )
            print(f"  ✓ [{category}] {en} -> {result['native'].strip()}")

        if additions:
            write_language(language_id, additions)
            print(f"  wrote {sum(len(v) for v in additions.values())} entr(y/ies) to {language_id}.js")

    if failures:
        print(f"\nFinished with {failures} problem(s). Fix them and re-run; finished languages are skipped.")
        sys.exit(1)
    print("\nDone. Run python/generate_audio.py to create audio for the new sentences.")


if __name__ == "__main__":
    main()
