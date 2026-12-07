import os
import re

import pytest

from qnx_port_doctor.rules import RULES, RULES_BY_ID, SEVERITIES
from qnx_port_doctor.scanner import Scanner, strip_c, GuardTracker

HERE = os.path.dirname(__file__)
FIX = os.path.join(HERE, "fixtures")
REPO = os.path.dirname(HERE)
LINUX_SAMPLE = os.path.join(REPO, "examples", "sensor_monitor", "linux")
QNX_SAMPLE = os.path.join(REPO, "examples", "sensor_monitor", "qnx")


def by(findings, **kw):
    return [f for f in findings if all(getattr(f, k) == v for k, v in kw.items())]


# ----------------------------------------------------------------- rule database
def test_rule_ids_unique_and_well_formed():
    ids = [r.id for r in RULES]
    assert len(ids) == len(set(ids))
    for r in RULES:
        assert re.fullmatch(r"QPD\d{3}", r.id)
        assert r.severity in SEVERITIES
        assert r.verified in ("docs", "partial")
        assert r.qnx and r.title and r.patterns
        assert r.docs, r.id
        for d in r.docs:
            assert d.startswith(("https://www.qnx.com/developers/docs/", "https://cmake.org/")), d


def test_rule_patterns_compile():
    for r in RULES:
        for kind, pat in r.patterns:
            assert kind in ("include", "call", "ident", "string", "build", "stackbuf"), (r.id, kind)
            if kind != "stackbuf":
                re.compile(pat)


def test_doc_urls_target_qnx_80():
    for r in RULES:
        for d in r.docs:
            if "qnx.com" in d:
                assert "/docs/8.0/" in d or "/docs/qnxeverywhere/" in d, d


# ----------------------------------------------------------------- lexer
def test_strip_c_removes_comments_keeps_strings_and_positions():
    src = 'int a; // epoll_wait()\n/* sched_setaffinity(\n */ x = "/proc/meminfo"; y = \'"\';\n'
    code, strings, comments = strip_c(src)
    assert "epoll_wait" not in code[0]
    assert "epoll_wait" in comments[0]
    assert "sched_setaffinity" not in code[1]
    assert strings[2] and strings[2][0][1] == "/proc/meminfo"
    assert len(code) == src.count("\n") + 1
    # column of the string literal is preserved
    assert code[2].index('"') == strings[2][0][0]


def test_strip_c_raw_string_and_digit_separator():
    code, strings, _ = strip_c('auto r = R"(sysinfo(&x))"; int n = 1\'000;\nfoo();\n')
    assert "sysinfo" not in code[0]
    assert strings[0][0][1] == "sysinfo(&x)"
    assert "foo" in code[1]  # lexer recovered after the digit separator


def test_guard_tracker():
    g = GuardTracker()
    for line, expect in [("#ifdef __linux__", True), ("#else", False), ("#endif", False),
                         ("#if !defined(__QNX__)", True), ("#endif", False),
                         ("#ifdef __QNX__", False), ("#else", True), ("#endif", False)]:
        g.feed(line)
        assert g.guarded is expect, line


# ----------------------------------------------------------------- sample programs
def test_linux_sample_findings():
    res = Scanner().scan(LINUX_SAMPLE)
    hit = set(res.rules_hit())
    for rid in ("QPD001", "QPD002", "QPD003", "QPD004", "QPD010", "QPD013", "QPD030", "QPD060",
                "QPD062", "QPD065"):
        assert rid in hit, rid
    errors = by(res.findings, severity="error")
    assert len(errors) >= 20
    procs = by(res.findings, rule_id="QPD030")
    assert {f.line for f in procs} and all(f.file == "sensor_monitor.c" for f in procs)
    assert res.score() < 70


def test_qnx_port_is_clean():
    res = Scanner().scan(QNX_SAMPLE)
    assert res.findings == []
    assert res.score() == 100


