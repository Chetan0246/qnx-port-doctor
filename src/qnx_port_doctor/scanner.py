"""Source and build-file scanner.

The C/C++ scanner runs a small lexer that blanks out comments and string
literals (keeping line/column positions), so API names in comments do not
produce findings, while paths inside string literals can still be checked by
`string` rules. It also tracks preprocessor conditionals so code already
wrapped in `#ifdef __linux__` (or `#ifndef __QNX__`) is reported as
"guarded" (info) instead of as a blocking error.
"""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .rules import RULES, Rule, SEVERITIES

C_EXTS = {".c", ".h", ".cc", ".cpp", ".cxx", ".c++", ".hh", ".hpp", ".hxx", ".h++", ".ipp", ".inl"}
BUILD_NAMES = {"cmakelists.txt", "makefile", "gnumakefile", "meson.build", "configure.ac", "configure.in",
               "build.ninja", "sconstruct"}
BUILD_EXTS = {".cmake", ".mk", ".am", ".pro", ".pri", ".gn", ".gni"}
DEFAULT_EXCLUDES = (".git", ".hg", ".svn", "build", "build-*", "cmake-build-*", "node_modules", ".venv",
                    "venv", "__pycache__", "third_party/*/test*", ".tox")

SUPPRESS_RE = re.compile(r"qnx-port-doctor:\s*ignore(?:\s*[=:]?\s*\[?([A-Z0-9_,\s]+)\]?)?", re.I)
INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]')
PP_RE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)$")
STACKBUF_RE = re.compile(
    r"^\s+(?:static\s+)?(?:const\s+)?(?:unsigned\s+|signed\s+)?"
    r"(char|uint8_t|int8_t|u8|byte|short|int16_t|uint16_t|int|int32_t|uint32_t|float|long|int64_t|uint64_t|double)"
    r"\s+\w+\s*\[\s*(\d+)\s*\](?:\s*\[\s*(\d+)\s*\])?\s*[;=]")
TYPE_SIZES = {"char": 1, "uint8_t": 1, "int8_t": 1, "u8": 1, "byte": 1, "short": 2, "int16_t": 2,
              "uint16_t": 2, "int": 4, "int32_t": 4, "uint32_t": 4, "float": 4, "long": 8, "int64_t": 8,
              "uint64_t": 8, "double": 8}

LINUX_MACROS = ("__linux__", "__linux", "__gnu_linux__", "linux", "__GLIBC__")
QNX_MACROS = ("__QNX__", "__QNXNTO__")


def _mentions(cond: str, names: Sequence[str]) -> Tuple[bool, bool]:
    """Return (positive, negated) mentions of any macro in `names` within a #if condition."""
    pos = neg = False
    for m in re.finditer(r"\b(%s)\b" % "|".join(re.escape(n) for n in names), cond):
        before = cond[:m.start()]
        before = re.sub(r"\(\s*$", "", before.rstrip()).rstrip()
        before = re.sub(r"defined\s*$", "", before).rstrip()
        before = re.sub(r"\(\s*$", "", before).rstrip()
        if before.endswith("!"):
            neg = True
        else:
            pos = True
    return pos, neg


@dataclass
class Finding:
    rule_id: str
    severity: str
    title: str
    file: str
    line: int
    column: int
    snippet: str
    match: str
    qnx: str
    docs: List[str]
    guarded: bool = False

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class ScanResult:
    root: str
    files_scanned: int = 0
    source_files: int = 0
    build_files: int = 0
    findings: List[Finding] = field(default_factory=list)

    def counts(self) -> Dict[str, int]:
        c = {s: 0 for s in SEVERITIES}
        for f in self.findings:
            c[f.severity] += 1
        return c

    def rules_hit(self) -> List[str]:
        return sorted({f.rule_id for f in self.findings})

    def score(self) -> int:
        """0-100 'QNX readiness' score. Each (rule, file) pair counts once so one noisy file
        cannot dominate; errors weigh 3x warnings; info and guarded findings are free."""
        pairs = {(f.rule_id, f.file, f.severity) for f in self.findings if not f.guarded}
        pts = sum(6 if s == "error" else 2 if s == "warning" else 0 for _, _, s in pairs)
        return max(0, 100 - pts)

    def libs_needed(self) -> List[str]:
        from .rules import RULES_BY_ID
        libs = set()
        for f in self.findings:
            libs.update(RULES_BY_ID[f.rule_id].libs)
        return sorted(libs)


