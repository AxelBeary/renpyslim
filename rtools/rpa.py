"""RPA 封包读写：纯 Python 实现 Ren'Py 归档格式（RPA-2.0 / RPA-3.0）。

格式说明（逐行对照官方实现校准：写入器 launcher/game/archiver.rpy，
读取器 renpy/loader.py）：
- 头部在文件**开头**，一行 ASCII：
    RPA-3.0 <16位十六进制索引偏移> <8位十六进制混淆密钥>
    RPA-2.0 <16位十六进制索引偏移>
  官方写入器先写占位头部，写完后回到文件头覆写真实值。
- 索引偏移处开始是 zlib 压缩的 pickle 字典：
    { 文件名: [(偏移, 长度, 前缀字节)...] }
  RPA-3.0（官方现行写法）中索引里的偏移和长度都要与密钥异或还原；
  每个条目的前缀字段存前 25 字节（旧版混淆用，官方现行写空），
  文件体中对应位置的前缀是冗余副本，读取时跳过。
"""
from __future__ import annotations

import hashlib
import logging
import pickle
import zlib
from pathlib import Path
from typing import BinaryIO, Dict, List, Tuple

logger = logging.getLogger(__name__)

PREFIX_LEN = 25
OFFICIAL_KEY = 0x42424242   # 官方固定密钥（减少版本间差异）
HEADER_PLACEHOLDER = b"RPA-3.0 XXXXXXXXXXXXXXXX XXXXXXXX\n"

Entry = List[Tuple[int, int, bytes]]   # [(offset, length, prefix), ...]


class RpaError(Exception):
    pass


class _SafeUnpickler(pickle.Unpickler):
    """受限反序列化：RPA 索引只应包含基础数据类型。

    Ren'Py 封包格式规定索引是 pickle，无法换成 JSON；
    这里白名单限制只允许基础类型，防止恶意封包借 pickle 执行代码。
    """

    # 注意：pickle 协议 2 用 __builtin__ 而非 builtins，两个都要放行
    _SAFE_GLOBALS = {
        (mod, name)
        for mod in ("builtins", "__builtin__")
        for name in ("dict", "list", "tuple", "str", "int", "bytes", "bool", "float")
    }

    def find_class(self, module: str, name: str):
        if (module, name) in self._SAFE_GLOBALS:
            return super().find_class(module, name)
        # pickle 协议 2 用 _codecs.encode 构造 bytes，纯函数无副作用，放行
        if module == "_codecs" and name == "encode":
            import _codecs
            return _codecs.encode
        raise RpaError(f"封包索引含不安全类型：{module}.{name}")


def _loads_safe(raw: bytes):
    import io
    return _SafeUnpickler(io.BytesIO(raw)).load()


