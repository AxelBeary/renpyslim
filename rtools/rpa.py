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

import base64
import fnmatch
import hashlib
import io
import logging
import os
import pickle
import uuid
import zlib
from pathlib import Path
from typing import BinaryIO, Dict, List, Optional, Sequence, Tuple

from . import models, utils
from .pillow_guard import install_pillow_guard

logger = logging.getLogger(__name__)

PREFIX_LEN = 25
OFFICIAL_KEY = 0x42424242   # 官方固定密钥（减少版本间差异）
HEADER_PLACEHOLDER = b"RPA-3.0 XXXXXXXXXXXXXXXX XXXXXXXX\n"

Entry = List[Tuple[int, int, bytes]]   # [(offset, length, prefix), ...]


class RpaError(Exception):
    pass


def _safe_bytes(*args, **kwargs) -> bytes:
    """受限 bytes 构造：拒绝 bytes(int) 防止恶意 pickle 分配巨额零字节导致 OOM。"""
    if args and isinstance(args[0], int):
        raise RpaError("封包索引含不安全的 bytes(int) 分配")
    return bytes(*args, **kwargs)


class _SafeUnpickler(pickle.Unpickler):
    """受限反序列化：RPA 索引只应包含基础数据类型。

    Ren'Py 封包格式规定索引是 pickle，无法换成 JSON；
    这里白名单限制只允许基础类型，防止恶意封包借 pickle 执行代码。
    """

    # 注意：pickle 协议 2 用 __builtin__ 而非 builtins，两个都要放行
    _SAFE_GLOBALS = {
        (mod, name)
        for mod in ("builtins", "__builtin__")
        for name in ("dict", "list", "tuple", "str", "int", "bool", "float")
    }

    def find_class(self, module: str, name: str):
        if module in ("builtins", "__builtin__") and name == "bytes":
            return _safe_bytes
        if (module, name) in self._SAFE_GLOBALS:
            return super().find_class(module, name)
        # pickle 协议 2 用 _codecs.encode 构造 bytes，纯函数无副作用，放行
        if module == "_codecs" and name == "encode":
            import _codecs
            return _codecs.encode
        raise RpaError(f"封包索引含不安全类型：{module}.{name}")