# --------------------------------------------------------------------------- lexer
def strip_c(text: str) -> Tuple[List[str], List[List[Tuple[int, str]]], List[str]]:
    """Return (code_lines, strings_per_line, comments_per_line).

    code_lines: source with comments and string/char literal *contents* replaced by spaces.
    strings_per_line: [(column, literal_text), ...] for each line where a string starts.
    comments_per_line: concatenated comment text found on each line.
    """
    out = []
    strings: Dict[int, List[Tuple[int, str]]] = {}
    comments: Dict[int, List[str]] = {}
    i, n, line, col_start = 0, len(text), 0, 0
    state = "code"
    buf_str: List[str] = []
    str_line = str_col = 0
    raw_delim = None
    cbuf: List[str] = []
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                state = "line_comment"; out.append("  "); i += 2; cbuf = []; continue
            if ch == "/" and nxt == "*":
                state = "block_comment"; out.append("  "); i += 2; cbuf = []; continue
            if ch == "R" and nxt == '"' and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
                m = re.match(r'R"([^\s()\\]{0,16})\(', text[i:])
                if m:
                    raw_delim = ")" + m.group(1) + '"'
                    state = "raw"; str_line, str_col = line, i - col_start; buf_str = []
                    out.append(" " * len(m.group(0))); i += len(m.group(0)); continue
            if ch == '"':
                state = "string"; str_line, str_col = line, i - col_start; buf_str = []
                out.append('"'); i += 1; continue
            if ch == "'":
                # digit separators (C++14: 1'000'000)
                if i > 0 and text[i - 1].isalnum() and nxt.isalnum() and text[i - 1].isdigit():
                    out.append(" "); i += 1; continue
                state = "char"; out.append("'"); i += 1; continue
            out.append(ch)
            if ch == "\n":
                line += 1; col_start = i + 1
            i += 1
        elif state == "line_comment":
            if ch == "\\" and nxt == "\n":
                cbuf.append(" "); out.append(" \n"); line += 1; i += 2; col_start = i; continue
            if ch == "\n":
                comments.setdefault(line, []).append("".join(cbuf))
                state = "code"; out.append("\n"); line += 1; i += 1; col_start = i; continue
            cbuf.append(ch); out.append(" "); i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                comments.setdefault(line, []).append("".join(cbuf))
                state = "code"; out.append("  "); i += 2; continue
            if ch == "\n":
                comments.setdefault(line, []).append("".join(cbuf)); cbuf = []
                out.append("\n"); line += 1; i += 1; col_start = i; continue
            cbuf.append(ch); out.append(" "); i += 1
        elif state in ("string", "char"):
            q = '"' if state == "string" else "'"
            if ch == "\\" and i + 1 < n:
                if state == "string":
                    buf_str.append(text[i:i + 2])
                if nxt == "\n":
                    out.append(" \n"); line += 1; i += 2; col_start = i; continue
                out.append("  "); i += 2; continue
            if ch == q:
                if state == "string":
                    strings.setdefault(str_line, []).append((str_col, "".join(buf_str)))
                state = "code"; out.append(q); i += 1; continue
            if ch == "\n":  # unterminated literal; recover
                if state == "string":
                    strings.setdefault(str_line, []).append((str_col, "".join(buf_str)))
                state = "code"; out.append("\n"); line += 1; i += 1; col_start = i; continue
            if state == "string":
                buf_str.append(ch)
            out.append(" "); i += 1
        elif state == "raw":
            if text.startswith(raw_delim, i):
                strings.setdefault(str_line, []).append((str_col, "".join(buf_str)))
                state = "code"; out.append(" " * len(raw_delim)); i += len(raw_delim); continue
            if ch == "\n":
                out.append("\n"); line += 1; i += 1; col_start = i; buf_str.append("\n"); continue
            buf_str.append(ch); out.append(" "); i += 1
    if state == "line_comment":
        comments.setdefault(line, []).append("".join(cbuf))
    code_lines = "".join(out).split("\n")
    nl = len(code_lines)
    return (code_lines,
            [strings.get(k, []) for k in range(nl)],
            [" ".join(comments.get(k, [])) for k in range(nl)])