class RpaArchive:
    """只读方式打开一个 RPA 封包。"""

    def __init__(self, path: str):
        self.path = path
        self.version: str = ""
        self.key: int = 0
        self._entries: Dict[str, Entry] = {}
        self._f: BinaryIO = open(path, "rb")
        try:
            self._read_index()
        except BaseException:
            self.close()
            raise

    def _read_index(self) -> None:
        header = self._f.readline().strip().decode("ascii", "replace")
        parts = header.split(" ")
        if len(parts) >= 2 and parts[0] in ("RPA-2.0", "RPA-3.0"):
            self.version = parts[0]
            try:
                offset = int(parts[1], 16)
            except ValueError:
                raise RpaError(f"无法解析封包头部偏移：{self.path}")
            if self.version == "RPA-3.0":
                if len(parts) < 3:
                    raise RpaError(f"RPA-3.0 封包缺少密钥：{self.path}")
                # 兼容多密钥字段：官方引擎会把偏移后的所有十六进制字段
                # 全部异或成真实密钥（部分魔改工具会写多个字段）
                try:
                    key = 0
                    for fld in parts[2:]:
                        key ^= int(fld, 16)
                except ValueError:
                    raise RpaError(f"无法解析封包密钥：{self.path}")
                self.key = key
        else:
            self._f.close()
            raise RpaError(f"不是可识别的 RPA 封包：{self.path}")

        self._f.seek(0, 2)
        file_size = self._f.tell()
        if offset < 0 or offset > file_size:
            raise RpaError(f"封包索引偏移越界：{self.path}")
        self._f.seek(offset)
        raw = self._f.read()
        try:
            _MAX_INDEX_BYTES = 64 * 1024 * 1024
            _dc = zlib.decompressobj()
            _unpacked = _dc.decompress(raw, _MAX_INDEX_BYTES + 1)
            if len(_unpacked) > _MAX_INDEX_BYTES or _dc.unconsumed_tail:
                raise RpaError(f"封包索引解压体积超限（>64MB）：{self.path}")
            index = _loads_safe(_unpacked)
        except RpaError:
            raise
        except Exception as e:
            raise RpaError(f"封包索引损坏或版本不兼容：{self.path}（{e}）")
        if not isinstance(index, dict):
            raise RpaError(f"封包索引格式异常：{self.path}")

        # 归一化：条目可能是单个元组或元组列表；RPA-2.0 无前缀
        # RPA-3.0 有两代写法，用前缀字段自动区分：
        #   现行官方（8.x）：前缀为空，偏移、长度都异或
        #   旧版（7.x 及更早）：前缀存前 25 字节，只有偏移异或
        # 审核修复（中-12）：索引来自不可信 pickle，整段包 try 把
        # TypeError/ValueError 转 RpaError——一个结构异常的 .rpa
        # 应该被跳过而非让整个扫描/优化任务崩溃
        try:
            new_style = all(
                (seg[2] == b"" if len(seg) == 3 else True)
                for value in index.values()
                for seg in ([value] if isinstance(value, tuple) else value)
            )
            for name, value in index.items():
                if isinstance(value, tuple):
                    value = [value]
                norm: Entry = []
                for seg in value:
                    if len(seg) == 3:
                        off, length, prefix = seg
                        if not isinstance(prefix, bytes):
                            prefix = bytes(prefix)
                    elif len(seg) == 2:
                        off, length = seg
                        prefix = b""
                    else:
                        raise RpaError(f"封包条目格式异常：{name}")
                    # 显式类型校验：脏索引可能塞进非整数
                    if not isinstance(off, int) or not isinstance(length, int) \
                            or off < 0 or length < 0:
                        raise RpaError(f"封包条目偏移/长度异常：{name}")
                    if self.version == "RPA-3.0":
                        off ^= self.key
                        if new_style:
                            length ^= self.key
                    # 审核修复（中-13）：length < 前缀长时负数 read 语义是
                    # "读到 EOF"，会把封包尾部当文件内容整段读进内存
                    if length < len(prefix):
                        raise RpaError(f"封包条目长度异常：{name}")
                    norm.append((off, length, prefix))
                self._entries[str(name)] = norm
        except RpaError:
            raise
        except (TypeError, ValueError, IndexError) as e:
            raise RpaError(f"封包索引条目结构异常：{self.path}（{e}）")

    def names(self) -> List[str]:
        return sorted(self._entries.keys())

    def size(self, name: str) -> int:
        return sum(length for _, length, _ in self._entries[name])

    def read(self, name: str) -> bytes:
        """读取封包内一个文件的完整内容。"""
        if name not in self._entries:
            raise RpaError(f"封包内不存在文件：{name}")
        chunks = []
        for off, length, prefix in self._entries[name]:
            # 审核修复（中-13）：读取前再校验一次（双保险）
            if off < 0 or length < len(prefix):
                raise RpaError(f"封包条目数据异常：{name}")
            # 文件体中前 len(prefix) 字节是冗余副本，跳过
            self._f.seek(off + len(prefix))
            expected = length - len(prefix)
            body = self._f.read(expected)
            # 审核修复：短读校验——封包被截断时必须明确报错，
            # 不能静默返回残缺内容（旧行为会把截断数据当完整文件用）
            if len(body) != expected:
                raise RpaError(
                    f"封包数据被截断：{name} 期望长度 {length}，"
                    f"实际只读到 {len(prefix) + len(body)}")
            chunks.append(prefix + body)
        return b"".join(chunks)

    def extract(self, name: str, dest: str) -> None:
        out = Path(dest)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(self.read(name))

    def close(self) -> None:
        try:
            self._f.close()
        except Exception:
            pass

    def __enter__(self) -> "RpaArchive":
        return self

    def __exit__(self, *args) -> None:
        self.close()


