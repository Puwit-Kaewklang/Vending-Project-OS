from backend.core.promptpay import build_payload, crc16, mask_id, qr_png


def test_crc16_check_value():
    # ค่าตรวจมาตรฐานของ CRC-16/CCITT-FALSE
    assert crc16("123456789") == "29B1"


def test_payload_phone_with_amount():
    p = build_payload("081-234-5678", 44)
    assert p.startswith("000201010212")
    assert "29370016A00000067701011101130066812345678" in p
    assert "5802TH" in p and "5303764" in p
    assert "540544.00" in p
    assert p[-8:-4] == "6304"
    assert p[-4:] == crc16(p[:-4])


def test_payload_without_amount_is_static():
    p = build_payload("0812345678", None)
    assert p.startswith("000201010211")
    assert "53037646304" in p  # ไม่มี tag 54 (ยอดเงิน)


def test_payload_national_id():
    p = build_payload("1234567890123", 10)
    assert "02131234567890123" in p


def test_qr_png_is_png():
    assert qr_png(build_payload("0812345678", 10)).startswith(b"\x89PNG")


def test_mask_id():
    assert mask_id("0812345678") == "xxx-xxx-5678"
    assert mask_id("1234567890123") == "xxxxxxxxx0123"


def test_payload_rejects_wrong_length():
    import pytest

    with pytest.raises(ValueError):
        build_payload("123456789012345", 10)  # e-wallet 15 หลัก ยังไม่รองรับ
