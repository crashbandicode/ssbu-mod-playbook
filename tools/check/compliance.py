"""Fill in the machine-checkable rows of docs/CHECKLIST.md for a plugin repo.

Usage:
  compliance.py <plugin repo> [--nro <file>] [--base <ref>] [--trace <design.md>]... [--out report.md]

Prints one Markdown table, `Requirement | Tag | Result | Evidence`. Rows a
machine can verify get `pass` or `fail` with what was read; the others are
printed as `agent` for the agent to complete with evidence or `N/A: reason`.
Exit status 1 when a mandatory machine row fails. Read-only.
Advisory rows, including docs MP4 encoding, can carry result `note`.
Advisory rows never make the check fail.

--base <ref>: the commit the branch started from. Every user-facing refusal
the branch adds (a string literal that refuses or restricts, e.g. "Turn X on
to ...", "unavailable", "only when") must carry `// restriction: <ID>` on its
line or the 3 lines above, and <ID> must be approved in docs/RESTRICTIONS.md.
--trace <file>: a design report whose requirement-trace table maps each of the
operator's clauses to tests. For tests outside the checked repository, name the
repository and pinned commit and link a tracked local receipt for those tests.

The 13.0.5 startup row is a source heuristic. Confirm boot order and the
compared value by reading the code. Import aliases and function pointers can
hide a call, and the heuristic cannot prove that a native version query's
result is the value compared."""
import argparse
from datetime import date
import fnmatch
from fractions import Fraction
import hashlib
from html.parser import HTMLParser
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

# opt-level "z" is allowed when measured (CHECKLIST: resident, the stack analysis on the "z" ELF, a timed Eden run;
# TrainingRooms rc.8 R6, 2026-11-11).
RELEASE_PROFILE = {'opt-level': ('"s"', '"z"'), 'lto': ('true',), 'codegen-units': ('1',), 'panic': ('"abort"',)}
DIAG_MARKERS = (b'diag.txt', b'standin')
SCRIPT_SUFFIXES = {'.py', '.ps1', '.psm1', '.sh', '.bash', '.cmd', '.bat'}
# A command that mounts, unmounts, ejects or powers off a disk, written as a
# shell line or as an argv list ('/usr/bin/udisksctl', 'unmount'). The user
# connects and disconnects the Switch; a script never does.
CARD_COMMANDS = re.compile(
    r"udisksctl['\"]?\s*,?\s*['\"]?(?:mount|unmount|power-off)\b"
    r"|\bgio['\"]?\s*,?\s*['\"]?mount\b"
    r"|\bumount\b"
    r"|\beject['\"]?\s*,?\s*['\"]?(?:-|/dev/)"
    r"|(?:^|[;&|(]\s*|\bsudo\s+)mount\s+(?:-|/dev/)")
# A string literal that refuses or restricts what the user asked for. Restrictions
# need the operator's approval (WORKFLOW: workarounds and restrictions), so a branch
# that adds one must cite an approved entry of docs/RESTRICTIONS.md.
REFUSAL = re.compile(
    r'"[^"\n]*(?:\bturn\b[^"\n]{0,40}\bon\b|\bunavailable\b|\bnot available\b|\brefus\w*'
    r"|\bcan't\b|\bcannot\b|\bcan not\b|\bonly (?:when|while|in|with|after|before)\b"
    r'|\brequires?\b|\bnot allowed\b|\bblocked\b|\bdisabled\b'
    # Scope limits phrased positively ("Combos work in Training", 2026-11-05) and waits imposed on the user.
    r'|\b(?:works?|available|allowed)\s+(?:only\s+)?(?:in|on|with|while|after|during)\b|\bwait\s+for\b'
    r')[^"\n]*"', re.I)
RESTRICTION_TAG = re.compile(r'restriction:\s*([A-Za-z0-9_.\-]+)')
APPROVED_EMPTY = {'', '-', 'pending', 'no', 'not yet', 'tbd'}
AGENT_ROWS = [
    ('Gates run: test, clippy -D warnings, no-default-features, skyline release, diag build', 'M'),
    ('Fixes: root cause fixed, or each workaround approved by the operator before it shipped and listed with its date', 'M'),
    ('Card scan for the site (and vtable slot) over a dated card copy', 'M'),
    ('Hook sharing or chaining; both stand-in modes and load orders in Eden', 'C'),
    ('Hook after the prologue or the function called instead', 'M'),
    ('Hooks never block on a lock a plugin thread can hold: lock-reach test passing (fails on a seeded violation), or why none applies', 'M'),
    ('Shipped NRO writes only its install line (plus a logging plugin\'s data files)', 'M'),
    ('Online: read-only rules reviewed hook by hook', 'C'),
    ('Online: replay A/B with the desync detector identical', 'C'),
    ('Online: two consoles past the changed path, desync_seen=0 at the same frame', 'C'),
    ('Eden: claim written and released, also after a failed run', 'M'),
    ('Eden: at most two instances per host (Ally second slot proposed, not yet run); MemAvailable >= 10 GiB first, 9 GiB second; not profile a or :61', 'M'),
    ('Eden: profile copy with hard-linked game content; only the copy changed', 'M'),
    ('Copies: byte-identical files linked, differing or written-in-place files copied', 'M'),
    ('Disk: one target dir per source copy (never shared between copies), cargo home shared per host and toolchain, df checked (>= 40 GB), finished build products deleted with a manifest', 'M'),
    ('Eden: waits gated on a log line or screenshot check', 'M'),
    ('Eden: test run plays a runner dry-run before Up (recorded segments + sha256, automated gates, per-row receipts, rows chained on end state); manual input only to build a missing segment', 'M'),
    ('Eden: rows grouped into as few boots as hosts/builds allow; a failed row is fixed or deferred on the same boot; per-run RESULTS.md <= 20 lines, compliance once per phase', 'M'),
    ('Eden: failed precondition aborted and retried under the next label', 'M'),
    ('Eden: game-side facts from guest tracing (persistent trace.* points or the one-shot tracepoint) on a run already happening; diag rebuild or extra trace boot only with a stated reason', 'M'),
    ('Eden: profile restored, temp files removed, host released', 'M'),
    ('Eden: the run\'s copies pruned at Down once its files were in out/ (the Prune line); Up refused below 60 GB free', 'M'),
    ('Eden: console.log searched for panic/abort/crash; run.json and memory.peak kept', 'M'),
    ('Every local command under the memory and time guard', 'M'),
    ('Evidence doc states run labels, build, what was done, what the log showed', 'M'),
    ('Demo caption gives date and build; clip shows start, action and result', 'M'),
    ('No operator quotes, no claims beyond the tests', 'M'),
    ('Handoff file current (branch, commit, evidence, live state, next commands)', 'M'),
    ('Release: version bump, annotated tag, assets verified by anonymous download', 'C'),
    ('Release: rebuild of the tag byte-identical to the released NRO', 'C'),
    ('Card: MTP preflight, rollback copy, readbacks, receipts not re-run', 'C'),
    ('Card: the user connected and disconnected it; the agent never mounted, unmounted, ejected or remounted it, nor started or stopped DBI', 'M'),
    ('Nothing pushed, tagged or written to the card without the operator\'s order', 'M'),
    ('Model/effort gate and watcher per the routing authority', 'M'),
]


def read(path):
    try:
        return path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''


def section(text, name):
    """The body of a TOML table `[name]` (crude, enough for Cargo.toml)."""
    match = re.search(rf'^\[{re.escape(name)}\]\s*$(.*?)(?=^\[|\Z)', text, re.M | re.S)
    return match.group(1) if match else ''


def toml_value(body, key):
    match = re.search(rf'^\s*{re.escape(key)}\s*=\s*(.+?)\s*(#.*)?$', body, re.M)
    return match.group(1).strip() if match else None


def card_commands(paths, base):
    """`file:line` of every script line (comment lines skipped) that would
    mount, unmount, eject or power off a disk."""
    hits = []
    for path in paths:
        if path.suffix.lower() not in SCRIPT_SUFFIXES or not path.is_file():
            continue
        for number, line in enumerate(read(path).splitlines(), 1):
            code = line.strip()
            if code.startswith(('#', '//', '::')) or code.upper().startswith('REM '):
                continue
            if CARD_COMMANDS.search(code):
                hits.append(f'{path.relative_to(base)}:{number}')
    return hits


