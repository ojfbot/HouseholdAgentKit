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


def test_an_aggregate_does_not_cover_past_a_job_that_runs_anyway(tmp_path: Path) -> None:
    """`tests` has `if: always()`: it runs and can pass after a red build, so `ci` is green and nothing reports build."""
    jobs = {"build": PLAIN, "tests": {**PLAIN, "if": "always()", "needs": ["build"]}, "ci": {**AGGREGATE, "needs": ["tests"]}}
    res = doctor.required_checks_exist(_repo(tmp_path, ["ci"], jobs))
    assert not res.ok and "build" in res.detail


def _workspace(tmp_path: Path) -> Path:
    """Two members: `pkg_b` imports from `pkg_a`, each declared to setuptools by name."""
    (tmp_path / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["a", "b"]\n')
    for member, pkg in (("a", "pkg_a"), ("b", "pkg_b")):
        (tmp_path / member / "src" / pkg).mkdir(parents=True)
        (tmp_path / member / "pyproject.toml").write_text(
            f'[project]\nname = "{member}-dist"\nversion = "0"\n[tool.setuptools.packages.find]\nwhere = ["src"]\ninclude = ["{pkg}*"]\n'
        )
    (tmp_path / "a/src/pkg_a/__init__.py").write_text("")
    (tmp_path / "a/src/pkg_a/mod.py").write_text("def f(): ...\n")
    (tmp_path / "a/src/pkg_a/other.py").write_text("")
    (tmp_path / "b/src/pkg_b/__init__.py").write_text("def go():\n    from pkg_a.mod import f\n    return f\n")
    return tmp_path


def test_workspace_imports_are_found_on_a_whole_workspace(tmp_path: Path) -> None:
    assert ("pkg_a.mod", "f") in doctor._workspace_imports(_workspace(tmp_path))


def test_a_package_that_lost_its_initializer_is_still_a_workspace_package(tmp_path: Path) -> None:
    """Second review: with `__init__.py` and the module both gone, the import of that module must still be a target."""
    root = _workspace(tmp_path)
    (root / "a/src/pkg_a/__init__.py").unlink()
    (root / "a/src/pkg_a/mod.py").unlink()
    assert ("pkg_a.mod", "f") in doctor._workspace_imports(root)


def test_a_package_whose_directory_is_gone_is_still_a_workspace_package(tmp_path: Path) -> None:
    import shutil

    root = _workspace(tmp_path)
    shutil.rmtree(root / "a/src/pkg_a")
    assert ("pkg_a.mod", "f") in doctor._workspace_imports(root)


def test_every_declared_workspace_package_is_named(tmp_path: Path) -> None:
    """Each member's package is known from its pyproject.toml, with or without files on disk."""
    import shutil

    root = _workspace(tmp_path)
    shutil.rmtree(root / "a/src/pkg_a")
    assert doctor._workspace_packages(root).keys() >= {"pkg_a", "pkg_b"}


def test_the_real_workspace_names_all_its_packages() -> None:
    want = {"kit_cli", "kit_contracts", "mock_gateway", "kit_verifier", "kit_eval", "kit_gate", "card_writer", "discovery_engine"}
    assert set(doctor._workspace_packages(doctor.ROOT)) == want
