"""PromptPay QR (มาตรฐาน EMVCo / Thai QR Payment) สร้างบน Pi เอง ไม่ต้องใช้เน็ต

payload = ชุด TLV (id 2 หลัก + ความยาว 2 หลัก + ค่า) ปิดท้ายด้วย CRC-16/CCITT-FALSE
"""

from __future__ import annotations

import io
import re

import qrcode

PROMPTPAY_AID = "A000000677010111"


def crc16(data: str) -> str:
    crc = 0xFFFF
    for byte in data.encode("ascii"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def _tlv(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def _digits(target: str) -> str:
    return re.sub(r"\D", "", target)


def build_payload(target: str, amount: int | None) -> str:
    """target = เบอร์มือถือ 10 หลัก หรือเลขบัตรประชาชน/เลขผู้เสียภาษี 13 หลัก"""
    num = _digits(target)
    if len(num) not in (10, 13):
        raise ValueError("PromptPay ID must be a 10-digit phone or 13-digit ID number")
    if len(num) == 13:
        account = _tlv("02", num)
    else:
        # เบอร์มือถือ: ตัด 0 หน้า เติมรหัสประเทศ 66 แล้วเติม 0 ซ้ายให้ครบ 13 หลัก
        account = _tlv("01", ("66" + num.lstrip("0")).rjust(13, "0"))

    data = _tlv("00", "01")
    data += _tlv("01", "12" if amount else "11")  # 12 = ใช้ครั้งเดียวมียอด, 11 = ใช้ซ้ำได้
    data += _tlv("29", _tlv("00", PROMPTPAY_AID) + account)
    data += _tlv("58", "TH")
    data += _tlv("53", "764")  # THB
    if amount:
        data += _tlv("54", f"{amount:.2f}")
    data += "6304"
    return data + crc16(data)


def qr_png(payload: str) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
    return buf.getvalue()


def mask_id(target: str) -> str:
    """แสดงแค่ 4 หลักท้าย: 0812345678 → xxx-xxx-5678"""
    num = _digits(target)
    if len(num) == 10:
        return f"xxx-xxx-{num[-4:]}"
    return "x" * max(len(num) - 4, 0) + num[-4:]