# --------------------------------------------------------------------------- guards
class GuardTracker:
    """Tracks whether the current line is inside Linux-only conditional code."""

    def __init__(self) -> None:
        self.stack: List[Tuple[bool, bool]] = []  # (linux_if_branch, qnx_if_branch) per level
        self.branch: List[str] = []

    def feed(self, code_line: str) -> None:
        m = PP_RE.match(code_line)
        if not m:
            return
        kw, cond = m.group(1), m.group(2)
        if kw in ("if", "ifdef", "ifndef", "elif"):
            if kw == "ifdef":
                cond = "defined(" + cond.strip() + ")"
            elif kw == "ifndef":
                cond = "!defined(" + cond.strip() + ")"
            lp, ln_ = _mentions(cond, LINUX_MACROS)
            qp, qn = _mentions(cond, QNX_MACROS)
            linux = lp or qn
            qnx = qp and not qn
            if kw == "elif" and self.stack:
                self.stack[-1] = (linux, qnx); self.branch[-1] = "if"
            else:
                self.stack.append((linux, qnx)); self.branch.append("if")
        elif kw == "else" and self.stack:
            self.branch[-1] = "else"
        elif kw == "endif" and self.stack:
            self.stack.pop(); self.branch.pop()

    @property
    def guarded(self) -> bool:
        for (linux, qnx), br in zip(self.stack, self.branch):
            if br == "if" and linux:
                return True
            if br == "else" and qnx:
                return True
        return False

    @property
    def in_qnx_code(self) -> bool:
        return any(br == "if" and qnx for (_, qnx), br in zip(self.stack, self.branch))


# --------------------------------------------------------------------------- compile rules
class _Compiled:
    def __init__(self, rules: Sequence[Rule]):
        self.include: List[Tuple[Rule, re.Pattern]] = []
        self.call: List[Tuple[Rule, re.Pattern]] = []
        self.ident: List[Tuple[Rule, re.Pattern]] = []
        self.string: List[Tuple[Rule, re.Pattern]] = []
        self.build: List[Tuple[Rule, re.Pattern]] = []
        self.stackbuf: List[Tuple[Rule, int]] = []
        for r in rules:
            for kind, pat in r.patterns:
                if kind == "include":
                    self.include.append((r, re.compile(pat)))
                elif kind == "call":
                    # not a member call (., ->, Foo::) and followed by '('
                    self.call.append((r, re.compile(r"(?<![\w.>:])(?:::)?(%s)\s*\(" % pat)))
                elif kind == "ident":
                    self.ident.append((r, re.compile(r"(?<![\w.])(%s)(?!\w)" % pat)))
                elif kind == "string":
                    self.string.append((r, re.compile(pat)))
                elif kind == "build":
                    self.build.append((r, re.compile(pat, re.I)))
                elif kind == "stackbuf":
                    self.stackbuf.append((r, int(pat)))


_NOT_TYPES = {"return", "else", "case", "do", "sizeof", "throw", "co_return", "not", "and", "or", "new",
              "delete", "co_await", "co_yield", "goto"}


def _looks_like_declaration(code_line: str, start: int) -> bool:
    """True for `pid_t fork(void);` or `Foo *clone() const` (a declaration/definition of a
    same-named function), False for real calls such as `x = fork()` or `return fork();`."""
    prefix = code_line[:start].rstrip()
    prefix = prefix.rstrip("*& \t")
    m = re.search(r"([A-Za-z_]\w*)$", prefix)
    if not m:
        return False
    return m.group(1) not in _NOT_TYPES


def _suppressed(rule_id: str, comment_here: str, comment_prev: str) -> bool:
    for c in (comment_here, comment_prev):
        m = SUPPRESS_RE.search(c or "")
        if m:
            ids = m.group(1)
            if not ids or rule_id in [x.strip().upper() for x in ids.split(",")]:
                return True
    return False