def git(repo, *args):
    try:
        done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, encoding='utf-8',
                              timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def changed_lines(repo, base, suffix='.rs'):
    """(added, removed): (path, line number, text) of every line `base...HEAD` adds (numbered in HEAD's file) and removes
    (numbered in the merge base's file) in files ending in `suffix`; None when git can't produce the diff."""
    diff = git(repo, 'diff', '--unified=0', '--no-color', '--no-ext-diff', f'{base}...HEAD', '--',
               f'*{suffix}')
    if diff is None:
        return None
    added, removed, old_path, path, old_number, number = [], [], None, None, 0, 0
    for line in diff.splitlines():
        if line.startswith('--- '):
            old_path = line[6:] if line.startswith('--- a/') else None
        elif line.startswith('+++ '):
            path = line[6:] if line.startswith('+++ b/') else None
        elif line.startswith('@@'):
            match = re.search(r'-(\d+)(?:,\d+)? \+(\d+)', line)
            old_number, number = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
        elif line.startswith('+') and path:
            added.append((path, number, line[1:]))
            number += 1
        elif line.startswith('-') and old_path:
            removed.append((old_path, old_number, line[1:]))
            old_number += 1
    return added, removed


def added_lines(repo, base, suffix='.rs'):
    """(path, line number, text) of every line `base...HEAD` adds to a file ending in
    `suffix`; None when git can't produce the diff (unknown base)."""
    changed = changed_lines(repo, base, suffix)
    return None if changed is None else changed[0]


def is_test_path(path):
    parts = Path(path).parts
    name = Path(path).name
    return 'tests' in parts or name in ('tests.rs', 'test.rs') or name.endswith(('_tests.rs', '_test.rs'))


def approved_restrictions(repo):
    """IDs of docs/RESTRICTIONS.md table rows whose last column records an approval."""
    approved = set()
    for line in read(repo / 'docs' / 'RESTRICTIONS.md').splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if not line.lstrip().startswith('|') or len(cells) < 2 or set(cells[0]) <= set('-: '):
            continue
        ident = cells[0].strip('`* ')
        if ident.lower() in ('id', '') or cells[-1].strip('`* ').lower() in APPROVED_EMPTY:
            continue
        approved.add(ident)
    return approved


def test_lines(lines):
    """1-based line numbers inside `#[cfg(test)]` items (an in-file `mod tests { … }` or a test fn), by brace depth."""
    inside, i = set(), 0
    while i < len(lines):
        if '#[cfg(test)]' not in lines[i]:
            i += 1
            continue
        start, depth, opened = i, 0, False
        while i < len(lines):
            depth += lines[i].count('{') - lines[i].count('}')
            opened = opened or '{' in lines[i]
            i += 1
            if opened and depth <= 0:
                break
        inside.update(range(start + 1, i + 1))
    return inside


def git_show(repo, ref, path):
    """The file at `ref` as written (`git()` strips), or None."""
    try:
        done = subprocess.run(['git', '-C', str(repo), 'show', f'{ref}:{path}'], capture_output=True, encoding='utf-8',
                              timeout=30, check=False)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def refusal_line(path, number, text, lines):
    """The refusal literals on a source line the refusal row counts, or []: comment lines, assertions, test files and
    `#[cfg(test)]` items (by `lines`, the line's own file) hold none."""
    code = text.strip()
    if code.startswith(('//', '/*', '*')) or is_test_path(path) or not REFUSAL.search(code) \
            or re.match(r'(?:debug_)?assert(?:_eq|_ne)?!', code) or number in test_lines(lines):
        return []
    return [m.group(0) for m in REFUSAL.finditer(code)]


def new_refusals(repo, base):
    """Each refusal string the branch adds, with the restriction ID it cites (or None).
    Comment lines, assertions, test files and `#[cfg(test)]` items are skipped. None when the diff can't be read.

    A refusal is new when its text is (2026-11-11, TrainingRooms rc.8: a by-reference change re-reported two unchanged
    "…refused before the native request" calls). The lines the branch removes that count under the same rules, read in
    the merge base's files, give each literal a budget; an added line whose every refusal literal still has budget uses
    one each and adds no refusal: a touched call (`f(b, "…")` to `f(&b, "…")`) or one moved between files. A removed
    comment or assertion gives none, nor does a base file git can't show (fails closed). A further copy of an existing
    message is new. Moving a message from one feature to another reads as a move: the row's text check can't tell
    them apart, the review does."""
    changed = changed_lines(repo, base)
    if changed is None:
        return None
    added, removed = changed
    merge_base = git(repo, 'merge-base', base, 'HEAD') or base
    budget, base_files = {}, {}
    for path, number, text in removed:
        if path not in base_files:
            shown = git_show(repo, merge_base, path)
            base_files[path] = shown.splitlines() if shown is not None else None
        if base_files[path] is None:
            continue
        for literal in refusal_line(path, number, text, base_files[path]):
            budget[literal] = budget.get(literal, 0) + 1
    hits, files = [], {}
    for path, number, text in added:
        if path not in files:
            files[path] = read(repo / path).splitlines()
        literals = refusal_line(path, number, text, files[path])
        if not literals:
            continue
        if all(budget.get(literal, 0) > 0 for literal in literals):
            for literal in literals:
                budget[literal] -= 1
            continue
        lines = files[path]
        window = lines[max(0, number - 4):number] if lines else [text]
        tags = [m.group(1) for line in window for m in [RESTRICTION_TAG.search(line)] if m]
        hits.append((f'{path}:{number}', text.strip()[:90], tags[-1] if tags else None))
    return hits


TRACE_METADATA = {
    'repository': ('repository', 'repo'),
    'commit': ('commit', 'git commit', 'revision'),
    'receipt': ('receipt', 'receipts', 'test receipt', 'test receipts'),
}
GIT_PIN = re.compile(r'[0-9a-fA-F]{40}|[0-9a-fA-F]{64}')


def table_cells(line):
    return [cell.strip() for cell in line.strip().removeprefix('|').removesuffix('|').split('|')]


def trace_entries(text):
    """Read requirement trace tables, retaining optional evidence columns."""
    lines = text.splitlines()
    for i, header in enumerate(lines[:-1]):
        if not header.lstrip().startswith('|'):
            continue
        cells = [cell.lower() for cell in table_cells(header)]
        test_col = next((k for k, c in enumerate(cells) if c in ('test', 'tests', 'test(s)')), None)
        if test_col is None:
            test_col = next((k for k, c in enumerate(cells)
                             if 'test' in c and c not in TRACE_METADATA['receipt']), None)
        clause_col = next((k for k, c in enumerate(cells) if 'clause' in c or 'operator' in c), None)
        if test_col is None or clause_col is None \
                or not re.fullmatch(r'\|?[\s:\-|]+\|?', lines[i + 1].strip()):
            continue
        metadata = {key: next((j for j, cell in enumerate(cells) if cell in aliases), None)
                    for key, aliases in TRACE_METADATA.items()}
        for line in lines[i + 2:]:
            if not line.lstrip().startswith('|'):
                break
            row = table_cells(line)

            def field(index):
                return row[index] if index is not None and index < len(row) else ''

            names = [name.split('(')[0].strip() for name in re.findall(r'`([^`]+)`', field(test_col))]
            pins = {key: field(index) for key, index in metadata.items()}
            yield field(clause_col), names, pins if pins['repository'] or pins['commit'] else {}


def trace_tables(text):
    """Legacy local clause/test view used by existing callers."""
    return [(clause, [name.split('::')[-1] for name in names])
            for clause, names, _ in trace_entries(text)]


