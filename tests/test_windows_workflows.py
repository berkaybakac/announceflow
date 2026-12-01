import ast
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def step(workflow, name):
    lines = (WORKFLOWS / workflow).read_text().split("      - name: " + name + "\n", 1)[1]
    return textwrap.dedent(lines.split("        run: |\n", 1)[1].split("\n      - name: ", 1)[0])


@pytest.mark.parametrize("workflow", ["build-windows-agent.yml", "release-windows-agent.yml"])
def test_windows_builds_run_with_read_permissions_and_no_uploads(workflow):
    source = (WORKFLOWS / workflow).read_text()
    workflow_settings, jobs = source.split("\njobs:\n", 1)
    assert "\npermissions:\n  contents: read\n" in workflow_settings
    # A job can replace the workflow grant with a mapping or the write-all shorthand.
    assert not re.search(r"""\bcontents["']?\s*:\s*["']?write\b""", jobs)
    assert not re.search(r"""\bpermissions["']?\s*:\s*["']?write-all\b""", jobs)
    assert "upload-artifact" not in source
    assert "action-gh-release" not in source
    assert "python build_agent.py" in step(workflow, "Build EXE")
    assert "RESULT=PASS" in step(workflow, "Smoke test - EXE self-test")


@pytest.mark.parametrize("workflow", ["build-windows-agent.yml", "release-windows-agent.yml"])
def test_windows_version_uses_ref_as_data(workflow, tmp_path):
    script = step(workflow, "Stamp agent version")
    assert "${{ github.ref_name }}" not in script
    if not shutil.which("pwsh"):
        pytest.skip("PowerShell required for the version stamp")
    (tmp_path / "agent").mkdir()
    ref = 'v1+review"sample'
    env = {**os.environ, "GITHUB_REF_NAME": ref, "GITHUB_SHA": "abcd1234", "POWERSHELL_TELEMETRY_OPTOUT": "1"}
    subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                   cwd=tmp_path, env=env, check=True, capture_output=True, timeout=20)
    stamp = ast.parse((tmp_path / "agent/_version.py").read_text(encoding="utf-8-sig"))
    assert ast.literal_eval(stamp.body[0].value) == ref + "-abcd123"


@pytest.mark.parametrize("workflow", ["build-windows-agent.yml", "release-windows-agent.yml"])
@pytest.mark.parametrize("exit_code,report,ok", [(0, "RESULT=PASS", True), (1, "RESULT=PASS", False),
                                                  (0, "RESULT=FAIL", False), (0, None, False)])
def test_packaged_self_test_requires_exit_and_report(workflow, tmp_path, exit_code, report, ok):
    if not shutil.which("pwsh"):
        pytest.skip("PowerShell required for the EXE gate")
    script = step(workflow, "Smoke test - EXE self-test")
    # Replace only the OS-specific executable with a process result.
    body = script.split(" -Wait -PassThru\n", 1)[1]
    if report:
        (tmp_path / "selftest.txt").write_text(report + "\n")
    script = f"$out = 'selftest.txt'\n$p = [pscustomobject]@{{ExitCode={exit_code}}}\n" + body
    result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                            cwd=tmp_path, env={**os.environ, "POWERSHELL_TELEMETRY_OPTOUT": "1"},
                            capture_output=True, timeout=20)
    assert (result.returncode == 0) == ok
