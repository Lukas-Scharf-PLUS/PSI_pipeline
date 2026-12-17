"""Tests for the command line entry point (snap_stamps/__main__.py)."""

from snap_stamps import __main__ as command_line


def test_resume_option():
    assert command_line.parse_arguments(["run", "config.yaml", "--resume"]).resume
    assert not command_line.parse_arguments(["run", "config.yaml"]).resume


def test_resume_is_passed_to_the_stamps_step_only(monkeypatch):
    from snap_stamps import ps_export, pystamps_step

    received = {}
    monkeypatch.setattr(pystamps_step, "run_pystamps",
                        lambda config, resume=False: received.update(stamps=resume))
    monkeypatch.setattr(ps_export, "run_export", lambda config: received.update(export=config))

    command_line.run_step("stamps", "config", resume=True)
    command_line.run_step("export", "config", resume=True)

    assert received == {"stamps": True, "export": "config"}