def committed_trace_receipt(repo, trace, target):
    """Verify the linked path itself is a regular file from this checkout's HEAD."""
    try:
        url = urlsplit(target)
        relative = unquote(url.path)
        if not relative or url.scheme or url.netloc or url.query or url.fragment \
                or re.search(r'(?:^/|^[A-Za-z]:|\\|\x00)', relative):
            return None
        components = iter(Path(relative).parts)
        for component in components:
            if component != '..':
                break
        if '..' in components:  # Do not silently erase a checkout-only intermediate path.
            return None
        root = repo.resolve()
        path = Path(os.path.abspath(trace.parent / relative))
        name = path.relative_to(root).as_posix()
        if path.resolve(strict=True) != path or not path.is_file():
            return None
    except (OSError, ValueError, RuntimeError):
        return None
    entry = git(repo, 'ls-tree', 'HEAD', '--', f':(literal){name}')
    if not entry or not re.match(r'^100(?:644|755) blob [0-9a-f]+\t', entry):
        return None
    committed = git_show(repo, 'HEAD', name)
    return (path, committed) if committed and read(path) == committed else None


def receipt_results(body):
    """Read the identity and recorded results, excluding Markdown examples."""
    body = re.sub(r'<!--.*?(?:-->|$)', '', body, flags=re.S)
    body = re.sub(r'^[ ]{0,3}(\x60{3,}|~{3,})[^\n]*\n.*?(?:^[ ]{0,3}\1[ ]*$|\Z)',
                  '', body, flags=re.M | re.S)
    lines = [line for line in body.splitlines() if not line.startswith(('    ', '\t'))]
    actual = '\n'.join(lines)
    repos = re.findall(r'^Repository:[ \t]*([^\s]+)[ \t]*$', actual, re.M)
    pins = re.findall(r'^Commit:[ \t]*([0-9a-fA-F]{40}|[0-9a-fA-F]{64})[ \t]*$', actual, re.M)
    results = {}
    for i, heading in enumerate(lines[:-1]):
        if not heading.lstrip().startswith('|') or table_cells(heading)[:2] != ['Test', 'Result']:
            continue
        divider = table_cells(lines[i + 1])
        if not divider or not all(re.fullmatch(r':?-{3,}:?', cell) for cell in divider):
            continue
        for line in lines[i + 2:]:
            if not line.lstrip().startswith('|'):
                break
            cells = table_cells(line)
            if len(cells) >= 2 and re.fullmatch(r'\x60[A-Za-z_][\w.:-]*\x60', cells[0]):
                results.setdefault(cells[0][1:-1], set()).add(cells[1])
    return repos, pins, results


def qualified_trace_evidence(repo, trace, names, metadata, report_dir):
    repository = metadata['repository'].strip('`')
    commit = metadata['commit'].strip('`').lower()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository) or not GIT_PIN.fullmatch(commit):
        return ['external tests need an owner/repository and a pinned Git commit'], []
    if any(not re.fullmatch(r'[A-Za-z_][\w.:-]*', name) or name.lower() in APPROVED_EMPTY
           for name in names):
        return ['external test evidence needs a named test'], []

    results, links = {}, []
    for angled, plain in re.findall(r'\[[^\]\n]+\]\(\s*' + MARKDOWN_DEST, metadata['receipt']):
        target = angled or plain
        receipt = committed_trace_receipt(repo, trace, target)
        if receipt is None:
            continue
        path, body = receipt
        repos, pins, recorded = receipt_results(body)
        if repos != [repository] or len(pins) != 1 or pins[0].lower() != commit:
            return [f'committed receipt does not corroborate {repository}@{commit}'], []
        for name, statuses in recorded.items():
            results.setdefault(name, set()).update(statuses)
        try:
            href = quote(Path(os.path.relpath(path, report_dir)).as_posix(), safe='/')
        except ValueError:
            href = path.as_uri()  # Windows report on a different drive.
        links.append(f'{repository}@{commit} [committed receipt](<{href}>)')
    if not links:
        return ['external tests need a linked, locally committed receipt'], []
    missing = [name for name in names if results.get(name) != {'PASS'}]
    if missing:
        return [f'committed receipts do not prove `{name}` passed' for name in missing], []
    return [], links


def defined_tests(repo):
    """Every `fn name` in the repo's Rust sources and `def name` in its Python tools."""
    names = set()
    for path in list(repo.glob('src/**/*.rs')) + list(repo.glob('tests/**/*.rs')) \
            + list(repo.glob('crates/**/*.rs')) + list(repo.glob('tools/**/*.py')):
        names.update(re.findall(r'\b(?:fn|def)\s+([A-Za-z_]\w*)', read(path)))
    return names


VIDEO_ATTRIBUTES = {'autoplay', 'muted', 'loop', 'playsinline', 'controls'}
FORGE_MEDIA_BLOB = re.compile(r'https://[^/?#@\s]+/[^/?#\s]+/[^/?#\s]+/media/blob/([0-9a-fA-F]{40})')
MARKDOWN_DEST = r'(?:<([^>\n]+)>|([^\s)]+))'


class MediaEmbeds(HTMLParser):
    def __init__(self, markdown):
        super().__init__()
        self.videos = []
        self.images = []
        # Examples and disabled snippets are not publication embeds.
        markdown = re.sub(r'<!--.*?(?:-->|\Z)', '', markdown, flags=re.S)
        markdown = re.sub(r'^[ ]{0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^[ ]{0,3}\1[ ]*$|\Z)',
                          '', markdown, flags=re.M | re.S)
        markdown = re.sub(r'(`+)[^`\n]*\1', '', markdown)
        self.feed(markdown)
        for match in re.finditer(r'!\[[^\]\n]*\]\(\s*' + MARKDOWN_DEST, markdown):
            self.images.append(match[1] or match[2])
        refs = {m[1].casefold(): m[2] or m[3] for m in
                re.finditer(r'^\s{0,3}\[([^\]\n]+)\]:\s*' + MARKDOWN_DEST, markdown, re.M)}
        for match in re.finditer(r'!\[([^\]\n]+)\](?:\[([^\]\n]*)\]|(?!\(|\[))', markdown):
            key = (match[2] or match[1]).casefold()
            if key in refs:
                self.images.append(refs[key])

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'video':
            self.videos.append(attributes)
        elif tag == 'img' and attributes.get('src'):
            self.images.append(attributes['src'])


def media_path(repo, document, source, suffix, *, committed=False):
    if not source:
        return None
    try:
        url = urlsplit(source)
        path = unquote(url.path)
        if '\0' in path:
            return None
        joined = document.parent / path
        # Git looks up the URL's path in HEAD, not the destination of a worktree symlink.
        target = Path(os.path.abspath(joined)) if committed else joined.resolve()
    except (ValueError, OSError, RuntimeError):
        return None
    if url.scheme or url.netloc or url.path.startswith('/') or not target.is_relative_to(repo):
        return None
    return target if target.suffix.lower() == suffix else None


def committed_file_oid(repo, target):
    rel = target.relative_to(repo).as_posix()
    listing = git(repo, 'ls-tree', '-z', 'HEAD', '--', rel) or ''
    for entry in listing.split('\0'):
        metadata, separator, name = entry.partition('\t')
        parts = metadata.split()
        if (separator and name == rel and len(parts) == 3
                and parts[0] in ('100644', '100755') and parts[1] == 'blob'):
            return parts[2]
    return None


def forge_media_base(repo):
    """The HTTPS media endpoint of this repository, for HTTPS and SSH origins."""
    remote = git(repo, 'remote', 'get-url', 'origin') or ''
    if '://' not in remote:
        scp = re.fullmatch(r'(?:[^@/:]+@)?([^/:]+):(.+)', remote)
        if not scp:
            return None
        remote = f'ssh://{scp[1]}/{scp[2]}'
    try:
        url = urlsplit(remote)
        if url.scheme not in ('https', 'ssh') or not url.hostname or url.query or url.fragment:
            return None
        host = url.hostname
        if ':' in host:
            host = f'[{host}]'
        if url.scheme == 'https' and url.port not in (None, 443):
            host += f':{url.port}'
    except ValueError:
        return None
    path = url.path.rstrip('/').removesuffix('.git')
    return f'https://{host}{path}/media/blob/' if re.fullmatch(r'/[^/]+/[^/]+', path) else None


