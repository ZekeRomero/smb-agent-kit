import shutil

import pytest
import yaml

from agent_kit.cli import main

from conftest import EXAMPLES

COMPLETE = str(EXAMPLES / "intake.yaml")
INCOMPLETE = str(EXAMPLES / "intake_incomplete.yaml")


def test_check_exits_0_when_ready(capsys):
    assert main(["check", COMPLETE]) == 0
    out = capsys.readouterr().out
    assert "Readiness review: Front Range Auto Repair" in out
    assert "100/100 - READY" in out


def test_check_exits_1_with_blockers_and_prints_them(capsys):
    assert main(["check", INCOMPLETE]) == 1
    out = capsys.readouterr().out
    assert "NOT READY" in out and "BLOCKER  hand_off.to" in out


def test_check_exits_0_with_only_warnings(tmp_path, capsys):
    text = (EXAMPLES / "intake.yaml").read_text().replace("calls_per_day: 40", "")
    text = text.replace("    price: Free\n", "")
    path = tmp_path / "intake.yaml"
    path.write_text(text)
    assert main(["check", str(path)]) == 0
    assert "READY (1 warning, 1 info)" in capsys.readouterr().out


def test_missing_file_exits_2(tmp_path, capsys):
    assert main(["check", str(tmp_path / "missing.yaml")]) == 2
    assert "Intake error:" in capsys.readouterr().err


def test_invalid_file_exits_2_and_names_the_field(tmp_path, capsys):
    path = tmp_path / "intake.yaml"
    path.write_text("business: {name: Shop}\nhours: {mon: whenever}\n")
    for command in (["check", str(path)], ["build", str(path), "-o", str(tmp_path / "o")]):
        assert main(command) == 2
        assert "hours.mon" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_build_writes_three_files(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["build", COMPLETE, "-o", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == \
        ["DEPLOYMENT_PLAN.md", "business.yaml", "scenarios.yaml"]
    assert yaml.safe_load((out / "business.yaml").read_text())["phone"] == "(303) 555-0142"
    assert len(yaml.safe_load((out / "scenarios.yaml").read_text())) == 21
    printed = capsys.readouterr().out
    assert printed.count("wrote ") == 3 and "21 scenario(s)" in printed


def test_build_refuses_when_there_are_blockers(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["build", INCOMPLETE, "-o", str(out)]) == 1
    err = capsys.readouterr().err
    assert "Not building: 1 blocker(s)" in err and "hand_off.to" in err
    assert not out.exists()


def test_build_force_writes_files_and_keeps_the_warning_in_the_plan(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["build", INCOMPLETE, "-o", str(out), "--force"]) == 0
    assert "because of --force" in capsys.readouterr().err
    assert "built with open blockers" in (out / "DEPLOYMENT_PLAN.md").read_text()


def test_build_defaults_to_an_out_folder(tmp_path, monkeypatch):
    shutil.copy(COMPLETE, tmp_path / "intake.yaml")
    monkeypatch.chdir(tmp_path)
    assert main(["build", "intake.yaml"]) == 0
    assert (tmp_path / "out" / "business.yaml").exists()


def test_a_command_is_required():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2