class Scanner:
    def __init__(self, rules: Sequence[Rule] = RULES, include_guarded: bool = True,
                 min_severity: str = "info", excludes: Iterable[str] = ()):
        self.rules = list(rules)
        self.c = _Compiled(self.rules)
        self.include_guarded = include_guarded
        self.min_rank = SEVERITIES.index(min_severity)
        self.excludes = tuple(DEFAULT_EXCLUDES) + tuple(excludes)

    # -- file discovery
    def _excluded(self, rel: str) -> bool:
        parts = rel.replace(os.sep, "/").split("/")
        for pat in self.excludes:
            if fnmatch.fnmatch(rel.replace(os.sep, "/"), pat) or any(fnmatch.fnmatch(p, pat) for p in parts):
                return True
        return False

    @staticmethod
    def classify(path: str) -> Optional[str]:
        name = os.path.basename(path).lower()
        ext = os.path.splitext(name)[1]
        if ext in C_EXTS:
            return "c"
        if name in BUILD_NAMES or ext in BUILD_EXTS:
            return "build"
        return None

    def iter_files(self, root: str):
        if os.path.isfile(root):
            kind = self.classify(root)
            if kind:
                yield root, os.path.basename(root), kind
            return
        for dirpath, dirnames, filenames in os.walk(root):
            reldir = os.path.relpath(dirpath, root)
            dirnames[:] = sorted(d for d in dirnames
                                 if not self._excluded(os.path.normpath(os.path.join(reldir, d))))
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rel = os.path.normpath(os.path.join(reldir, fn))
                kind = self.classify(fn)
                if kind and not self._excluded(rel):
                    yield full, rel.replace(os.sep, "/"), kind

    # -- scanning
    def scan(self, root: str) -> ScanResult:
        res = ScanResult(root=os.path.abspath(root))
        for full, rel, kind in self.iter_files(root):
            try:
                with open(full, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            res.files_scanned += 1
            if kind == "c":
                res.source_files += 1
                res.findings.extend(self.scan_c(text, rel))
            else:
                res.build_files += 1
                res.findings.extend(self.scan_build(text, rel))
        res.findings.sort(key=lambda f: (f.file, f.line, f.column, f.rule_id))
        return res

    def _emit(self, out: List[Finding], seen: set, rule: Rule, rel: str, ln: int, col: int, raw: str,
              match: str, guarded: bool, comments: Sequence[str]) -> None:
        key = (rule.id, ln)
        if key in seen:
            return
        seen.add(key)
        if _suppressed(rule.id, comments[ln] if ln < len(comments) else "",
                       comments[ln - 1] if ln > 0 else ""):
            return
        sev = rule.severity
        if guarded:
            if not self.include_guarded:
                return
            sev = "info"
        if SEVERITIES.index(sev) > self.min_rank:
            return
        out.append(Finding(rule.id, sev, rule.title, rel, ln + 1, col + 1, raw.strip()[:200], match,
                           rule.qnx, list(rule.docs), guarded))

    def scan_c(self, text: str, rel: str) -> List[Finding]:
        code, strings, comments = strip_c(text)
        raw_lines = text.split("\n")
        out: List[Finding] = []
        seen: set = set()
        gt = GuardTracker()
        for ln, cl in enumerate(code):
            raw = raw_lines[ln] if ln < len(raw_lines) else cl
            gt.feed(cl)
            if gt.in_qnx_code:
                continue  # code written for QNX already
            guarded = gt.guarded
            if re.match(r"^\s*#\s*include", cl):
                m = INCLUDE_RE.match(raw)
                if m:
                    hdr = m.group(1).strip()
                    for rule, pat in self.c.include:
                        if pat.search(hdr):
                            self._emit(out, seen, rule, rel, ln, raw.find(hdr), raw, hdr, guarded, comments)
                continue
            is_pp = cl.lstrip().startswith("#")
            for rule, pat in self.c.ident:
                for m in pat.finditer(cl):
                    if rule.id == "QPD054" and not is_pp:
                        continue  # platform macros only matter in preprocessor lines
                    if rule.id == "QPD054":
                        guarded_here = False
                    else:
                        guarded_here = guarded
                    self._emit(out, seen, rule, rel, ln, m.start(1), raw, m.group(1), guarded_here, comments)
            if is_pp:
                continue
            for rule, pat in self.c.call:
                for m in pat.finditer(cl):
                    if _looks_like_declaration(cl, m.start(1)):
                        continue
                    self._emit(out, seen, rule, rel, ln, m.start(1), raw, m.group(1), guarded, comments)
            for col, lit in strings[ln]:
                for rule, pat in self.c.string:
                    if pat.search(lit):
                        self._emit(out, seen, rule, rel, ln, col, raw, lit, guarded, comments)
            for rule, threshold in self.c.stackbuf:
                m = STACKBUF_RE.match(cl)
                if m and "static" not in cl.split("[")[0]:
                    size = TYPE_SIZES[m.group(1)] * int(m.group(2)) * int(m.group(3) or 1)
                    if size >= threshold:
                        self._emit(out, seen, rule, rel, ln, m.start(1), raw, "%d bytes" % size, False, comments)
        return out

    def scan_build(self, text: str, rel: str) -> List[Finding]:
        out: List[Finding] = []
        seen: set = set()
        lines = text.split("\n")
        comments = []
        for raw in lines:
            idx = raw.find("#")
            comments.append(raw[idx + 1:] if idx >= 0 else "")
        for ln, raw in enumerate(lines):
            code = raw.split("#", 1)[0] if not raw.lstrip().startswith("#include") else raw
            if not code.strip():
                continue
            for rule, pat in self.c.build:
                m = pat.search(code)
                if m:
                    self._emit(out, seen, rule, rel, ln, m.start(), raw, m.group(0).strip(), False, comments)
        return out


def scan_path(path: str, **kw) -> ScanResult:
    return Scanner(**kw).scan(path)
