"""Cases from the Codex review of #50: setups the six tightened checks read wrongly, in either direction."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
import yaml

from kit_cli import doctor

pytestmark = pytest.mark.doctor

AGGREGATE_STEP = {"run": "echo '${{ toJSON(needs) }}' | jq -e 'to_entries | all(.value.result == \"success\")'"}


def _repo(tmp_path: Path, required: list[str], jobs: dict) -> Path:
    (tmp_path / ".github/rulesets").mkdir(parents=True)
    (tmp_path / ".github/workflows").mkdir(parents=True)
    ruleset = {"rules": [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": c} for c in required]}}]}
    (tmp_path / ".github/rulesets/main.json").write_text(json.dumps(ruleset))
    (tmp_path / ".github/workflows/ci.yml").write_text(yaml.safe_dump({"name": "ci", "on": {"pull_request": None}, "jobs": jobs}))
    return tmp_path


def test_independently_required_jobs_need_not_wait_for_each_other(tmp_path: Path) -> None:
    """Finding 4: two jobs the ruleset requires already both gate the merge; asking each to need the other is a cycle."""
    root = _repo(tmp_path, ["lint", "tests"], {"lint": {"runs-on": "ubuntu-24.04"}, "tests": {"runs-on": "ubuntu-24.04"}})
    res = doctor.required_checks_exist(root)
    assert res.ok, res.detail


def test_a_job_no_required_check_covers_is_red(tmp_path: Path) -> None:
    root = _repo(tmp_path, ["lint"], {"lint": {"runs-on": "ubuntu-24.04"}, "tests": {"runs-on": "ubuntu-24.04"}})
    res = doctor.required_checks_exist(root)
    assert not res.ok and "tests" in res.detail


def test_a_required_job_that_needs_others_must_report_their_results(tmp_path: Path) -> None:
    """Finding 1: keeps its needs, but without `if: always()` and the results step it is skipped, not failed."""
    root = _repo(tmp_path, ["ci"], {"tests": {"runs-on": "ubuntu-24.04"}, "ci": {"needs": ["tests"], "runs-on": "ubuntu-24.04", "steps": [{"run": "true"}]}})
    res = doctor.required_checks_exist(root)
    assert not res.ok and "ci" in res.detail and "skipped" in res.detail


def test_a_proper_aggregate_is_green(tmp_path: Path) -> None:
    jobs = {"tests": {"runs-on": "ubuntu-24.04"}, "ci": {"if": "always()", "needs": ["tests"], "runs-on": "ubuntu-24.04", "steps": [AGGREGATE_STEP]}}
    res = doctor.required_checks_exist(_repo(tmp_path, ["ci"], jobs))
    assert res.ok, res.detail


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.skipif(not socket.has_ipv6, reason="no IPv6 on this host")
def test_an_ipv6_only_listener_does_not_make_an_ipv4_port_busy(tmp_path: Path) -> None:
    """Finding 3: every service here binds IPv4; an unrelated IPv6-only listener on the same number is no clash."""
    port = _free_port()
    (tmp_path / "contracts").mkdir()
    (tmp_path / "contracts/ports.yaml").write_text(yaml.safe_dump({"ports": {"console": port}}))
    with socket.socket(socket.AF_INET6) as held:
        held.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        try:
            held.bind(("::", port))
        except OSError as e:
            pytest.skip(f"cannot hold an IPv6-only port here: {e}")
        held.listen()
        res = doctor.ports_free(tmp_path)
    assert res.ok, res.detail


AGGREGATE = {"if": "always()", "runs-on": "ubuntu-24.04", "steps": [AGGREGATE_STEP]}
PLAIN = {"runs-on": "ubuntu-24.04"}


def test_required_jobs_may_depend_on_each_other(tmp_path: Path) -> None:
    """Second review: `tests` needs `lint`, both required. A red lint blocks through its own check, so this is safe."""
    res = doctor.required_checks_exist(_repo(tmp_path, ["lint", "tests"], {"lint": PLAIN, "tests": {**PLAIN, "needs": ["lint"]}}))
    assert res.ok, res.detail


def test_a_required_job_does_not_cover_what_it_needs(tmp_path: Path) -> None:
    """`lint` needs `setup`; when setup fails, lint and tests are skipped, which GitHub counts as passed. Nothing is red."""
    jobs = {"setup": PLAIN, "lint": {**PLAIN, "needs": ["setup"]}, "tests": {**PLAIN, "needs": ["lint"]}}
    res = doctor.required_checks_exist(_repo(tmp_path, ["lint", "tests"], jobs))
    assert not res.ok and "setup" in res.detail and "skipped" in res.detail


def test_an_aggregate_covers_what_its_needs_wait_for(tmp_path: Path) -> None:
    """`ci` reports `tests`; `tests` needs `build` and has no `if:`, so a red build leaves tests skipped and `ci` red."""
    jobs = {"build": PLAIN, "tests": {**PLAIN, "needs": ["build"]}, "ci": {**AGGREGATE, "needs": ["tests"]}}
    res = doctor.required_checks_exist(_repo(tmp_path, ["ci"], jobs))
    assert res.ok, res.detail


def test_a_nested_aggregate_passes_a_failure_on(tmp_path: Path) -> None:
    """Third review: `tests` is itself an aggregate over `build`. It runs and fails when build fails, so `ci` is red."""
    jobs = {"build": PLAIN, "tests": {**AGGREGATE, "needs": ["build"]}, "ci": {**AGGREGATE, "needs": ["tests"]}}
    res = doctor.required_checks_exist(_repo(tmp_path, ["ci"], jobs))
    assert res.ok, res.detail


REFUSED_GRAPHS = {
    # `tests` runs and can pass after a red build, so `ci` would be green and nothing would report build.
    "a plain job with `if: always()`": (
        ["ci"],
        {"build": PLAIN, "tests": {**PLAIN, "if": "always()", "needs": ["build"]}, "ci": {**AGGREGATE, "needs": ["tests"]}},
    ),
    # Same meaning as no `if:`, but the check judges two shapes only and says so; kit check refuses it too.
    "a plain job with `if: success()`": (
        ["ci"],
        {"build": PLAIN, "tests": {**PLAIN, "if": "success()", "needs": ["build"]}, "ci": {**AGGREGATE, "needs": ["tests"]}},
    ),
    # GitHub skips lint, then tests, and counts both skipped required checks as passed: nothing ran.
    "a required job switched off with `if: false`": (["lint", "tests"], {"lint": {**PLAIN, "if": False}, "tests": {**PLAIN, "needs": ["lint"]}}),
    # GitHub cannot schedule either of these, so the required checks would never report.
    "required jobs that need each other": (["lint", "tests"], {"lint": {**PLAIN, "needs": ["tests"]}, "tests": {**PLAIN, "needs": ["lint"]}}),
    "an aggregate that needs a job that does not exist": (["ci"], {"ci": {**AGGREGATE, "needs": ["missing"]}}),
}


@pytest.mark.parametrize(("required", "jobs"), REFUSED_GRAPHS.values(), ids=REFUSED_GRAPHS.keys())
def test_a_job_graph_the_check_cannot_judge_is_red_and_says_so(required: list[str], jobs: dict, tmp_path: Path) -> None:
    """Third review: the coverage rule is only true of two job shapes. Every other graph is refused, by kit check's own validation."""
    res = doctor.required_checks_exist(_repo(tmp_path, required, jobs))
    assert not res.ok, res.detail
    assert "not a shape this check can judge" in res.detail


