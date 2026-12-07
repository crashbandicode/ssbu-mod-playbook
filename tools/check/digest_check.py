"""Check that docs/DIGEST.md points at real sections and lists every section.

Usage: python3 -I tools/check/digest_check.py <playbook root>

A pointer is `(<file>, "<Section heading>")`, relative to the playbook root.
Every pointer must name an existing file and a heading in it. Every `##` and `###` heading of README.md, of each
docs file except DIGEST.md and of tools/PROVENANCE.md must be named by at
least one pointer; a file with no such heading must be named by at least one
pointer. DIGEST.md must be at most 30 KB. Exit 0 with a one-line summary, or
exit 1 with the list of problems.
"""

import argparse
import re
import sys
from pathlib import Path

DIGEST = 'docs/DIGEST.md'
MAX_BYTES = 30 * 1024
POINTER = re.compile(r'\(([^(),\n]+\.[\w-]+),[ \t]*"([^\n]*?)"\)')
HEADING = re.compile(r'^(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$')
FENCE = re.compile(r'^[ \t]{0,3}(`{3,}|~{3,})')


def headings(text):
    """Return (level, heading text) for each ATX heading outside fenced code."""
    found = []
    fence = None
    for line in text.splitlines():
        m = FENCE.match(line)
        if m:
            marker = m.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        m = HEADING.match(line)
        if m:
            found.append((len(m.group(1)), m.group(2).strip()))
    return found


def pointers(text):
    """Return (file, heading) for each pointer in the digest text."""
    return [(m.group(1), m.group(2)) for m in POINTER.finditer(text)]


def covered_files(root):
    """The files whose ## and ### headings the digest must name."""
    files = [root / 'README.md']
    files += sorted(p for p in (root / 'docs').glob('*.md') if p.name != 'DIGEST.md')
    files.append(root / 'tools' / 'PROVENANCE.md')
    return files


def check(root):
    """Return (problems, summary) for the playbook at root."""
    root = Path(root)
    problems = []
    digest = root / DIGEST
    if not digest.is_file():
        return [f'{DIGEST} is missing'], ''
    size = digest.stat().st_size
    if size > MAX_BYTES:
        problems.append(f'{DIGEST} is {size} bytes, over the {MAX_BYTES}-byte limit')
    found = pointers(digest.read_text(encoding='utf-8'))
    cache = {}

    def file_headings(rel):
        if rel not in cache:
            path = root / rel
            cache[rel] = headings(path.read_text(encoding='utf-8')) if path.is_file() else None
        return cache[rel]

    named = set()
    for rel, heading in found:
        if Path(rel).is_absolute() or not (root / rel).resolve().is_relative_to(root.resolve()):
            problems.append(f'pointer outside the playbook: ({rel}, "{heading}")')
            continue
        known = file_headings(rel)
        if known is None:
            problems.append(f'pointer names a missing file: ({rel}, "{heading}")')
        elif heading not in {text for _, text in known}:
            problems.append(f'pointer names a missing heading: ({rel}, "{heading}")')
        else:
            named.add((rel, heading))
    named_files = {rel for rel, _ in named}
    required = 0
    for path in covered_files(root):
        rel = path.relative_to(root).as_posix()
        if not path.is_file():
            problems.append(f'{rel} is missing')
            continue
        sections = [text for level, text in file_headings(rel) if level in (2, 3)]
        if not sections:
            required += 1
            if rel not in named_files:
                problems.append(f'no pointer names {rel}')
            continue
        for text in dict.fromkeys(sections):
            required += 1
            if (rel, text) not in named:
                problems.append(f'section not listed: ({rel}, "{text}")')
    summary = (f'digest_check: OK, {len(found)} pointers, {required} sections and files listed, '
               f'{DIGEST} {size} bytes (limit {MAX_BYTES})')
    return problems, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('root', help='playbook root')
    args = parser.parse_args(argv)
    problems, summary = check(args.root)
    if problems:
        print(f'digest_check: {len(problems)} problem(s)')
        for problem in problems:
            print(f'- {problem}')
        return 1
    print(summary)
    return 0


if __name__ == '__main__':
    sys.exit(main())