def committed_mp4_paths(repo):
    paths = {}
    listing = git(repo, 'ls-tree', '-r', '-z', 'HEAD', '--', 'docs/media/') or ''
    for entry in listing.split('\0'):
        metadata, separator, name = entry.partition('\t')
        parts = metadata.split()
        if (separator and len(parts) == 3 and parts[0] in ('100644', '100755')
                and parts[1] == 'blob' and name.startswith('docs/media/') and name.endswith('.mp4')):
            paths.setdefault(parts[2], []).append(repo / name)
    return paths


def gif_info(path):
    try:
        from PIL import Image
    except ImportError:
        return None
    with Image.open(path) as image:
        if image.format != 'GIF':
            raise ValueError('not a GIF image')
        width, frames = image.width, image.n_frames
        duration = 0
        for frame in range(frames):
            image.seek(frame)
            duration += image.info.get('duration', 0)
    return width, duration / 1000, frames


def mp4_faststart(path):
    """Check that the top-level moov (metadata) atom precedes the media data."""
    with path.open('rb') as stream:
        end = stream.seek(0, 2)
        start = 0
        metadata = False
        while start + 8 <= end:
            stream.seek(start)
            size, atom = struct.unpack('>I4s', stream.read(8))
            header = 8
            if size == 1:
                extended = stream.read(8)
                if len(extended) != 8:
                    return False
                size, = struct.unpack('>Q', extended)
                header = 16
            elif size == 0:
                size = end - start
            if size < header or start + size > end:
                return False
            if atom == b'mdat':
                return metadata
            metadata |= atom == b'moov'
            start += size
    return False


def mp4_info(path):
    try:
        probe = subprocess.run(
            ['ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-f', 'mov',
             '-show_entries', 'stream=codec_type,codec_name,pix_fmt,width,height,avg_frame_rate:format=duration',
             '-of', 'json', str(path)], capture_output=True, text=True, check=True, timeout=20)
    except FileNotFoundError:
        return None
    facts = json.loads(probe.stdout)
    videos = [stream for stream in facts['streams'] if stream['codec_type'] == 'video']
    if len(videos) != 1:
        raise ValueError('expected one video stream')
    video = videos[0]
    return {'codec': video.get('codec_name'), 'pix_fmt': video.get('pix_fmt'),
            'width': video.get('width'), 'height': video.get('height'),
            'fps': float(Fraction(video['avg_frame_rate'])),
            'seconds': float(facts['format']['duration']),
            'audio': any(stream['codec_type'] == 'audio' for stream in facts['streams']),
            'faststart': mp4_faststart(path)}


def blob_mp4_info(repo, oid):
    with tempfile.TemporaryDirectory() as tmp:
        clip = Path(tmp) / 'clip.mp4'
        with clip.open('wb') as stream:
            subprocess.run(['git', '-C', str(repo), 'cat-file', 'blob', oid], stdout=stream,
                           stderr=subprocess.PIPE, check=True, timeout=30)
        return mp4_info(clip)


def check_media(repo, readme, rows, row):
    readme_path = repo / 'README.md'
    readme_media = MediaEmbeds(readme)
    gifs = set((repo / 'docs' / 'media').glob('*.gif'))
    previews = [path for source in readme_media.images
                if (path := media_path(repo, readme_path, source, '.gif')) and path.is_file()]
    gifs.update(previews)
    committed_previews = [path for source in readme_media.images
                          if (path := media_path(repo, readme_path, source, '.gif', committed=True))
                          and committed_file_oid(repo, path)]
    readme_video = False
    mp4s = {}
    blob_paths = None
    forge_base = forge_media_base(repo)
    video_count = 0
    video_pages = 0
    video_failed = False
    documents = [(readme_path, readme_media)]
    for document in sorted((repo / 'docs').rglob('*.md')):
        text = read(document)
        if '<video' in text.lower():
            documents.append((document, MediaEmbeds(text)))
    for document, media in documents:
        video_count += len(media.videos)
        video_pages += bool(media.videos)
        for number, attrs in enumerate(media.videos, 1):
            source = attrs.get('src')
            target = media_path(repo, document, source, '.mp4', committed=True)
            oid = committed_file_oid(repo, target) if target is not None else None
            blob = FORGE_MEDIA_BLOB.fullmatch(source or '')
            if blob and forge_base and source[:blob.start(1)] == forge_base:
                if blob_paths is None:
                    blob_paths = committed_mp4_paths(repo)
                oid = blob[1].lower()
                target = next(iter(blob_paths.get(oid, ())), None)
            present = target is not None and oid is not None
            missing = VIDEO_ATTRIBUTES - attrs.keys()
            video_failed |= not present
            if document == readme_path:
                readme_video |= present
            if present:
                mp4s[target] = oid
                if missing:
                    rows.append((f'{document.relative_to(repo)} video {number}: embed attributes', 'E', 'note',
                                 'missing ' + ', '.join(sorted(missing)) +
                                 '; controls lets a viewer press play when autoplay is blocked'))
            else:
                row(f'{document.relative_to(repo)} video {number}: MP4 embed', 'M', False,
                    "src must be a relative path to a committed MP4 or this repository's forge media blob URL of an MP4 committed under docs/media/")

    if video_count and not video_failed:
        row('Docs videos resolve to a committed MP4', 'M', True,
            f'{video_count} video embed(s) in {video_pages} page(s)')
    row('README has a demo, build commands and a license line', 'M',
        (readme_video or bool(committed_previews)) and 'cargo skyline build' in readme and 'license' in readme.lower(),
        'README.md; use an MP4 video embed that resolves or a committed image-only GIF preview')
    for gif in sorted(gifs):
        name = f'GIF {gif.name}: animated, 1280 wide, under 10 s'
        try:
            info = gif_info(gif)
        except (OSError, ValueError, EOFError) as error:
            row(name, 'M', False, f'{gif.relative_to(repo)}: unreadable GIF ({type(error).__name__})')
            continue
        if info is None:
            rows.append((name, 'M', 'agent', 'Pillow missing; check by hand'))
            continue
        width, seconds, frames = info
        rate = frames / seconds if seconds else 0
        row(name, 'M', width == 1280 and 0 < seconds < 10 and frames > 1,
            f'{width} px, {seconds:.2f} s, {frames} frames ({rate:.1f} updates/s)')
    if gifs:
        rows.append(('GIF previews are for image-only surfaces; motion is smooth (12 fps gameplay, 10 fps menus), never keyframe-only',
                     'M', 'agent', 'Review the capture cadence and playback; GIFs can merge held frames'))

    for clip in sorted(mp4s):
        name = f'MP4 {clip.relative_to(repo).as_posix()}: publication encoding'
        try:
            info = blob_mp4_info(repo, mp4s[clip])
        except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError, subprocess.SubprocessError) as error:
            rows.append((name, 'E', 'note', f'cannot inspect MP4 ({type(error).__name__})'))
            continue
        if info is None:
            rows.append((name, 'E', 'agent', 'ffprobe missing; check by hand'))
            continue
        zoom = clip.name.endswith('-zoom.mp4')
        departures = []
        if not zoom and (info['width'], info['height']) != (1280, 720):
            departures.append('size')
        if info['codec'] != 'h264':
            departures.append('codec')
        if info['pix_fmt'] != 'yuv420p':
            departures.append('pixel format')
        if not 0 < info['seconds'] <= 10:
            departures.append('length')
        if not info['fps'] > 0:
            departures.append('frame rate')
        if info['audio']:
            departures.append('audio track')
        if not info['faststart']:
            departures.append('no fast start')
        facts = (f"{info['codec']} {info['pix_fmt']}, {info['width']}×{info['height']}, "
                 f"{info['seconds']:.3f} s, {info['fps']:g} fps, "
                 f"{'audio' if info['audio'] else 'no audio'}, "
                 f"{'faststart' if info['faststart'] else 'moov must precede mdat'}")
        evidence = f'close-up, {facts}; check that the detail is readable' if zoom else facts
        if departures:
            evidence += '; differs from the guidance: ' + ', '.join(departures)
        rows.append((name, 'E', 'note' if zoom or departures else 'pass', evidence))
    if mp4s:
        rows.append(('MP4 clips are legible and show the effect (main clips about 1280×720; close-ups at a readable size)',
                     'E', 'agent', 'Watch each clip; docs/GIFS.md'))


