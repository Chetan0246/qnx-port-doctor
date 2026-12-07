import json
import os

import pytest

from qnx_port_doctor import __version__
from qnx_port_doctor.cli import main
from qnx_port_doctor.reports import to_html, to_json, to_markdown, to_sarif, to_text
from qnx_port_doctor.scaffold import generate
from qnx_port_doctor.scanner import Scanner

HERE = os.path.dirname(__file__)
REPO = os.path.dirname(HERE)
LINUX_SAMPLE = os.path.join(REPO, "examples", "sensor_monitor", "linux")
QNX_SAMPLE = os.path.join(REPO, "examples", "sensor_monitor", "qnx")


@pytest.fixture(scope="module")
def res():
    return Scanner().scan(LINUX_SAMPLE)


# ----------------------------------------------------------------- reports
def test_text_report(res):
    t = to_text(res, color=False)
    assert "QNX OS 8.0" in t and "QPD002" in t and "timer_create" in t
    assert "QNX readiness" in t and "\033[" not in t


def test_json_report(res):
    d = json.loads(to_json(res))
    assert d["tool"]["version"] == __version__
    assert d["summary"]["error"] == sum(1 for f in d["findings"] if f["severity"] == "error")
    assert 0 <= d["summary"]["score"] <= 100


def test_sarif_report(res):
    s = json.loads(to_sarif(res))
    assert s["version"] == "2.1.0"
    run = s["runs"][0]
    rules = run["tool"]["driver"]["rules"]
    assert len(run["results"]) == len(res.findings)
    for r in run["results"]:
        assert rules[r["ruleIndex"]]["id"] == r["ruleId"]
        assert r["level"] in ("error", "warning", "note")
        loc = r["locations"][0]["physicalLocation"]
        assert loc["region"]["startLine"] >= 1 and not os.path.isabs(loc["artifactLocation"]["uri"])
    assert all(rule["helpUri"].startswith("https://") for rule in rules)


def test_markdown_and_html(res):
    md = to_markdown(res)
    assert md.startswith("# QNX 8.0 porting report") and "QNX 8.0 equivalent" in md
    h = to_html(res)
    assert h.startswith("<!doctype html>") and "QNX readiness" in h
    assert "<script" not in h  # self-contained, static


def test_html_escapes(tmp_path):
    p = tmp_path / "x.c"
    p.write_text('int a = eventfd(0, 0); /* <b> */ const char *s = "<script>";\n')
    h = to_html(Scanner().scan(str(p)))
    assert "<script>" not in h and "&lt;script&gt;" in h


# ----------------------------------------------------------------- scaffold
def test_scaffold_files(tmp_path):
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "main.c").write_text("#include <sys/inotify.h>\nint main(void){return inotify_init();}\n")
    scan = Scanner().scan(str(proj))
    files = generate(str(proj), name="demo", sources=["src/main.c"], scan=scan, extra_libs=["slog2"])
    rel = sorted(os.path.relpath(f, proj / "qnx") for f in files)
    for want in ["cmake/qnx-aarch64le.cmake", "cmake/qnx-x86_64.cmake", "CMakeLists.txt",
                 "build/Makefile", "build/common.mk", "build/nto/Makefile",
                 "build/nto/aarch64/Makefile", "build/nto/aarch64/o.le/Makefile",
                 "build/nto/x86_64/Makefile", "build/nto/x86_64/o/Makefile",
                 "scripts/build-qnx.sh", "scripts/deploy-qemu.sh", "PORTING_TODO.md"]:
        assert want in rel, want
    q = proj / "qnx"
    tc = (q / "cmake" / "qnx-aarch64le.cmake").read_text()
    assert "set(CMAKE_SYSTEM_NAME QNX)" in tc
    assert "gcc_ntoaarch64le" in tc and "gcc_ntoaarch64le_cxx" in tc and "qcc" in tc
    assert "gcc_ntox86_64" in (q / "cmake" / "qnx-x86_64.cmake").read_text()
    mk = (q / "build" / "common.mk").read_text()
    assert "include $(QCONFIG)" in mk and "include $(MKFILES_ROOT)/qtargets.mk" in mk
    assert "LIBS+=fsnotify" in mk and "LIBS+=slog2" in mk and "NAME=demo" in mk
    assert "EXTRA_SRCVPATH=$(PROJECT_ROOT)/../../src" in mk
    assert (q / "build" / "Makefile").read_text().startswith("LIST=OS")
    assert (q / "build" / "nto" / "Makefile").read_text().startswith("LIST=CPU")
    assert (q / "build" / "nto" / "x86_64" / "o" / "Makefile").read_text().strip() == "include ../../../common.mk"
    cm = (q / "CMakeLists.txt").read_text()
    assert "../src/main.c" in cm and "fsnotify" in cm
    assert os.access(q / "scripts" / "build-qnx.sh", os.X_OK)
    assert "mkqnximage --getip" in (q / "scripts" / "deploy-qemu.sh").read_text()


def test_scaffold_rejects_unknown_arch(tmp_path):
    with pytest.raises(ValueError):
        generate(str(tmp_path), arches=["armv7le"])


def test_scaffold_keep_does_not_overwrite(tmp_path):
    generate(str(tmp_path), name="a", make_tree=False)
    tc = tmp_path / "qnx" / "cmake" / "qnx-x86_64.cmake"
    tc.write_text("custom")
    generate(str(tmp_path), name="a", make_tree=False, force=False)
    assert tc.read_text() == "custom"


# ----------------------------------------------------------------- CLI
def test_cli_exit_codes(capsys):
    assert main(["scan", LINUX_SAMPLE, "--no-color"]) == 1
    assert main(["scan", LINUX_SAMPLE, "--fail-on", "never"]) == 0
    assert main(["scan", QNX_SAMPLE]) == 0
    assert main(["scan", "/does/not/exist"]) == 2
    assert main([]) == 2


def test_cli_outputs(tmp_path, capsys):
    out = tmp_path / "r.sarif"
    assert main(["scan", LINUX_SAMPLE, "-f", "sarif", "-o", str(out), "--fail-on", "never"]) == 0
    assert json.loads(out.read_text())["version"] == "2.1.0"
    assert main(["explain", "qpd002"]) == 0
    assert "timer_create" in capsys.readouterr().out
    assert main(["explain", "QPD999"]) == 2
    md = tmp_path / "rules.md"
    assert main(["rules", "-f", "md", "-o", str(md)]) == 0
    assert "| QPD001 |" in md.read_text()


def test_cli_ci_workflow(tmp_path, capsys):
    assert main(["ci", str(tmp_path), "--path", "src"]) == 0
    wf = (tmp_path / ".github" / "workflows" / "qnx-port-doctor.yml").read_text()
    assert "upload-sarif" in wf and "security-events: write" in wf
    assert "qnx-port-doctor scan src --fail-on error" in wf


def test_cli_scaffold(tmp_path, capsys):
    assert main(["scaffold", str(tmp_path), "--name", "x", "--arch", "x86_64", "--no-make"]) == 0
    assert (tmp_path / "qnx" / "cmake" / "qnx-x86_64.cmake").exists()
    assert not (tmp_path / "qnx" / "cmake" / "qnx-aarch64le.cmake").exists()
    assert not (tmp_path / "qnx" / "build").exists()
