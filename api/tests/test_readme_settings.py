"""The deployment section of the README must document every setting."""

from pathlib import Path

from pydantic import AliasChoices

from config.settings import Settings

README = (Path(__file__).resolve().parent.parent / "README.md").read_text()


def _env_names(name: str, field) -> list[str]:
    alias = field.validation_alias
    if isinstance(alias, AliasChoices):
        return [choice for choice in alias.choices if isinstance(choice, str)]
    if isinstance(alias, str):
        return [alias]
    return [f"APP_{name.upper()}"]


def test_every_setting_is_documented():
    missing = [
        env
        for name, field in Settings.model_fields.items()
        for env in _env_names(name, field)
        if env not in README
    ]
    assert not missing, f"settings missing from README.md: {missing}"
