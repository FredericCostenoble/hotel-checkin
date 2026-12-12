from hotel_checkin.pms.lighthouse_browser import totp


def test_totp_rfc6238_vectors():
    # RFC 6238, bijlage B (SHA1, geheim "12345678901234567890"), laatste 6 cijfers
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp(secret, at=59) == "287082"
    assert totp(secret, at=1111111109) == "081804"
    assert totp(secret, at=2000000000) == "279037"


def test_totp_accepts_spaces_and_lowercase():
    assert totp("gezd gnbv gy3t qojq gezd gnbv gy3t qojq", at=59) == "287082"