def _loads_safe(raw: bytes):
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
        header = self._f.readline(256).strip().decode("ascii", "replace")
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
        _MAX_INDEX_BYTES = 64 * 1024 * 1024
        self._f.seek(offset)
        raw = self._f.read(_MAX_INDEX_BYTES + 1)
        if len(raw) > _MAX_INDEX_BYTES:
            raise RpaError(f"封包压缩索引体积超限（>64MB）：{self.path}")
        try:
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
                        if isinstance(prefix, (bytes, bytearray)):
                            prefix = bytes(prefix)
                        else:
                            raise RpaError(f"封包条目前缀类型异常：{name}")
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

    def iter_chunks(self, name: str, chunk_size: int = 1024 * 1024):
        """流式按块读取封包内单个文件（避免大视频/大资源整块读进内存）。"""
        if name not in self._entries:
            raise RpaError(f"封包内不存在文件：{name}")
        for off, length, prefix in self._entries[name]:
            if off < 0 or length < len(prefix):
                raise RpaError(f"封包条目数据异常：{name}")
            if prefix:
                yield prefix
            self._f.seek(off + len(prefix))
            remaining = length - len(prefix)
            read_so_far = 0
            while remaining > 0:
                chunk = self._f.read(min(chunk_size, remaining))
                if not chunk:
                    raise RpaError(
                        f"封包数据被截断：{name} 期望长度 {length}，"
                        f"实际只读到 {len(prefix) + read_so_far}")
                read_so_far += len(chunk)
                remaining -= len(chunk)
                yield chunk

    def read_prefix(self, name: str, max_bytes: int) -> bytes:
        """只读封包内文件的前 max_bytes 字节（用于图片头嗅探与文本截断预览）。"""
        if name not in self._entries:
            raise RpaError(f"封包内不存在文件：{name}")
        if max_bytes <= 0:
            return b""
        out: list[bytes] = []
        need = max_bytes
        for off, length, prefix in self._entries[name]:
            if off < 0 or length < len(prefix):
                raise RpaError(f"封包条目数据异常：{name}")
            if prefix:
                take = prefix[:need]
                out.append(take)
                need -= len(take)
                if need <= 0:
                    break
            body_len = length - len(prefix)
            to_read = min(body_len, need)
            if to_read > 0:
                self._f.seek(off + len(prefix))
                body = self._f.read(to_read)
                if len(body) != to_read:
                    raise RpaError(
                        f"封包数据被截断：{name} 期望读取 {to_read}，"
                        f"实际只读到 {len(body)}")
                out.append(body)
                need -= len(body)
                if need <= 0:
                    break
        return b"".join(out)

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
        with open(out, "wb") as dst_f:
            for chunk in self.iter_chunks(name):
                dst_f.write(chunk)

    def _first_offset(self, name: str) -> int:
        segs = self._entries.get(name)
        return segs[0][0] if segs else 0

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
        self._seen_sizes: set[int] = set()
        self.dedup_saved_bytes: int = 0

    def add(self, name: str, data: bytes) -> None:
        name = name.replace("\\", "/")
        size = len(data)
        digest = None
        if self._dedup and size > 0:
            digest = hashlib.sha256(data).hexdigest()
            if size in self._seen_sizes:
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
        if self._dedup and size > 0 and digest is not None:
            self._blob_index[(size, digest)] = (offset, size)
            self._seen_sizes.add(size)
        # 官方现行格式：偏移、长度都异或，前缀为空
        self._entries[name] = [(offset ^ self.key, size ^ self.key, b"")]

    def add_stream(self, name: str, chunks_factory, size_hint: Optional[int] = None) -> None:
        """流式写入条目（单趟边读边算 SHA-256，仅当存在同体积候选时才先哈希判重）。"""
        name = name.replace("\\", "/")
        if self._dedup and size_hint and size_hint > 0 and size_hint in self._seen_sizes:
            h = hashlib.sha256()
            hashed_len = 0
            for chunk in chunks_factory():
                h.update(chunk)
                hashed_len += len(chunk)
            digest = h.hexdigest()
            hit = self._blob_index.get((hashed_len, digest))
            if hit is not None:
                off_hit, len_hit = hit
                self._entries[name] = [(off_hit ^ self.key, len_hit ^ self.key, b"")]
                self.dedup_saved_bytes += hashed_len
                return
            self._f.write(b"Made with Ren'Py.")
            offset = self._f.tell()
            written = 0
            for chunk in chunks_factory():
                self._f.write(chunk)
                written += len(chunk)
            if written > 0 and written == hashed_len:
                self._blob_index[(written, digest)] = (offset, written)
                self._seen_sizes.add(written)
            self._entries[name] = [(offset ^ self.key, written ^ self.key, b"")]
            return

        # 体积唯一（或关闭去重）：单趟流式读盘同时写封包并计算哈希，省一半 I/O
        self._f.write(b"Made with Ren'Py.")
        offset = self._f.tell()
        h = hashlib.sha256() if self._dedup else None
        written = 0
        for chunk in chunks_factory():
            self._f.write(chunk)
            if h is not None:
                h.update(chunk)
            written += len(chunk)
        if h is not None and written > 0:
            self._blob_index[(written, h.hexdigest())] = (offset, written)
            self._seen_sizes.add(written)
        self._entries[name] = [(offset ^ self.key, written ^ self.key, b"")]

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
        # 仅当目标封包里已存在同体积内容块时，才先哈希判重；
        # 绝大多数体积唯一的文件直接单趟边写边算 SHA-256，减少 50% 磁盘读取。
        if self._dedup and size_hint > 0 and size_hint in self._seen_sizes:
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
                logger.warning("%s 在写入封包期间大小发生变化（stat %d -> 实写 %d），"
                               "索引按实际写入长度记录。", src, size_hint, written)
            if written > 0 and written == size_hint:
                self._blob_index[(written, digest)] = (offset, written)
                self._seen_sizes.add(written)
            self._entries[name] = [(offset ^ self.key, written ^ self.key, b"")]
            return

        self._f.write(b"Made with Ren'Py.")
        offset = self._f.tell()
        h = hashlib.sha256() if (self._dedup and size_hint > 0) else None
        written = 0
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                self._f.write(chunk)
                if h is not None:
                    h.update(chunk)
                written += len(chunk)
        if written != size_hint:
            logger.warning("%s 在写入封包期间大小发生变化（stat %d -> 实写 %d），"
                           "索引按实际写入长度记录。", src, size_hint, written)
        if h is not None and written > 0:
            self._blob_index[(written, h.hexdigest())] = (offset, written)
            self._seen_sizes.add(written)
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
            # 按源封包物理偏移顺序流式读取，避免大包随机 seek 与整块占内存
            ordered = sorted(arc._entries.keys(), key=arc._first_offset)
            for name in ordered:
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
                    writer.add_stream(
                        name, lambda n=name: arc.iter_chunks(n),
                        size_hint=arc.size(name),
                    )
            writer.close()
        except Exception:
            writer.abort()
            raise
    finally:
        arc.close()
    return replaced, total


