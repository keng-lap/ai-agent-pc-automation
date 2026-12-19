from calculator import add


def test_adds_positive_integers() -> None:
    assert add(2, 3) == 5


def test_adds_negative_and_positive_integers() -> None:
    assert add(-2, 2) == 0


def test_adds_two_negative_integers() -> None:
    assert add(-2, -3) == -5