def test_doctor_refuses_exactly_the_graphs_kit_check_refuses(tmp_path: Path) -> None:
    from kit_cli import check

    for label, (_required, jobs) in REFUSED_GRAPHS.items():
        assert check.graph_problems("ci.yml", {"jobs": jobs}), label


def _workspace(tmp_path: Path) -> dict[str, Path]:
    """Two packages: `pkg_b` imports from `pkg_a`. Returns the mapping `_workspace_packages` would give for them."""
    for member, pkg in (("a", "pkg_a"), ("b", "pkg_b")):
        (tmp_path / member / "src" / pkg).mkdir(parents=True)
    (tmp_path / "a/src/pkg_a/__init__.py").write_text("")
    (tmp_path / "a/src/pkg_a/mod.py").write_text("def f(): ...\n")
    (tmp_path / "a/src/pkg_a/other.py").write_text("")
    (tmp_path / "b/src/pkg_b/__init__.py").write_text("def go():\n    from pkg_a.mod import f\n    return f\n")
    return {"pkg_a": tmp_path / "a/src/pkg_a", "pkg_b": tmp_path / "b/src/pkg_b"}


def test_workspace_imports_are_found_on_a_whole_workspace(tmp_path: Path) -> None:
    assert ("pkg_a.mod", "f") in doctor._workspace_imports(_workspace(tmp_path))