def _rpa_entry_kind(name: str) -> str:
    """将封包内条目路径归类为 image / audio / video / font / script / other。"""
    ext = Path(name).suffix.lower()
    if ext in models.SCRIPT_EXTS or ext in (".rpyc", ".rpymc"):
        return "script"
    return models.kind_of(ext).value


def inspect_archive(path: str) -> dict:
    """只读深度检查 RPA 封包：版本、密钥、体积、分类分布与 SHA-256 重复块估算。"""
    p = Path(path)
    if not p.is_file():
        raise RpaError(f"封包文件不存在：{path}")
    arc_size = p.stat().st_size
    by_kind: dict[str, dict[str, int]] = {
        k: {"count": 0, "bytes": 0}
        for k in ("image", "audio", "video", "font", "script", "other")
    }
    total_bytes = 0
    already_deduped_bytes = 0
    dedup_potential_bytes = 0
    entries: list[dict] = []

    with RpaArchive(str(p)) as arc:
        names = arc.names()
        seen_spans: dict[tuple[tuple[int, int, bytes], ...], str] = {}
        shared_names: set[str] = set()
        size_groups: dict[int, list[str]] = {}
        entry_sizes: dict[str, int] = {}

        for name in names:
            sz = arc.size(name)
            entry_sizes[name] = sz
            total_bytes += sz
            kind = _rpa_entry_kind(name)
            by_kind[kind]["count"] += 1
            by_kind[kind]["bytes"] += sz

            span_key = tuple(arc._entries[name])
            if sz > 0 and span_key in seen_spans:
                shared_names.add(name)
                already_deduped_bytes += sz
            else:
                seen_spans[span_key] = name
                if sz > 0:
                    size_groups.setdefault(sz, []).append(name)

        dup_names: set[str] = set()
        # 只对同大小且跨不同偏移块的条目做流式 SHA-256，大文件设上限 64MB
        for sz, group in size_groups.items():
            if len(group) < 2 or sz > 64 * 1024 * 1024:
                continue
            seen_hashes: dict[str, str] = {}
            for name in group:
                try:
                    h = hashlib.sha256()
                    for chunk in arc.iter_chunks(name):
                        h.update(chunk)
                except RpaError:
                    continue
                digest = h.hexdigest()
                if digest in seen_hashes:
                    dup_names.add(name)
                    dedup_potential_bytes += sz
                else:
                    seen_hashes[digest] = name

        for name in names:
            entries.append({
                "name": name,
                "size": entry_sizes[name],
                "kind": _rpa_entry_kind(name),
                "shared": name in shared_names,
                "duplicate": name in dup_names,
            })

    return {
        "path": str(p),
        "name": p.name,
        "version": arc.version,
        "key": f"0x{arc.key:08x}",
        "archive_size": arc_size,
        "total_files": len(entries),
        "total_bytes": total_bytes,
        "already_deduped_bytes": already_deduped_bytes,
        "dedup_potential_bytes": dedup_potential_bytes,
        "by_kind": by_kind,
        "entries": entries,
    }