def find_nro(repo, given):
    """The shipped NRO: --nro, else the newest release NRO under dist/, else
    the last build in target/ (which may be a diag build; the row says so)."""
    if given:
        return Path(given)
    for pattern in ('dist/**/release/*.nro', 'dist/*.nro',
                    'target/aarch64-skyline-switch/release/*.nro'):
        found = [f for f in repo.glob(pattern) if 'diag' not in str(f.relative_to(repo))]
        if found:
            return max(found, key=lambda f: f.stat().st_mtime)
    return None


def nro_facts(path):
    data = path.read_bytes()
    if data[0x10:0x14] != b'NRO0':
        return None
    text, ro, rw = (struct.unpack_from('<II', data, 0x20 + 8 * i)[1] for i in range(3))
    bss = struct.unpack_from('<I', data, 0x38)[0]
    # Whole-word matches only: `standin` inside `outstanding` (a common log word) is not a marker.
    markers = [m.decode() for m in DIAG_MARKERS if re.search(rb'(?<![A-Za-z])' + re.escape(m) + rb'(?![A-Za-z])', data)]
    return hashlib.sha256(data).hexdigest(), text + ro + rw + bss, markers


def guard_size(initializer, all_src):
    """Count explicit bytes or a Rust repeat initializer; unresolved lengths fail closed."""
    repeated = re.fullmatch(r"[^;]+;\s*([A-Za-z_]\w*|[0-9][0-9_]*)\s*", initializer.strip())
    if repeated:
        length = repeated.group(1)
        if re.fullmatch(r"[0-9][0-9_]*", length):
            return int(length.replace("_", ""))
        definitions = re.findall(
            rf"\bconst\s+{re.escape(length)}\s*:\s*usize\s*=\s*([^;]+);", all_src)
        if not definitions or any(not re.fullmatch(r"[0-9][0-9_]*", d.strip())
                                  for d in definitions):
            return 0
        values = {int(d.strip().replace("_", "")) for d in definitions}
        return values.pop() if len(values) == 1 else 0
    return len(re.findall(r"0x[0-9a-fA-F]{2}", initializer))


RUST_IDENT = r'[A-Za-z_]\w*'
RUST_PATH = rf'{RUST_IDENT}(?:::{RUST_IDENT})*'
BOOT_CALL = re.compile(rf'\b({RUST_PATH})\s*(?=\(|!\s*[\[({{]|as\s+(?:unsafe\s+)?fn\b)')
BOOT_INSTALL = re.compile(r'(?:install(?:_\w*)?|A64(?:Inline)?HookFunction|A64InlineHook|add_hook)')
BOOT_ITEMS = re.compile(
    rf'(?P<attrs>(?:#\[[^\]]+\]\s*)*)(?:pub(?:\([^)]*\))?\s+)?(?:unsafe\s+)?\b(?:fn\s+(?P<fn>{RUST_IDENT})\s*\((?P<params>(?:\[[^\[\]{{}}]*\]|[^;{{}}\[])*?)\)'
    rf'(?:\[[^\[\]{{}}]*\]|[^;{{}}\[])*\{{|mod\s+(?P<mod>{RUST_IDENT})\s*;)')


def boot_source(text):
    """Remove Rust comments and strings except the version and strings in cfg attributes."""
    tokens = re.compile(r'/\*.*?\*/|//[^\n]*|#\[path\s*=\s*"[^"\n]+"\s*\]'
                        r'|r(#+)"[\s\S]*?"\1|"(?:\\.|[^"\\])*"'
                        r"|'(?:\\.|[^'\\\n])'", re.S)
    return tokens.sub(lambda m: m[0] if m[0].startswith('#[path') or m[0] in ('"13.0.5"', '"switch"') else ' ', text)


def shallow_rust(text):
    """Keep top-level tokens and block delimiters, preserving offsets."""
    output = list(text)
    depth = 0
    for index, char in enumerate(text):
        if char == '}':
            depth -= 1
        if depth:
            output[index] = ' '
        if char == '{':
            depth += 1
    return ''.join(output)


def switch_item(attrs):
    # Only the unconditional and explicit Switch forms can establish the gate.
    configs = re.findall(r'#\[cfg\((.*?)\)\s*\]', attrs, re.S)
    return all(re.fullmatch(r'\s*target_os\s*=\s*"switch"\s*', config) for config in configs)


def boot_functions(repo, sources):
    files, functions, entries = {}, {}, []
    pending = [((), repo / 'src/lib.rs')]
    while pending:
        module, path = pending.pop()
        if module in files or path not in sources:
            continue
        code = boot_source(sources[path])
        outer = shallow_rust(code)
        files[module] = path, code
        for item in BOOT_ITEMS.finditer(outer):
            if not switch_item(item['attrs']):
                continue
            if child := item['mod']:
                declared = re.search(r'#\[path\s*=\s*"([^"]+)"\s*\]', item['attrs'])
                if declared:
                    target = (path.parent / declared[1]).resolve()
                else:
                    folder = path.parent if path.name in ('lib.rs', 'mod.rs') else path.with_suffix('')
                    target = folder / (child + '.rs')
                    if target not in sources:
                        target = folder / child / 'mod.rs'
                pending.append(((*module, child), target))
            else:
                end = outer.find('}', item.end())
                if end < 0:
                    continue
                key = (*module, item['fn'])
                functions[key] = item['params'], code[item.end():end]
                if re.search(r'#\[skyline::main(?:\s*\(|\s*\])', item['attrs']):
                    entries.append(key)
    return files, functions, entries


def boot_target(module, name, files, functions):
    parts = tuple(name.split('::'))
    if parts[0] == 'crate':
        paths = [parts[1:]]
    elif parts[0] == 'self':
        paths = [(*module, *parts[1:])]
    elif parts[0] == 'super':
        paths = [(*module[:-1], *parts[1:])]
    else:
        paths = [(*module, *parts)]
        # Direct imports and the "use crate::module::{self, Type};" form.
        imports = re.findall(r'\buse\s+crate::([^;]+);', files[module][1])
        for clause in imports:
            if re.fullmatch(rf'{RUST_PATH}::{re.escape(parts[0])}', clause.strip()):
                paths.append((*clause.strip().split('::'), *parts[1:]))
            group = re.fullmatch(rf'({RUST_PATH})::\{{([^}}]+)\}}', clause.strip())
            if group:
                parent = tuple(group[1].split('::'))
                members = {item.strip() for item in group[2].split(',')}
                if parts[0] in members:
                    paths.append((*parent, *parts))
                if parent[-1] == parts[0] and 'self' in members:
                    paths.append((*parent, *parts[1:]))
    return next((path for path in paths if path in functions), None)


