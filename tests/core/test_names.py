"""core/storage/names: the characters a project, group or firmware name cannot contain."""

import pytest

from embr.core.storage.names import FORBIDDEN, check_name, clean_name, invalid_characters


@pytest.mark.parametrize("char", [*FORBIDDEN, "\t", "\n", "\x00", "\x7f"])
def test_each_forbidden_character_is_refused(char: str) -> None:
    name = f"a{char}b"
    assert invalid_characters(name) == char
    with pytest.raises(ValueError, match="a name cannot contain"):
        check_name(name)
    assert clean_name(name) == "a_b"


VALID = ["主板 固件", "env_test · esp32s3", "App (2)", "v1.2.0-rc.1", "a'b", "x&y#z%", "", "end."]


@pytest.mark.parametrize("name", VALID)
def test_everything_else_is_a_valid_name(name: str) -> None:
    assert invalid_characters(name) == ""
    assert check_name(name) == name
    assert clean_name(name) == name


def test_the_characters_are_listed_once_in_order() -> None:
    assert FORBIDDEN == '/\\:*?"<>|'
    assert invalid_characters('a:b/c:d"') == ':/"'
    assert clean_name('a:b/c:d"') == "a_b_c_d_"