_PREVIEW_IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}
_PREVIEW_TEXT_EXTS = {
    ".rpy", ".rpym", ".py", ".txt", ".json", ".csv",
    ".toml", ".md", ".xml", ".ini", ".cfg", ".yml", ".yaml",
}


def preview_archive_entry(
    rpa_path: str,
    entry_name: str,
    *,
    max_image_bytes: int = 8 * 1024 * 1024,
    max_text_bytes: int = 64 * 1024,
) -> dict:
    """从 RPA 封包纯内存预览单个条目（图片 Data URI 或文本片段，不落盘）。"""
    ext = Path(entry_name).suffix.lower()
    with RpaArchive(rpa_path) as arc:
        if entry_name not in arc._entries:
            raise RpaError(f"封包内不存在文件：{entry_name}")
        sz = arc.size(entry_name)
        if ext in _PREVIEW_IMAGE_MIMES:
            if sz > max_image_bytes:
                return {
                    "kind": "too_large",
                    "name": entry_name,
                    "size": sz,
                    "limit": max_image_bytes,
                }
            data = arc.read(entry_name)
        elif ext in _PREVIEW_TEXT_EXTS:
            # 文本预览只读前 max_text_bytes + 1 字节，不把几十 MB 文本整块读入内存
            data = arc.read_prefix(entry_name, max_text_bytes + 1)
            return {
                "kind": "text",
                "name": entry_name,
                "size": sz,
                "text": data[:max_text_bytes].decode("utf-8", "replace"),
                "truncated": sz > max_text_bytes or len(data) > max_text_bytes,
            }
        else:
            # 二进制条目直接从索引返回体积，零字节读取（防预览大视频触发 OOM）
            return {
                "kind": "binary",
                "name": entry_name,
                "size": sz,
                "ext": ext,
            }

    w = h = None
    try:
        from PIL import Image
        install_pillow_guard()
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except Exception:
        pass
    mime = _PREVIEW_IMAGE_MIMES[ext]
    b64 = base64.b64encode(data).decode("ascii")
    return {
        "kind": "image",
        "name": entry_name,
        "size": len(data),
        "width": w,
        "height": h,
        "mime": mime,
        "data_uri": f"data:{mime};base64,{b64}",
    }


def extract_archive_entries(
    rpa_path: str,
    dest_dir: str,
    names: Optional[List[str]] = None,
    filter_glob: Optional[str] = None,
) -> dict:
    """安全解压 RPA 封包里的全部或指定条目（safe_join 严格拦截 zip-slip）。"""
    dest_p = Path(dest_dir)
    dest_p.mkdir(parents=True, exist_ok=True)
    extracted = 0
    total_bytes = 0
    skipped_unsafe: list[str] = []

    with RpaArchive(rpa_path) as arc:
        all_names = arc.names()
        if names is not None:
            wanted = set(names)
            targets = [n for n in all_names if n in wanted]
        else:
            targets = all_names
        if filter_glob:
            targets = [n for n in targets if fnmatch.fnmatch(n, filter_glob)]

        # 按物理偏移顺序流式写出，减少随机 seek 与峰值内存
        targets.sort(key=arc._first_offset)
        for name in targets:
            out_path = utils.safe_join(dest_p, name)
            if out_path is None:
                skipped_unsafe.append(name)
                continue
            arc.extract(name, str(out_path))
            extracted += 1
            total_bytes += arc.size(name)

    return {
        "output_dir": str(dest_p),
        "extracted": extracted,
        "total_bytes": total_bytes,
        "skipped_unsafe": skipped_unsafe,
    }


