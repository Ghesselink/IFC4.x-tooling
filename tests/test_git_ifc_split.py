"""The merge tools after the tooling split: they live in IFC4.x-tooling and merge
pull requests in a checkout of IFC4.x-development, whose code/ is not content."""
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from tools import git_ifc, xmi_merge
from tools.git_ifc import PullRequest, ToolingChangesError


def make_pr(number, base_oid):
    return PullRequest(
        number=number, title=f"[TM{number}] Topic", head_ref=f"tm{number}", head_oid="",
        head_owner="owner", base_ref="ifc4.4-main", base_oid=base_oid, is_draft=False,
        state="OPEN", url=f"https://example.test/pull/{number}", author="author",
        updated_at="2026-11-29T00:00:00Z", merged_at=None,
    )


def git_in(path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=path, text=True).strip()
    return git


@pytest.fixture
def split_repo(tmp_path):
    """A base branch with code/, a PR that changes content and code/, and a branch
    after the split: code/ removed, version.json at the root, code/ ignored."""
    git = git_in(tmp_path)
    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.test")
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "json.py").write_text("domains = []\n")
    (tmp_path / "code" / "version.json").write_text("{}\n")
    (tmp_path / "content.md").write_text("original\n")
    git("add", ".")
    git("commit", "-q", "-m", "base with code/")
    base = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "topic")
    (tmp_path / "content.md").write_text("PR content\n")
    (tmp_path / "code" / "json.py").write_text("domains = ['IfcTunnelDomain']\n")
    git("commit", "-q", "-am", "topic with a code line")
    topic = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "after-split", base)
    git("mv", "code/version.json", "version.json")
    git("rm", "-q", "-r", "code")
    (tmp_path / ".gitignore").write_text("/code/\n")
    git("add", ".gitignore")
    git("commit", "-q", "-m", "move code/ out")
    # the tooling, checked out where code/ used to be (ignored by the content)
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "json.py").write_text("tooling\n")
    return tmp_path, base, topic


def test_refuses_a_pr_that_changes_code(split_repo):
    repo, base, topic = split_repo
    with pytest.raises(ToolingChangesError, match="code/json.py"):
        git_ifc._replay_source_oid(repo, make_pr(15, base), topic)


def test_drops_the_code_changes_of_a_pr_after_the_split(split_repo):
    repo, base, topic = split_repo
    git = git_in(repo)
    replay = git_ifc._replay_source_oid(repo, make_pr(15, base), topic, "drop")
    assert git_ifc._merge_replay(repo, replay).returncode == 0
    assert not git("diff", "--name-only", "--diff-filter=U")
    assert git("diff", "--cached", "--name-only") == "content.md"
    assert (repo / "content.md").read_text() == "PR content\n"
    # the checked-out tooling is not touched by the merge
    assert (repo / "code" / "json.py").read_text() == "tooling\n"


def test_drop_keeps_the_branch_code_before_the_split(split_repo):
    repo, base, topic = split_repo
    git = git_in(repo)
    git("checkout", "-q", "-f", "-b", "before-split", base)
    (repo / "code" / "json.py").write_text("domains = ['branch']\n")
    git("commit", "-q", "-am", "branch changes its code")
    replay = git_ifc._replay_source_oid(repo, make_pr(15, base), topic, "drop")
    assert git_ifc._merge_replay(repo, replay).returncode == 0
    assert (repo / "code" / "json.py").read_text() == "domains = ['branch']\n"
    assert (repo / "content.md").read_text() == "PR content\n"


def test_lists_the_code_changes_of_each_pr(split_repo, monkeypatch):
    repo, base, topic = split_repo
    git = git_in(repo)
    git("update-ref", "refs/pull/15/head", topic)
    git("update-ref", "refs/pull/16/head", base)
    git("remote", "add", "upstream", str(repo))
    found = git_ifc.check_tooling_changes(repo, "upstream", [make_pr(15, base), make_pr(16, base)])
    assert found == {15: ["code/json.py"]}


