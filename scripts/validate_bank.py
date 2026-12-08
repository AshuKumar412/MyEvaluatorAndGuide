"""Validate seed question bank: structure, duplicates, answer validity, and arithmetic check."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.importer import compute_question_hash

SEED_DIR = ROOT / "data" / "seed"


def validate_all() -> tuple[int, list[str]]:
    errors: list[str] = []
    seen_hashes: set[str] = set()
    total_questions = 0

    for json_file in sorted(SEED_DIR.glob("*.json")):
        if json_file.name == "syllabus.json":
            continue
        data = json.loads(json_file.read_text(encoding="utf-8"))
        for idx, q in enumerate(data):
            total_questions += 1
            for req in ("subject", "topic", "qtype", "difficulty", "question", "options", "correct", "explanation"):
                if req not in q:
                    errors.append(f"{json_file.name}[{idx}]: missing '{req}'")
            opts = q.get("options", [])
            corr = q.get("correct", [])
            if q.get("qtype") in ("mcq_single", "mcq_multi"):
                if len(opts) < 2:
                    errors.append(f"{json_file.name}[{idx}]: fewer than 2 options")
                if len({o.lower() for o in opts}) != len(opts):
                    errors.append(f"{json_file.name}[{idx}]: duplicate options in '{q.get('question')}'")
                letters = [chr(65 + i) for i in range(len(opts))]
                for c in corr:
                    if c not in letters:
                        errors.append(f"{json_file.name}[{idx}]: invalid correct '{c}'")

            h = compute_question_hash(q.get("question", ""), opts)
            if h in seen_hashes:
                errors.append(f"{json_file.name}[{idx}]: duplicate question hash -> {q.get('question')[:60]}")
            seen_hashes.add(h)

            # Programmatic arithmetic verification for "What is P% of B?"
            m = re.match(r"^What is (\d+)% of (\d+)\?$", q.get("question", ""))
            if m:
                p, b = int(m.group(1)), int(m.group(2))
                expected = str(int(b * p / 100))
                if opts[0] != expected:
                    errors.append(f"{json_file.name}[{idx}]: arithmetic mismatch expected {expected}, got {opts[0]}")

    return total_questions, errors


if __name__ == "__main__":
    total, errs = validate_all()
    print(f"Validated {total} seed questions. Errors: {len(errs)}")
    if errs:
        for e in errs[:20]:
            print(" -", e)
        sys.exit(1)