# ----------------------------------------------------------------- guards, suppressions, false positives
def test_guarded_code_is_downgraded():
    res = Scanner().scan(os.path.join(FIX, "guarded.c"))
    epoll = by(res.findings, rule_id="QPD001")
    assert epoll and all(f.guarded and f.severity == "info" for f in epoll)
    aff = by(res.findings, rule_id="QPD010")
    assert aff and all(f.guarded for f in aff)
    tfd = by(res.findings, rule_id="QPD002")  # #else branch of #ifdef __QNX__
    assert tfd and all(f.guarded for f in tfd)
    evfd = by(res.findings, rule_id="QPD003")
    assert len(evfd) == 1 and evfd[0].severity == "error" and not evfd[0].guarded
    # QNX branch is never scanned
    assert not any("ThreadCtl" in f.snippet or "ChannelCreate" in f.snippet for f in res.findings)


def test_hide_guarded():
    res = Scanner(include_guarded=False).scan(os.path.join(FIX, "guarded.c"))
    assert all(not f.guarded for f in res.findings)
    assert by(res.findings, rule_id="QPD003")


def test_tricky_cpp():
    res = Scanner().scan(os.path.join(FIX, "tricky.cpp"))
    ids = [f.rule_id for f in res.findings]
    # comments, plain strings, member calls and suppressed lines are not findings
    assert "QPD001" not in ids
    assert "QPD015" not in ids          # f.clone() is a member call
    assert "QPD013" not in ids          # suppressed with qnx-port-doctor: ignore
    assert "QPD010" not in ids          # suppressed on the previous line by ID
    assert "QPD019" not in ids          # inside a raw string
    # Linux /proc path in a string is reported, QNX-valid /proc/<pid>/ctl is not
    procs = by(res.findings, rule_id="QPD030")
    assert [f.match for f in procs] == ["/proc/meminfo"]
    assert by(res.findings, rule_id="QPD031")[0].match == "/proc/self/exe"
    big = by(res.findings, rule_id="QPD052")
    assert len(big) == 1 and big[0].match == "131072 bytes"


def test_inotify_sysfs_ioctl():
    res = Scanner().scan(os.path.join(FIX, "watch.c"))
    ino = by(res.findings, rule_id="QPD005")
    assert ino and all(f.severity == "warning" for f in ino)
    assert "fsnotify" in res.libs_needed()
    assert by(res.findings, rule_id="QPD040")   # <linux/input.h>
    assert by(res.findings, rule_id="QPD041")   # EVIOCGRAB
    assert by(res.findings, rule_id="QPD033")   # /sys/class/gpio


def test_build_file_rules():
    res = Scanner().scan(os.path.join(FIX, "CMakeLists.txt"))
    ids = set(res.rules_hit())
    assert {"QPD060", "QPD061", "QPD062", "QPD063", "QPD064"} <= ids
    rt = by(res.findings, rule_id="QPD060")
    assert len(rt) == 1 and rt[0].line == 5      # the commented "-lrt" on line 4 is ignored


def test_min_severity_and_rule_filter():
    res = Scanner(min_severity="error").scan(LINUX_SAMPLE)
    assert res.findings and all(f.severity == "error" for f in res.findings)
    only = Scanner(rules=[RULES_BY_ID["QPD002"]]).scan(LINUX_SAMPLE)
    assert set(only.rules_hit()) == {"QPD002"}


def test_excludes(tmp_path):
    d = tmp_path / "proj"
    (d / "build").mkdir(parents=True)
    (d / "build" / "gen.c").write_text("int x = eventfd(0,0);\n")
    (d / "vendor").mkdir()
    (d / "vendor" / "v.c").write_text("int y = eventfd(0,0);\n")
    (d / "main.c").write_text("int z = eventfd(0,0);\n")
    res = Scanner(excludes=["vendor"]).scan(str(d))
    assert [f.file for f in res.findings] == ["main.c"]


def test_declarations_are_not_calls(tmp_path):
    p = tmp_path / "d.c"
    p.write_text("pid_t fork(void);\nstatic int sysinfo(int x) { return x; }\n"
                 "int main(void) { int a = fork(); if (vfork() == 0) return 1; return a; }\n")
    res = Scanner().scan(str(p))
    assert [(f.rule_id, f.line) for f in res.findings] == [("QPD017", 3), ("QPD016", 3)] or \
        sorted((f.rule_id, f.line) for f in res.findings) == [("QPD016", 3), ("QPD017", 3)]