def supported_version_evidence(repo, sources):
    """Follow the Skyline entry, ordinary Rust calls and a returning mismatch guard.

    This is a source recognizer for straight-line boot gates. An unknown gate
    or a conditional delegation does not establish the version row.
    """
    files, functions, entries = boot_functions(repo, sources)
    if not entries:
        return None

    def installs(module, code, seen):
        for match in BOOT_CALL.finditer(code):
            name = match[1]
            if BOOT_INSTALL.fullmatch(name.split('::')[-1]) or name == 'Patch::in_text':
                return True
            target = boot_target(module, name, files, functions)
            if target is not None and target not in seen:
                seen.add(target)
                if installs(target[:-1], functions[target][1], seen):
                    return True
        return False

    def cases(body):
        outer = shallow_rust(body)
        for match in re.finditer(r'(?:^|(?<=[;}]))\s*\bif\s+([^{};]+)\{', outer):
            end = outer.find('}', match.end())
            if end >= 0:
                yield match, end, body[match.end():end]

    def comparison(module, condition, operator):
        constants = re.findall(r'\bconst\s+(\w+)\s*:[^;=]+=\s*b?"13\.0\.5"\s*;', files[module][1])
        operands = ['b?"13\\.0\\.5"', *constants]
        supported = r'(?:' + '|'.join(operands) + r')(?:\.as_bytes\(\))?'
        value = rf'(?:{RUST_PATH})(?:\(\))?'
        match = re.fullmatch(rf'({value})\s*{operator}\s*{supported}|{supported}\s*{operator}\s*({value})',
                             condition.strip())
        return (match[1] or match[2]) if match else None

    def boot_bindings(prefix, name):
        outer = shallow_rust(prefix)
        return list(re.finditer(rf'\blet\s+{re.escape(name)}\s*=\s*([^;]+);', outer))

    def reads_version(module, prefix, value, seen):
        if not value:
            return False
        invocation = re.fullmatch(rf'({RUST_PATH})\(([^()]*)\)', value)
        if invocation:
            target = boot_target(module, invocation[1], files, functions)
            if target is None or target in seen:
                return False
            if re.search(r'\bGetDisplayVersion\s*\(', functions[target][1]):
                return True
            # Model helpers may strip NUL bytes from the native version.
            return any(reads_version(module, prefix, arg.strip().removeprefix('&'), seen | {target})
                       for arg in invocation[2].split(','))
        if re.fullmatch(RUST_IDENT, value):
            bindings = boot_bindings(prefix, value)
            if bindings:
                return reads_version(module, prefix[:bindings[-1].start()], bindings[-1][1].strip(), seen)
        return False

    def verdict_gate(module, prefix, condition):
        finding = re.fullmatch(rf'\s*({RUST_IDENT})\s*!=\s*({RUST_PATH})\s*', condition)
        if not finding:
            return None
        bindings = boot_bindings(prefix, finding[1])
        binding = re.fullmatch(rf'({RUST_PATH})\(([^,()]+)[^()]*\)', bindings[-1][1]) if bindings else None
        target = boot_target(module, binding[1], files, functions) if binding else None
        if target is None or not reads_version(module, prefix, binding[2].strip(), set()):
            return None
        parameters, helper = functions[target]
        first = re.match(rf'\s*({RUST_IDENT})\s*:', parameters)
        if first is None:
            return None
        for branch, _, rejection in cases(helper):
            returned = re.search(rf'\breturn\s+({RUST_PATH});\s*$', shallow_rust(rejection))
            tested = comparison(target[:-1], branch[1], '!=')
            if (tested == first[1] and not boot_bindings(helper[:branch.start()], tested)
                    and returned and returned[1].split('::')[-1] != finding[2].split('::')[-1]):
                if not installs(target[:-1], helper[:branch.start()] + rejection, {target}):
                    return target
        return None

    def gate(key, ancestors):
        module, body = key[:-1], functions[key][1]
        if key in ancestors:
            return None
        seen = ancestors | {key}
        for branch, end, rejection in cases(body):
            prefix = body[:branch.start()]
            raw_version = comparison(module, branch[1], '!=')
            where = (key if reads_version(module, prefix, raw_version, set())
                     else verdict_gate(module, prefix, branch[1]))
            if where is not None and re.search(r'\breturn\s*;\s*$', shallow_rust(rejection)):
                if not installs(module, prefix + rejection, set(seen)):
                    return files[where[:-1]][0]
            raw_version = comparison(module, branch[1], '==')
            if reads_version(module, prefix, raw_version, set()) and installs(module, rejection, set(seen)):
                if not installs(module, prefix + body[end + 1:], set(seen)):
                    return files[module][0]

        # An unconditional call may delegate the whole boot. The caller must
        # not have an installer on any other path, including after the call.
        outer = shallow_rust(body)
        for call in re.finditer(rf'(?:^|[;}}])\s*(?:return\s+)?({RUST_PATH})\s*\([^;{{}}]*?\)\s*;',
                                outer):
            target = boot_target(module, call[1], files, functions)
            if target is not None and (proof := gate(target, seen)):
                if not installs(module, body[:call.start(1)] + body[call.end():], set(seen)):
                    return proof
        return None

    matches = [gate(entry, set()) for entry in entries]
    if not all(matches):
        return None

    # Keep the established report for projects with a verified gate in their model.
    model_files = [p for p in sources if p == repo / 'src/model.rs' or p.is_relative_to(repo / 'src/model')]
    if any(p in model_files for p in matches):
        references = [p for p in model_files if '13.0.5' in sources[p]]
        return 'in model', ', '.join(str(p.relative_to(repo)) for p in references[:3])
    return 'in src/', ', '.join(str(p.relative_to(repo)) for p in sorted(set(matches)))

HANDOFF_NOTES = ('*HANDOFF*.md', '*handoff.md', 'HANDOFF*.json')


def tracked_handoffs(repo):
    """Handoff notes that git tracks. A handoff is a working file and stays out of the repository."""
    listed = git(repo, 'ls-files') or ''
    return [path for path in listed.splitlines()
            if any(fnmatch.fnmatchcase(path.rsplit('/', 1)[-1], pattern) for pattern in HANDOFF_NOTES)]


def handoff_location(repo):
    if (repo / 'HANDOFF.md').is_file():
        return 'HANDOFF.md'
    # Check the declaration itself: a prohibition on committing the handoff names no location.
    instructions = re.sub(r'<!--.*?(?:-->|\Z)', '', read(repo / 'AGENTS.md'), flags=re.S)
    pattern = r'\b(?:external\s+)?handoff(?:\s+file)?(?:\s*:\s*|\s+(?:lives|is kept|is stored)\s+(?:at|in|under)\s+)'
    for paragraph in re.split(r'\n\s*\n', instructions):
        for match in re.finditer(pattern, ' '.join(paragraph.split()), re.I):
            tail = match.string[match.end():]
            path = re.match(r'\x60([^\x60]+)\x60|([^\s;]+)', tail)
            location = (path.group(1) or path.group(2)).rstrip('.,') if path else ''
            if Path(location).is_absolute() or location.startswith(('../', '~/')):
                target = (repo / Path(location).expanduser()).resolve()
                if not target.is_relative_to(repo.resolve()):
                    return f'AGENTS.md: {location}'
            elif re.match(r'^[A-Z]:[\\/]', location, re.I) and os.name != 'nt':
                return f'AGENTS.md: {location}'
            named_root = re.match(r"(?:the\s+)?(?:[\w’'-]+\s+){0,6}(?:root|directory|folder|archive)\s+outside\s+"
                                  r"(?:it|(?:the|this)\s+(?:repository|repo|checkout))\b", tail, re.I)
            if named_root:
                return f'AGENTS.md: {named_root[0]}'
    return None


ACCEPTED_RESULT_PREFIX = 'accepted by operator ('
ACCEPTED_FILE = Path(__file__).with_name('accepted.toml')
GUARD_DECLARATION = re.compile(r'^[ \t]*(?:pub(?:\([^)]*\))?\s+)?(?:const|static)\s+'
                               r'(?P<name>[A-Za-z_]\w*)\s*:\s*(?P<type>[^=]+)=', re.M)
GUARD_ARRAY = re.compile(r'\[\s*(u8|u32)\s*;\s*(\w+)\s*\]')