def test_a_package_that_lost_its_initializer_is_still_a_workspace_package(tmp_path: Path) -> None:
    """Second review: with `__init__.py` and the module both gone, the import of that module must still be a target."""
    packages = _workspace(tmp_path)
    (packages["pkg_a"] / "__init__.py").unlink()
    (packages["pkg_a"] / "mod.py").unlink()
    assert ("pkg_a.mod", "f") in doctor._workspace_imports(packages)


def test_a_package_whose_directory_is_gone_is_still_a_workspace_package(tmp_path: Path) -> None:
    import shutil

    packages = _workspace(tmp_path)
    shutil.rmtree(packages["pkg_a"])
    assert ("pkg_a.mod", "f") in doctor._workspace_imports(packages)


def test_the_real_workspace_names_all_its_packages_from_what_is_installed() -> None:
    """Third review: the names come from the installed distributions, not from a reading of setuptools' patterns."""
    import sys

    packages, problems = doctor._workspace_packages(doctor.ROOT, sys.executable)
    assert problems == []
    assert set(packages) == {"kit_cli", "kit_contracts", "mock_gateway", "kit_verifier", "kit_eval", "kit_gate", "card_writer", "discovery_engine"}
    assert all(d.is_dir() for d in packages.values())


def test_a_member_that_is_not_installed_is_a_problem_not_a_skip(tmp_path: Path) -> None:
    import sys

    (tmp_path / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["a"]\n')
    (tmp_path / "a").mkdir()
    (tmp_path / "a/pyproject.toml").write_text('[project]\nname = "pr50-never-installed"\nversion = "0"\n')
    packages, problems = doctor._workspace_packages(tmp_path, sys.executable)
    assert packages == {}
    assert len(problems) == 1 and "pr50-never-installed" in problems[0] and "not installed" in problems[0]


def _probe(provided: list[str], path: Path) -> dict:
    """Run the import probe in a fresh interpreter that can also import from `path`."""
    import subprocess
    import sys

    code = f"import sys; sys.path.insert(0, {str(path)!r}); exec({doctor.IMPORT_PROBE!r})"
    out = subprocess.run([sys.executable, "-c", code, "[]", json.dumps(provided)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_a_provided_package_that_cannot_be_imported_is_reported_by_the_probe_itself(tmp_path: Path) -> None:
    """Third review: the probe left this to a later loop over metadata, which may not list the name at all."""
    report = _probe(["pr50_absent"], tmp_path)
    assert [u for u in report["unimportable"] if u.startswith("pr50_absent ")] == ["pr50_absent (ModuleNotFoundError)"]


def test_a_provided_package_with_no_initializer_is_reported_and_the_limit_is_stated(tmp_path: Path) -> None:
    (tmp_path / "pr50_ns").mkdir()
    (tmp_path / "pr50_ns/mod.py").write_text("")
    report = _probe(["pr50_ns"], tmp_path)
    hit = [u for u in report["unimportable"] if u.startswith("pr50_ns ")]
    assert len(hit) == 1 and "__init__.py is gone" in hit[0] and "does not support an intended namespace package" in hit[0]


def test_a_provided_package_that_imports_is_not_reported(tmp_path: Path) -> None:
    (tmp_path / "pr50_ok").mkdir()
    (tmp_path / "pr50_ok/__init__.py").write_text("")
    assert not [u for u in _probe(["pr50_ok"], tmp_path)["unimportable"] if u.startswith("pr50_ok")]
