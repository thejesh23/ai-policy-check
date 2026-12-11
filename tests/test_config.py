import re

import pytest

from aipolicy import config


def write(tmp_path, text):
    f = tmp_path / "ai-policy.toml"
    f.write_text(text)
    return f


def test_presets_load():
    for name in config.preset_names():
        p = config.load(preset=name)
        assert p.project and p.trailer == "Assisted-by"
    assert set(config.preset_names()) >= {"generic", "nixpkgs", "llvm"}


def test_file_overrides_preset(tmp_path):
    p = config.load(write(tmp_path, 'preset = "nixpkgs"\nproject = "My fork"\n[commits]\nseverity = "warning"\n'))
    assert p.project == "My fork"
    assert p.commit_severity == "warning"
    assert p.trailer_required is True  # kept from the preset
    assert p.source == f"preset nixpkgs + {tmp_path / 'ai-policy.toml'}"


@pytest.mark.parametrize("text, message", [
    ('[commits]\ntrailr = "x"\n', "Unknown setting(s) in [commits]: trailr"),
    ('[commits]\ntrailer_pattern = "("\n', "not a valid regular expression"),
    ('[commits]\nseverity = "fatal"\n', "severity must be one of"),
    ('[[pr.checkbox]]\nwhen = "always"\n', "needs a 'text'"),
    ('[[pr.checkbox]]\ntext = "x"\nwhen = "sometimes"\n', "'when' must be"),
    ('[[pr.choice]]\noptions = ["only one"]\n', "at least two"),
    ('[[pr.choice]]\noptions = ["a", "b"]\nai_option = "c"\n', "must be one of its"),
    ('preset = "nope"\n', "no preset called 'nope'"),
    ("not = toml = at all", "not valid TOML"),
])
def test_config_errors(tmp_path, text, message):
    with pytest.raises(config.ConfigError, match=re.escape(message)):
        config.load(write(tmp_path, text))


def test_no_policy():
    with pytest.raises(config.ConfigError, match="No policy found"):
        config.load()


def test_find_config(tmp_path):
    assert config.find_config(tmp_path) is None
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "ai-policy.toml").write_text("")
    assert config.find_config(tmp_path) == tmp_path / ".github" / "ai-policy.toml"
