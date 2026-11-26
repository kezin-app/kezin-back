from app.modules.auth.infrastructure.integrations.bcrypt_password_hasher import BcryptPasswordHasher


def test_password_hasher_verifies_otp_hashes() -> None:
    hasher = BcryptPasswordHasher()

    otp_hash = hasher.hash_otp("000000")

    assert hasher.verify_otp("000000", otp_hash)
    assert not hasher.verify_otp("111111", otp_hash)
