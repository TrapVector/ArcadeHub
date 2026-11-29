from arcadehub.core.placeholder import placeholder


def test_core_placeholder() -> None:
    assert placeholder() == "core"