def all_prs_main(monkeypatch, repo, offenders, mode):
    monkeypatch.setattr(xmi_merge, "_repo_root", lambda: repo)
    monkeypatch.setattr(git_ifc, "_remote_name", lambda *_: "upstream")
    monkeypatch.setattr(git_ifc, "_repository_name", lambda *_: "owner/repo")
    monkeypatch.setattr(git_ifc, "selectable_pull_requests_by_code", lambda *_a, **_k: [make_pr(15, "b" * 40), make_pr(16, "b" * 40)])
    monkeypatch.setattr(git_ifc, "check_tooling_changes", lambda *_: offenders)
    merged = []
    monkeypatch.setattr(git_ifc, "start_pr_merges", lambda _repo, selectors, **kwargs: merged.append((selectors, kwargs["tooling"])) or 0)
    argv = ["pr", "merge", "--auto", "--all-prs", "--codes-only", "--label", "x"]
    return git_ifc.main(argv + (["--tooling-changes", mode] if mode else [])), merged


def test_all_prs_fails_before_merging_when_a_pr_changes_code(tmp_path, monkeypatch, capsys):
    result, merged = all_prs_main(monkeypatch, tmp_path, {16: ["code/json.py"]}, None)
    assert result == 2
    assert merged == []
    err = capsys.readouterr().err
    assert "PR #16 [TM16] Topic changes code/: code/json.py" in err
    assert "nothing was merged" in err


def test_all_prs_with_drop_merges_everything(tmp_path, monkeypatch, capsys):
    result, merged = all_prs_main(monkeypatch, tmp_path, {16: ["code/json.py"]}, "drop")
    assert result == 0
    assert merged == [(["15", "16"], "drop")]
    assert "merged without its changes to code/: code/json.py" in capsys.readouterr().err


def test_generator_runs_from_the_tooling_with_the_content_as_repo_dir(tmp_path, monkeypatch):
    seen = {}

    def fake_run(args, cwd, env, **_kwargs):
        seen.update(args=args, cwd=cwd, repo_dir=env["REPO_DIR"])
        return type("Result", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr(xmi_merge.subprocess, "run", fake_run)
    assert xmi_merge.run_generator(tmp_path) == (0, "")
    assert seen["cwd"] == Path(xmi_merge.__file__).resolve().parents[1]
    assert (seen["cwd"] / "generators").is_dir()
    assert seen["repo_dir"] == str(tmp_path)
    assert seen["args"][3] == str(tmp_path / "schemas" / "ifc4x3_add2.uml")


def test_repo_root_must_be_the_content(tmp_path, monkeypatch):
    git_in(tmp_path)("init", "-q")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="no schemas/"):
        xmi_merge._repo_root()
    (tmp_path / "schemas").mkdir()
    assert xmi_merge._repo_root() == tmp_path.resolve()


def test_install_puts_the_uml_attribute_in_the_local_attributes(tmp_path):
    git = git_in(tmp_path)
    git("init", "-q")
    for _ in range(2):
        xmi_merge.install_driver(tmp_path, Path(xmi_merge.__file__))
    attributes = (tmp_path / ".git" / "info" / "attributes").read_text().splitlines()
    assert attributes.count("schemas/*.uml merge=ifc-xmi") == 1
    assert git("check-attr", "merge", "--", "schemas/x.uml") == "schemas/x.uml: merge: ifc-xmi"
    assert not (tmp_path / ".gitattributes").exists()


def test_parser_refuses_code_changes_by_default():
    args = git_ifc.build_parser().parse_args(["pr", "merge", "--all-prs"])
    assert args.tooling_changes == "fail"


def test_alias_and_driver_keep_the_python_of_a_virtualenv(tmp_path, monkeypatch):
    # a virtualenv's python is a symlink to the base interpreter, which lacks its packages
    venv_python = tmp_path / "venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.symlink_to(Path(git_ifc.sys.executable).resolve())
    monkeypatch.setattr(git_ifc.sys, "executable", str(venv_python))
    assert xmi_merge._driver_command(Path(xmi_merge.__file__)).startswith(str(venv_python) + " ")
    repo = tmp_path / "content"
    (repo / "schemas").mkdir(parents=True)
    git_in(repo)("init", "-q")
    git_ifc.install_command(repo, None)
    assert git_in(repo)("config", "alias.ifc").startswith(f"!{venv_python} ")
