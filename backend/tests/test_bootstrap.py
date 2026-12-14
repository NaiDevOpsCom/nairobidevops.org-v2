import os
from pathlib import Path

import pytest

from config.bootstrap import _load_env_file


def test_env_file_loads_without_overriding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = tmp_path / "x.env"
    env.write_text("# c\nA_NEW=1\nQUOTED='two words'\nALREADY=file\n")
    monkeypatch.setenv("ALREADY", "shell")
    monkeypatch.delenv("A_NEW", raising=False)
    monkeypatch.delenv("QUOTED", raising=False)
    _load_env_file(env)
    assert os.environ["A_NEW"] == "1"
    assert os.environ["QUOTED"] == "two words"
    assert os.environ["ALREADY"] == "shell"