class RpaWriter:
    """重建一个 RPA-3.0 封包，逐步骤对齐官方 archiver.rpy：
    开头写占位头部 -> 逐文件写入 -> 末尾写索引 -> 回头覆写真实头部。
    """

    def __init__(self, path: str, key: int | None = None, *, dedup: bool = True):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.key = key if key is not None else OFFICIAL_KEY
        self._dedup = dedup
        self._f = open(path, "wb")
        self._f.write(HEADER_PLACEHOLDER)
        self._entries: Dict[str, Entry] = {}
        self._blob_index: Dict[tuple[int, str], tuple[int, int]] = {}
        self.dedup_saved_bytes: int = 0

    def add(self, name: str, data: bytes) -> None:
        name = name.replace("\\", "/")
        size = len(data)
        if self._dedup and size > 0:
            digest = hashlib.sha256(data).hexdigest()
            hit = self._blob_index.get((size, digest))
            if hit is not None:
                off_hit, len_hit = hit
                self._entries[name] = [(off_hit ^ self.key, len_hit ^ self.key, b"")]
                self.dedup_saved_bytes += size
                return
        # 官方在每个文件前写一段填充，这里保持一致，提高互操作性
        self._f.write(b"Made with Ren'Py.")
        offset = self._f.tell()
        self._f.write(data)
        if self._dedup and size > 0:
            self._blob_index[(size, digest)] = (offset, size)
        # 官方现行格式：偏移、长度都异或，前缀为空
        self._entries[name] = [(offset ^ self.key, size ^ self.key, b"")]

    def add_file(self, name: str, src: str) -> None:
        """按文件内容写条目，索引长度以**实际写入字节数**为准。

        不能拿 stat().st_size 当写入长度：stat 与读循环之间存在时间窗，
        源文件在这期间被改写（同进程的另一个优化器、杀软隔离、外部工具
        也在处理 _rtools_work）就会对不上——索引记 100 而写了 200，
        read() 的短读校验会报"数据被截断"，更糟的是写多了会**污染紧随
        其后的条目**（offset 没错，于是静默读到别人的字节）。
        实测复现：文件从 100 增长到 200 后，条目只读回 100 字节。
        """
        name = name.replace("\\", "/")
        p = Path(src)
        size_hint = p.stat().st_size
        digest = None
        if self._dedup and size_hint > 0:
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    h.update(chunk)
            digest = h.hexdigest()
            hit = self._blob_index.get((size_hint, digest))
            if hit is not None:
                off_hit, len_hit = hit
                self._entries[name] = [(off_hit ^ self.key, len_hit ^ self.key, b"")]
                self.dedup_saved_bytes += size_hint
                return
        self._f.write(b"Made with Ren'Py.")
        offset = self._f.tell()
        written = 0
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                self._f.write(chunk)
                written += len(chunk)
        if written != size_hint:
            # 不失败：写进去的就是写进去的，以实际字节为准，但那说明
            # 源文件在读取期间变过，要留下痕迹（否则体积/去重统计会对不上）
            logger.warning("%s 在写入封包期间大小发生变化（stat %d -> 实写 %d），"
                           "索引按实际写入长度记录。", src, size_hint, written)
        # 去重索引只在"哈希与长度来自同一份内容"时才可登记：
        # 文件变过的话 digest 对应的已经不是这 written 个字节，登记就会把
        # 后续同内容文件错误地指向一段被改过的数据。
        if self._dedup and written > 0 and digest and written == size_hint:
            self._blob_index[(written, digest)] = (offset, written)
        self._entries[name] = [(offset ^ self.key, written ^ self.key, b"")]

    def close(self) -> None:
        index_off = self._f.tell()
        self._f.write(zlib.compress(pickle.dumps(self._entries, 2), 3))
        self._f.seek(0)
        self._f.write(b"RPA-3.0 %016x %08x\n" % (index_off, self.key))
        self._f.close()

    def abort(self) -> None:
        """异常终止：只关句柄不写索引（半成品由调用方清理）。

        审核修复：以前异常路径上句柄不关，Windows 上临时封包
        被占住，后续 unlink 连环爆。
        """
        try:
            self._f.close()
        except Exception:
            pass


def rebuild_archive(src_rpa: str, dest_rpa: str,
                    replacements: Dict[str, object]) -> Tuple[int, int]:
    """复制重建一个封包，返回 (替换数, 总文件数)。

    replacements 把 封包内路径 -> 替换来源，两种形式：
    - str：同名替换（本地文件路径，封包内名字不变）
    - (new_name, 本地文件路径)：改名替换——旧条目剔除，新名字
      入包（格式转换后"按原样包回 rpa"用；引用已同步改写，
      引擎按新名字从封包里加载）。重建时沿用源封包的密钥
      （兼容性最保守）。
    """
    replaced = 0
    total = 0
    arc = RpaArchive(src_rpa)
    writer = RpaWriter(dest_rpa, key=arc.key if arc.version == "RPA-3.0" else 0)
    try:
        try:
            for name in arc.names():
                total += 1
                if name in replacements:
                    val = replacements[name]
                    if isinstance(val, tuple):
                        new_name, local = val
                        writer.add_file(new_name, local)
                    else:
                        writer.add_file(name, val)
                    replaced += 1
                else:
                    writer.add(name, arc.read(name))
            writer.close()
        except Exception:
            writer.abort()
            raise
    finally:
        arc.close()
    return replaced, total
