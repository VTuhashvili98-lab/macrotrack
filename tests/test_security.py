from macrotrack.security import hash_password, verify_password


def test_hash_password() -> None:
    password = "123"

    hashed_password = hash_password(password)

    assert hashed_password != password
    assert verify_password(password, hashed_password)