def read_acceptances(repo, cargo):
    """Read only the playbook's registry, scoped to package and Forgejo origin."""
    registry = tomllib.loads(ACCEPTED_FILE.read_text(encoding='utf-8'))
    if set(registry) != {'version', 'plugins'} or type(registry['version']) is not int \
            or registry['version'] != 1 or not isinstance(registry['plugins'], dict):
        raise ValueError('expected registry version = 1 and a plugins table')
    try:
        package = tomllib.loads(cargo).get('package', {})
    except ValueError:
        return None, None
    name = package.get('name') if isinstance(package, dict) else None
    if not isinstance(name, str):
        return None, None
    data = registry['plugins'].get(name)
    if data is None:
        return None, None
    if not isinstance(data, dict):
        raise ValueError(f'expected an acceptance table for {name}')
    rows = set(data) - {'origin', 'date', 'quote'}
    if not rows or rows - {'release-profile', 'site-guards'}:
        raise ValueError('only release-profile and site-guards may be accepted')
    origin, approved, quote = (data.get(field) for field in ('origin', 'date', 'quote'))
    if (not isinstance(origin, str)
            or not re.fullmatch(r'https://git\.syntaxbyexample\.com/[\w.-]+/[\w.-]+', origin)
            or type(approved) is not date or not isinstance(quote, str) or not quote.strip()
            or quote.splitlines() != [quote]):
        raise ValueError(f'invalid origin or operator authorization for {name}')
    actual = (git(repo, 'remote', 'get-url', 'origin') or '').rstrip('/').removesuffix('.git')
    if actual != origin:
        return None, None

    profile = data.get('release-profile')
    if profile is not None and (not isinstance(profile, dict) or set(profile) != RELEASE_PROFILE.keys()
            or profile.get('opt-level') != 's' or profile.get('lto') != 'thin'
            or type(profile.get('codegen-units')) is not int or profile['codegen-units'] != 1
            or profile.get('panic') != 'abort'):
        raise ValueError('release-profile only accepts the exact s/thin/1/abort profile')
    profile = (data, profile) if profile is not None else None
    guards = data.get('site-guards')
    if guards is None:
        return profile, None
    if not isinstance(guards, dict) or set(guards) != {'sites'}:
        raise ValueError('site-guards must contain only sites')
    sites = guards['sites']
    if not isinstance(sites, list) or not sites:
        raise ValueError('site-guards.sites must be a nonempty array of tables')
    accepted = {}
    for site in sites:
        if (not isinstance(site, dict) or set(site) != {'path', 'name', 'bytes'}
                or not isinstance(site['path'], str)
                or not re.fullmatch(r'src/(?:[\w-]+/)*[\w-]+\.rs', site['path'], re.ASCII)
                or not isinstance(site['name'], str)
                or not re.fullmatch(r'[A-Za-z_]\w*', site['name'], re.ASCII)
                or type(site['bytes']) is not int or not 0 < site['bytes'] < 64):
            raise ValueError('each guard must name a relative src/*.rs path, Rust identifier, and width 1–63')
        key = site['path'], site['name']
        if key in accepted:
            raise ValueError(f'duplicate site-guards acceptance for {"::".join(key)}')
        accepted[key] = site['bytes']
    return profile, (data, accepted)


def acceptance_result(record, evidence):
    quote = record['quote'].replace('|', r'\|')
    return f"{ACCEPTED_RESULT_PREFIX}{record['date']})", f'{evidence}. “{quote}”'


def release_result(cargo, release, accepted_lto):
    if not accepted_lto:
        wrong = {k: toml_value(release, k) for k, v in RELEASE_PROFILE.items()
                 if toml_value(release, k) not in v}
        return ('fail' if wrong else 'pass',
                f'Cargo.toml [profile.release] differs: {wrong}' if wrong
                else 'Cargo.toml [profile.release] as required')
    try:
        parsed = tomllib.loads(cargo).get('profile', {})
        profile = parsed.get('release', {}) if isinstance(parsed, dict) else {}
        if not isinstance(profile, dict):
            raise ValueError('[profile.release] is not a table')
    except ValueError as err:
        return 'fail', f'Cargo.toml: {err}'
    record, required = accepted_lto
    wrong = {key: profile.get(key) for key, value in required.items()
             if type(profile.get(key)) is not type(value) or profile[key] != value}
    if wrong:
        return 'fail', f'Cargo.toml [profile.release] expected {required}; found {wrong}'
    return acceptance_result(record, 'Cargo.toml [profile.release] opt-level = "s", lto = "thin"')


def site_guard_result(repo, sources, all_src, accepted):
    guards = [g for g in re.findall(r'guard:\s*\[([^\]]*)\]', all_src, re.S)
              if 'u8' not in g]  # skip the field's type, e.g. [u8; 64]
    sizes = [guard_size(g, all_src) for g in guards]
    inline_ok = all(size == 64 for size in sizes)
    inline_evidence = f'{len(sizes)} guard(s) in src/, sizes {sorted(set(sizes)) or "none"}'
    if accepted is None:
        return ('pass' if sizes and inline_ok else 'fail', inline_evidence)

    record, accepted_sites = accepted
    errors = [] if inline_ok else [f'unlisted or unresolved inline guards: {inline_evidence}']
    for (path, name), wanted in sorted(accepted_sites.items()):
        source = sources.get(repo / path, '')
        source = re.sub(r'/\*.*?\*/|//[^\n]*', '', source, flags=re.S)
        lines = source.splitlines()
        ignored = test_lines(lines) if not is_test_path(Path(path)) else range(1, len(lines) + 1)
        source = '\n'.join(line for number, line in enumerate(lines, 1) if number not in ignored)
        declarations = [match['type'].strip() for match in GUARD_DECLARATION.finditer(source)
                        if match['name'] == name]
        if not declarations:
            errors.append(f'missing accepted guard {path}::{name}')
        elif len(declarations) > 1:
            errors.append(f'duplicate guard declaration {path}::{name}')
        else:
            guard = GUARD_ARRAY.fullmatch(declarations[0])
            width = (1 if guard[1] == 'u8' else 4) * guard_size(f'0; {guard[2]}', source) if guard else 0
            if width != wanted:
                observed = str(width) if width else 'unresolved'
                errors.append(f'{path}::{name} expected {wanted} bytes, found {observed}')
    if errors:
        return 'fail', '; '.join(errors)
    sites = ', '.join(f'{path}::{name} ({width} bytes)'
                      for (path, name), width in sorted(accepted_sites.items()))
    return acceptance_result(record, sites)


