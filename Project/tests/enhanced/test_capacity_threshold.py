"""An interrupted screen must not promote a partial tier into long-window evidence."""

from types import SimpleNamespace

from scripts import capacity_test


def test_incomplete_screen_does_not_launch_long_window(tmp_path, monkeypatch):
    launches = []

    def interrupted(folder, levels, warmup, duration, repeats, *, mixed_only):
        launches.append(folder.name)
        # A killed screen can leave all three summaries for an early tier.
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "protocol.json").write_text(
            '{"c_binary":"bin/mcm-server","sha256":{}}'
        )
        return False

    monkeypatch.setattr(capacity_test, "load_run", interrupted)
    monkeypatch.setattr(
        capacity_test,
        "rounds",
        lambda folder, n, repeats: [{"passed": True, "measure": {"p95_ms": 5}}]
        * repeats
        if n == 4
        else [None] * repeats,
    )
    args = SimpleNamespace(output=tmp_path, full=False, continue_screen=False)
    assert not capacity_test.main(args)
    assert launches == ["screen"]
    result = capacity_test.read(tmp_path / "capacity.json")
    assert result["passed"] is False and result["skipped"]
