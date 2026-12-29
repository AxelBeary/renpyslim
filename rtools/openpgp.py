"""最小 OpenPGP 校验器：只支持 Ren'Py 发布文件使用的 clearsign + RSA + SHA-2。

范围刻意很窄（也便于审计）：
- ASCII-armored clearsigned text（RFC 4880 §7）；
- 公钥只读第一把 v4 RSA 主钥；签名只接受 v4、RSA、canonical text 类型；
- 哈希只支持 SHA-256 / SHA-512；
- 公钥指纹由调用方固定传入并强制比对；
- 不做密钥有效期/吊销/UID 认证——信任锚是调用方固定的公钥指纹。

任何超出支持范围或格式不对的内容一律抛 OpenPGPError（fail closed），
不把无法校验的输入当通过。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Iterator


class OpenPGPError(ValueError):
    """OpenPGP 数据无法通过校验（格式不支持或签名不成立）。"""


_BEGIN_SIGNED = "-----BEGIN PGP SIGNED MESSAGE-----"
_BEGIN_SIGNATURE = "-----BEGIN PGP SIGNATURE-----"
_END_SIGNATURE = "-----END PGP SIGNATURE-----"
_SUBPACKET_ISSUER_FPR = 33
_SUBPACKET_ISSUER_KEYID = 16
# RFC 4880 §9.1：1=RSA Encrypt or Sign，3=RSA Sign-Only；2 是 Encrypt-Only 不得用于验签。
_RSA_ALGOS = frozenset({1, 3})
# RFC 4880 §9.4。
_HASH_ALGOS = {8: "sha256", 10: "sha512"}
# 本最小校验器理解并允许带 critical 位（0x80）的子包类型。
_KNOWN_SUBPACKET_TYPES = frozenset({2, _SUBPACKET_ISSUER_KEYID, _SUBPACKET_ISSUER_FPR})
# RFC 8017 PKCS#1 v1.5 DigestInfo 的 DER 前缀，后接哈希值。
_DIGEST_INFO = {
    "sha256": bytes.fromhex("3031300d060960864801650304020105000420"),
    "sha512": bytes.fromhex("3051300d060960864801650304020305000440"),
}


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise OpenPGPError(message)


def _armor_body(text: str, begin: str, end: str) -> bytes:
    """取 ASCII armor 的 base64 正文；忽略头、CRC 和尾。"""
    parts = text.split(begin, 1)
    _need(len(parts) == 2, "缺少 ASCII armor 起始行")
    parts = parts[1].split(end, 1)
    _need(len(parts) == 2, "缺少 ASCII armor 结束行")
    lines = parts[0].replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # armor 头（Comment/Version 等）含冒号；第一行正文是第一条纯 base64 行。
    i = 0
    while i < len(lines) and (not lines[i].strip() or ":" in lines[i]):
        i += 1
    payload: list[str] = []
    for line in lines[i:]:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("="):
            break  # CRC24 行
        payload.append(stripped)
    _need(bool(payload), "ASCII armor 没有正文")
    try:
        return base64.b64decode("".join(payload), validate=True)
    except (ValueError, TypeError) as exc:
        raise OpenPGPError("ASCII armor 的 base64 正文无效") from exc


def _read_packets(data: bytes) -> list[tuple[int, bytes]]:
    """按 RFC 4880 §4.2 读包；不支持 partial body 长度。"""
    packets: list[tuple[int, bytes]] = []
    p = 0
    while p < len(data):
        header = data[p]
        _need(bool(header & 0x80), "数据包头无效")
        p += 1
        if header & 0x40:  # new format
            tag = header & 0x3F
            _need(p < len(data), "数据包长度截断")
            first = data[p]
            p += 1
            if first < 192:
                length = first
            elif first < 224:
                _need(p < len(data), "数据包长度截断")
                length = ((first - 192) << 8) + data[p] + 192
                p += 1
            elif first == 255:
                _need(p + 4 <= len(data), "数据包长度截断")
                length = int.from_bytes(data[p:p + 4], "big")
                p += 4
            else:
                raise OpenPGPError("不支持 partial body 长度")
        else:  # old format
            tag = (header >> 2) & 0x0F
            length_type = header & 0x03
            if length_type == 0:
                _need(p + 1 <= len(data), "数据包长度截断")
                length = data[p]
                p += 1
            elif length_type == 1:
                _need(p + 2 <= len(data), "数据包长度截断")
                length = int.from_bytes(data[p:p + 2], "big")
                p += 2
            elif length_type == 2:
                _need(p + 4 <= len(data), "数据包长度截断")
                length = int.from_bytes(data[p:p + 4], "big")
                p += 4
            else:
                length = len(data) - p
        _need(tag != 0, "数据包 tag 为 0")
        _need(p + length <= len(data), "数据包正文截断")
        packets.append((tag, data[p:p + length]))
        p += length
    _need(bool(packets), "没有 OpenPGP 数据包")
    return packets


def _read_mpi(buf: bytes, pos: int) -> tuple[int, int]:
    _need(pos + 2 <= len(buf), "MPI 长度截断")
    bits = int.from_bytes(buf[pos:pos + 2], "big")
    nbytes = (bits + 7) // 8
    pos += 2
    _need(pos + nbytes <= len(buf), "MPI 数据截断")
    return int.from_bytes(buf[pos:pos + nbytes], "big"), pos + nbytes


def _subpackets(data: bytes) -> Iterator[tuple[int, bytes]]:
    i = 0
    while i < len(data):
        first = data[i]
        i += 1
        if first < 192:
            length = first
        elif first < 255:
            _need(i < len(data), "子包长度截断")
            length = ((first - 192) << 8) + data[i] + 192
            i += 1
        else:
            _need(i + 4 <= len(data), "子包长度截断")
            length = int.from_bytes(data[i:i + 4], "big")
            i += 4
        _need(length >= 1, "子包长度无效")
        _need(i + length <= len(data), "子包数据截断")
        yield data[i], data[i + 1:i + length]
        i += length


def _parse_public_key(text: str, expected_fingerprint: str) -> tuple[int, int]:
    """取第一把 v4 RSA 主钥的 (n, e)；指纹必须等于固定值。"""
    packets = _read_packets(_armor_body(
        text, "-----BEGIN PGP PUBLIC KEY BLOCK-----",
        "-----END PGP PUBLIC KEY BLOCK-----"))
    body = next((packet for tag, packet in packets if tag == 6), None)
    _need(body is not None, "公钥块里没有公钥包")
    assert body is not None
    _need(6 <= len(body) <= 65535 and body[0] == 4, "只支持 v4 公钥")
    _need(body[5] in _RSA_ALGOS, "固定公钥不是 RSA 算法")
    fpr = hashlib.sha1(b"\x99" + len(body).to_bytes(2, "big") + body).hexdigest().upper()
    _need(fpr == expected_fingerprint.replace(" ", "").upper(),
          "公钥指纹与固定值不一致")
    n, pos = _read_mpi(body, 6)
    e, pos = _read_mpi(body, pos)
    _need(pos == len(body), "公钥包有多余数据")
    _need(n.bit_length() >= 2048, "公钥位数过小")
    _need(e > 1 and e & 1, "公钥指数无效")
    return n, e


def _parse_signature(body: bytes, expected_fpr: str) -> tuple[str, bytes, int, int]:
    """解析 v4 RSA canonical-text 签名；返回 (哈希名, 元数据, left16, sig_int)。"""
    _need(len(body) >= 10, "签名包过短")
    _need(body[0] == 4, "只支持 v4 签名")
    _need(body[1] == 0x01, "只支持 canonical text 签名")
    _need(body[2] in _RSA_ALGOS, "签名不是 RSA 算法")
    hash_name = _HASH_ALGOS.get(body[3])
    _need(hash_name is not None, "不支持的哈希算法")
    assert hash_name is not None
    hashed_len = int.from_bytes(body[4:6], "big")
    hashed_end = 6 + hashed_len
    _need(hashed_end + 2 <= len(body), "签名子包长度截断")
    hashed = body[6:hashed_end]
    pos = hashed_end
    unhashed_len = int.from_bytes(body[pos:pos + 2], "big")
    pos += 2
    _need(pos + unhashed_len + 2 <= len(body), "未哈希子包长度截断")
    unhashed = body[pos:pos + unhashed_len]
    pos += unhashed_len
    left16 = int.from_bytes(body[pos:pos + 2], "big")
    pos += 2
    sig_int, end = _read_mpi(body, pos)
    _need(end == len(body), "签名包有多余数据")
    issuer_fpr: str | None = None
    issuer_keyid: bytes | None = None
    for st, sp in list(_subpackets(hashed)) + list(_subpackets(unhashed)):
        is_critical = bool(st & 0x80)
        sub_type = st & 0x7F
        if is_critical and sub_type not in _KNOWN_SUBPACKET_TYPES:
            raise OpenPGPError(f"签名包含不支持的关键子包类型：{sub_type}")
        if sub_type == _SUBPACKET_ISSUER_FPR and len(sp) == 21 and sp[0] == 4:
            issuer_fpr = sp[1:].hex().upper()
        elif sub_type == _SUBPACKET_ISSUER_KEYID and len(sp) == 8:
            issuer_keyid = sp
    expected = expected_fpr.replace(" ", "").upper()
    if issuer_fpr is not None:
        _need(issuer_fpr == expected, "签名签发者指纹与固定公钥不一致")
    if issuer_keyid is not None:
        _need(issuer_keyid == bytes.fromhex(expected)[-8:],
              "签名签发者 Key ID 与固定公钥不一致")
    return hash_name, body[:6 + hashed_len], left16, sig_int


def _parse_clearsigned(text: str) -> tuple[list[str], bytes, str | None]:
    """返回 (已去 dash 转义的正文行, 签名包 body, Hash 头)。"""
    normalized = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    _need(bool(lines) and lines[0].strip() == _BEGIN_SIGNED,
          "不是以 PGP SIGNED MESSAGE 开始的文件")
    sep = 1
    while sep < len(lines) and lines[sep].strip() != "":
        sep += 1
    _need(sep < len(lines), "cleartext 头后缺少空行")
    hash_header = None
    for line in lines[1:sep]:
        if line.strip().lower().startswith("hash:"):
            hash_header = line.split(":", 1)[1].strip().lower()
            break
    sig_idx = next((i for i in range(sep + 1, len(lines))
                    if lines[i].strip() == _BEGIN_SIGNATURE), None)
    _need(sig_idx is not None, "cleartext 后没有 PGP SIGNATURE")
    assert sig_idx is not None
    cleartext_lines = lines[sep + 1:sig_idx]
    _need(bool(cleartext_lines), "SIGNED MESSAGE 没有正文")
    unescaped = [line[2:] if line.startswith("- ") else line
                 for line in cleartext_lines]
    end_idx = next((i for i in range(sig_idx + 1, len(lines))
                    if lines[i].strip() == _END_SIGNATURE), None)
    _need(end_idx is not None, "PGP SIGNATURE 缺少结束行")
    assert end_idx is not None
    sig_armor = "\n".join(lines[sig_idx:end_idx + 1])
    sig_packets = _read_packets(_armor_body(
        sig_armor, _BEGIN_SIGNATURE, _END_SIGNATURE))
    sig_body = next((packet for tag, packet in sig_packets if tag == 2), None)
    _need(sig_body is not None, "签名块里没有签名包")
    assert sig_body is not None
    return unescaped, sig_body, hash_header


def verify_clearsigned(text: str, public_key_armor: str,
                       expected_fingerprint: str) -> str:
    """校验 clearsigned 文本与固定公钥；成功返回 cleartext（LF 行尾）。"""
    fpr = expected_fingerprint.replace(" ", "").upper()
    _need(len(fpr) == 40 and all(c in "0123456789ABCDEF" for c in fpr),
          "固定公钥指纹格式无效")
    cleartext_lines, sig_body, hash_header = _parse_clearsigned(text)
    n, e = _parse_public_key(public_key_armor, fpr)
    hash_name, meta, left16, sig_int = _parse_signature(sig_body, fpr)
    if hash_header:
        wanted = {part.strip().upper() for part in hash_header.split(",")}
        _need(hash_name.upper() in wanted, "Hash 头与签名哈希算法不一致")
    digest = hashlib.new(hash_name)
    # RFC 4880 §7.1：clearsigned 正文算摘要前须裁掉每行末尾空格与制表符。
    canonical = "\r\n".join(line.rstrip(" \t") for line in cleartext_lines)
    digest.update(canonical.encode("utf-8"))
    digest.update(meta)
    digest.update(b"\x04\xff" + len(meta).to_bytes(4, "big"))
    hashed = digest.digest()
    _need((hashed[0] << 8 | hashed[1]) == left16, "签名哈希前缀不匹配")
    _need(sig_int < n, "RSA 签名值越界")
    k = (n.bit_length() + 7) // 8
    em = pow(sig_int, e, n).to_bytes(k, "big")
    digest_info = _DIGEST_INFO[hash_name] + hashed
    _need(k > len(digest_info) + 3, "公钥长度不足")
    expected = b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3) + b"\x00" + digest_info
    _need(hmac.compare_digest(em, expected), "RSA 签名不匹配")
    return "\n".join(cleartext_lines)