def pack_directory(
    src_dir: str,
    dest_rpa: str,
    *,
    dedup: bool = True,
    key: Optional[int] = None,
    exclude_globs: Sequence[str] = (),
) -> dict:
    """把文件夹打包为官方兼容 RPA-3.0 封包（支持 SHA-256 内容去重与原子写入）。"""
    src_p = Path(src_dir)
    if not src_p.is_dir():
        raise RpaError(f"源目录不存在：{src_dir}")
    dest_p = Path(dest_rpa)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    dest_res = dest_p.resolve()
    tmp_p = dest_p.with_name(f"{dest_p.name}.rtools.{uuid.uuid4().hex[:8]}.tmp")

    total_files = 0
    total_bytes = 0
    writer = RpaWriter(str(tmp_p), key=key, dedup=dedup)
    try:
        for root, dirs, files in os.walk(src_p, followlinks=False):
            root_p = Path(root)
            dirs[:] = sorted(
                d for d in dirs
                if d not in models.SKIP_DIRS and not (root_p / d).is_symlink()
            )
            for fname in sorted(files):
                fp = root_p / fname
                if fp.is_symlink():
                    continue
                try:
                    if fp.resolve() == dest_res or fp.resolve() == tmp_p.resolve():
                        continue
                except OSError:
                    continue
                rel = fp.relative_to(src_p).as_posix()
                if exclude_globs and any(fnmatch.fnmatch(rel, pat) for pat in exclude_globs):
                    continue
                sz = fp.stat().st_size
                writer.add_file(rel, str(fp))
                total_files += 1
                total_bytes += sz
        writer.close()
        os.replace(tmp_p, dest_p)
    except BaseException:
        writer.abort()
        tmp_p.unlink(missing_ok=True)
        raise

    return {
        "output": str(dest_p),
        "total_files": total_files,
        "total_bytes": total_bytes,
        "archive_bytes": dest_p.stat().st_size,
        "dedup_saved_bytes": writer.dedup_saved_bytes,
        "dedup": dedup,
    }


def dedup_repack(src_rpa: str, dest_rpa: Optional[str] = None) -> dict:
    """将已有 RPA 封包按 SHA-256 内容去重并重建为新封包（默认不覆盖原包）。"""
    src_p = Path(src_rpa)
    if not src_p.is_file():
        raise RpaError(f"封包文件不存在：{src_rpa}")
    dest_p = Path(dest_rpa) if dest_rpa else src_p.with_name(f"{src_p.stem}-去重.rpa")
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = dest_p.with_name(f"{dest_p.name}.rtools.{uuid.uuid4().hex[:8]}.tmp")

    old_size = src_p.stat().st_size
    arc = RpaArchive(str(src_p))
    writer: Optional[RpaWriter] = None
    try:
        key = arc.key if (arc.version == "RPA-3.0" and arc.key) else OFFICIAL_KEY
        ordered = sorted(arc._entries.keys(), key=arc._first_offset)
        writer = RpaWriter(str(tmp_p), key=key, dedup=True)
        for name in ordered:
            writer.add_stream(
                name, lambda n=name: arc.iter_chunks(n),
                size_hint=arc.size(name),
            )
        writer.close()
        dedup_saved = writer.dedup_saved_bytes
    except BaseException:
        if writer is not None:
            writer.abort()
        tmp_p.unlink(missing_ok=True)
        raise
    finally:
        arc.close()

    os.replace(tmp_p, dest_p)
    new_size = dest_p.stat().st_size
    return {
        "src": str(src_p),
        "output": str(dest_p),
        "old_size": old_size,
        "new_size": new_size,
        "saved_bytes": max(0, old_size - new_size),
        "dedup_saved_bytes": dedup_saved,
        "total_files": len(ordered),
    }