def rows_for(repo, nro_path, base=None, traces=(), *, report_dir=None):
    rows = []

    def row(name, tag, ok, evidence):
        rows.append((name, tag, 'pass' if ok else 'fail', evidence))

    cargo = read(repo / 'Cargo.toml')
    try:
        accepted_lto, accepted_guards = read_acceptances(repo, cargo)
    except (OSError, ValueError) as err:
        row(ACCEPTED_FILE.name, 'M', False, f'invalid playbook acceptance: {err}')
        accepted_lto, accepted_guards = None, None

    crate_types = re.search(r'crate-type\s*=\s*\[([^\]]*)\]', cargo)
    types = [t.strip().strip('"') for t in crate_types.group(1).split(',') if t.strip()] \
        if crate_types else []
    row('crate-type is ["cdylib"] only (no rlib)', 'M', types == ['cdylib'],
        f'Cargo.toml crate-type = {types or "missing"}')
    release = section(cargo, 'profile.release')
    status, evidence = release_result(cargo, release, accepted_lto)
    rows.append(('release profile opt-level "s" (or "z", measured), lto, codegen-units 1, panic abort',
                 'M', status, evidence))
    if toml_value(release, 'opt-level') == '"z"':
        # What makes "z" allowed can't be read from the repo: the agent records each measurement (CHECKLIST).
        rows.append(('opt-level "z" measured: resident before and after; the stack analysis and the svc-clobber check '
                     'on the "z" ELF, both following OUTLINED_FUNCTION_* bodies; a timed Eden run of the frame-precise '
                     'rows', 'M', 'agent', ''))
    row('skyline pinned to =0.6.0', 'M', 'skyline = "=0.6.0"' in cargo,
        'Cargo.toml' if 'skyline = "=0.6.0"' in cargo else 'Cargo.toml: pin not found')
    row('diag cargo feature declared', 'M', bool(re.search(r'^\s*diag\s*=\s*\[', cargo, re.M)),
        'Cargo.toml [features]')
    toolchain = read(repo / 'rust-toolchain.toml')
    row('toolchain 1.98.1', 'M', '1.98.1' in toolchain,
        'rust-toolchain.toml' + ('' if '1.98.1' in toolchain else ': channel not 1.98.1'))

    lib = read(repo / 'src' / 'lib.rs')
    row('runtime only under cfg(target_os = "switch")', 'M', 'target_os = "switch"' in lib,
        'src/lib.rs')
    # Recursive: plugins that split model/runtime into folders (src/model/, src/runtime/) keep these items below src/.
    sources = {p: read(p) for p in sorted((repo / 'src').rglob('*.rs'))}
    all_src = '\n'.join(sources.values())
    version = supported_version_evidence(repo, sources)
    scope, evidence = version or ('in src/', 'no production 13.0.5 gate found in src/')
    row('supported version 13.0.5 ' + scope, 'M', bool(version), evidence)
    status, evidence = site_guard_result(repo, sources, all_src, accepted_guards)
    rows.append(('every site guard is 64 bytes', 'M', status, evidence))
    allocator = 'GlobalAlloc' in all_src and 'heap_allocations' in all_src
    row('counting allocator reports heap_allocations', 'M', allocator, 'src/**/*.rs')
    tests = len(re.findall(r'#\[test\]', all_src))
    row('host tests in model (cargo test)', 'M', tests > 0, f'{tests} #[test] in src/**')

    readme = read(repo / 'README.md')
    row('README carries the AI-assistance disclaimer', 'M',
        'assistance of ai' in readme.lower(), 'README.md')
    check_media(repo, readme, rows, row)
    candidates = [p for p in list(repo.glob('*.md')) + list(repo.glob('docs/*.md'))
                  if p.name not in ('README.md', 'HANDOFF.md')]
    dated = sorted(str(p.relative_to(repo)) for p in candidates
                   if re.search(r'20\d\d-\d\d-\d\d', read(p)))
    row('dated evidence doc present', 'M', bool(dated),
        ', '.join(dated) or 'no dated Markdown besides README/HANDOFF')
    scripts = sorted(p.name for p in (repo / 'tools').glob('*.py')) if (repo / 'tools').is_dir() else []
    tests_py = [s for s in scripts if s.startswith('test_')]
    rows.append(('numbers in the evidence come from tested scripts over the logs', 'C',
                 'pass' if tests_py else 'agent',
                 f'tools/: {", ".join(scripts) or "none"}'
                 + ('' if tests_py else '; no test_*.py: N/A only if no numbers are cited')))
    handoff = handoff_location(repo)
    row('handoff file present', 'M', bool(handoff), handoff or 'no HANDOFF.md or external location in AGENTS.md')
    tracked = tracked_handoffs(repo)
    row('no handoff note is committed', 'M', not tracked,
        ', '.join(tracked[:5]) or 'git tracks no handoff note')

    remote = git(repo, 'remote', 'get-url', 'origin') or ''
    row('remote is Forgejo, not GitHub', 'M',
        'git.syntaxbyexample.com' in remote and 'github' not in remote.lower(),
        remote or 'no origin')
    status = git(repo, 'status', '--porcelain')
    row('working tree clean', 'M', status == '', 'git status' + (': dirty' if status else ''))
    tracked = [repo / name for name in (git(repo, 'ls-files') or '').splitlines()]
    tools = Path(__file__).resolve().parents[1]
    hits = card_commands(tracked, repo) + [
        f'playbook tools/{hit}' for hit in card_commands(sorted((tools / 'switch').rglob('*')), tools)]
    row('no script mounts, unmounts or ejects the card (the user connects and disconnects it)', 'M', not hits,
        ', '.join(hits[:8]) + (f' (+{len(hits) - 8} more)' if len(hits) > 8 else '')
        or 'none in the tracked scripts or the playbook\'s tools/switch')
    head = git(repo, 'rev-parse', '--short', 'HEAD') or '?'
    tag = git(repo, 'describe', '--tags', '--exact-match') or 'no tag on HEAD'
    rows.append(('build identity', 'M', 'info', f'HEAD {head}; {tag}'))

    nro = find_nro(repo, nro_path)
    if nro and nro.exists():
        facts = nro_facts(nro)
        if facts:
            sha, resident, markers = facts
            shown = str(nro.relative_to(repo)) if nro.is_relative_to(repo) else str(nro)
            if 'target/' in shown:
                shown += ' (last build; pass --nro for the shipped file)'
            rows.append(('shipped NRO identity', 'M', 'info',
                         f'{shown} sha256 {sha[:16]} resident {resident} B ({resident / 1024:.0f} KiB)'))
            row('no diag strings in the shipped NRO', 'M', not markers,
                f'{nro.name}: ' + (', '.join(markers) + ' found' if markers else 'no diag markers'))
        else:
            row('shipped NRO readable', 'M', False, f'{nro}: not an NRO0 file')
    else:
        rows.append(('shipped NRO identity and diag strings', 'M', 'agent',
                     'no NRO found (pass --nro)'))
    refusal_row = 'New user-facing refusals cite an approved restriction (// restriction: ID, docs/RESTRICTIONS.md)'
    if base:
        hits = new_refusals(repo, base)
        if hits is None:
            row(refusal_row, 'M', False, f'git diff {base}...HEAD failed (unknown base?)')
        else:
            approved = approved_restrictions(repo)
            bad = [f'{where} {text}' + (f' (cites {tag}: not approved)' if tag else ' (no restriction: tag)')
                   for where, text, tag in hits if tag not in approved]
            row(refusal_row, 'M', not bad,
                '; '.join(bad[:6]) + (f' (+{len(bad) - 6} more)' if len(bad) > 6 else '')
                if bad else f'{len(hits)} added refusal(s) since {base}, all cite approved IDs')
    else:
        rows.append((refusal_row, 'M', 'agent', 'pass --base <the commit the branch started from>'))
    trace_row = 'Design report traces every operator clause to a test that exists'
    if traces:
        defined = defined_tests(repo)
        problems, total, qualified, linked = [], 0, 0, []
        for trace in map(Path, traces):
            table = list(trace_entries(read(trace)))
            if not table:
                problems.append(f'{trace.name}: no table with an operator-clause and a test column')
            for clause, names, metadata in table:
                total += 1
                if not clause:
                    problems.append(f'{trace.name}: no operator clause named')
                elif not names or not all(names):
                    problems.append(f'"{clause[:50]}": no test named')
                elif metadata:
                    qualified += 1
                    failures, evidence = qualified_trace_evidence(repo, trace, names, metadata, report_dir or Path.cwd())
                    problems += [f'"{clause[:40]}": {failure}' for failure in failures]
                    linked.extend(evidence)
                else:
                    problems += [f'"{clause[:40]}": `{name}` not found'
                                 for name in names if name.split('::')[-1] not in defined]
        evidence = f'{total} clause(s)'
        if not qualified:
            evidence += ', every test found'
        elif qualified < total:
            evidence += ', local tests found in source'
        if qualified:
            evidence += f', {qualified} with cross-repository linked evidence: ' + ', '.join(dict.fromkeys(linked))
        row(trace_row, 'M', not problems,
            '; '.join(problems[:6]) + (f' (+{len(problems) - 6} more)' if len(problems) > 6 else '')
            if problems else evidence)
    else:
        rows.append((trace_row, 'M', 'agent', 'pass --trace <design report with the requirement-trace table>'))
    for name, tag in AGENT_ROWS:
        rows.append((name, tag, 'agent', ''))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('repo', help='plugin repository')
    parser.add_argument('--nro', help='shipped NRO (default: dist/ or target/ release build)')
    parser.add_argument('--base', help='the commit the branch started from (checks added refusals)')
    parser.add_argument('--trace', action='append', default=[],
                        help='design report with the requirement-trace table (repeatable)')
    parser.add_argument('--out', help='also write the report here')
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve()
    report_dir = Path(args.out).resolve().parent if args.out else Path.cwd()
    rows = rows_for(repo, args.nro, args.base, args.trace, report_dir=report_dir)
    lines = [f'# Compliance report: {repo.name}', '']
    accepted = [(name, result, evidence) for name, _, result, evidence in rows
                if result.startswith(ACCEPTED_RESULT_PREFIX)]
    if accepted:
        lines += ['## Operator acceptances', '']
        lines += [f'- {name} — {result}. {evidence}' for name, result, evidence in accepted]
        lines.append('')
    lines += ['| Requirement | Tag | Result | Evidence |', '| --- | --- | --- | --- |']
    lines += [f'| {name} | {tag} | {result} | {evidence} |' for name, tag, result, evidence in rows]
    failed = [name for name, tag, result, _ in rows if tag == 'M' and result == 'fail']
    agent = sum(result == 'agent' for _, _, result, _ in rows)
    notes = sum(result == 'note' for _, _, result, _ in rows)
    lines += ['', f'{len(failed)} mandatory machine row(s) failed; {agent} row(s) for the agent; {notes} advisory note(s).']
    text = '\n'.join(lines) + '\n'
    sys.stdout.write(text)
    if args.out:
        Path(args.out).write_text(text, encoding='utf-8', newline='\n')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
