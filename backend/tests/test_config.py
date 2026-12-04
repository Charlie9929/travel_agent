import pytest

from app.core.config import Settings


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("true", True),
        ("debug", True),
        ("false", False),
        ("release", False),
        ("production", False),
    ],
)
def test_debug_accepts_common_environment_labels(raw_value: str, expected: bool) -> None:
    assert Settings(debug=raw_value).debug is expected
