"""视频线程数的分档逻辑（2026-12-11 修 CI 红时补上）。

背景：原先视频线程数按 `cpu//6` 取值、最小 1 线程。本机 28 核算出 4，
本地全绿；CI 的 2 核 runner 算出 1，把钉住下限的老测试
（`test_audit_20260817.py::test_video_threads_scale_with_cores`）踩红了。
教训：**本地绿 ≠ 流水线绿**，并行度这类按机器算的量必须按核心数分档，
并且每档都要有测试钉住。

现在按核心数分档：≤4 核给 2 路、≤8 核给 3 路、更多给 4 路。
下限 2 是硬约束——单线程 VP9 编码慢到不划算（几百 MB 的视频会超时）。
"""
from __future__ import annotations

import pytest

from rtools import video_optimizer


@pytest.mark.parametrize("cores,expected", [
    (1, 2), (2, 2), (4, 2),
    (5, 3), (8, 3),
    (12, 4), (28, 4),
])
def test_video_threads_scale_by_core_count(monkeypatch, cores, expected):
    monkeypatch.setattr(video_optimizer.os, "cpu_count", lambda: cores)
    assert video_optimizer._video_threads() == expected


def test_video_threads_never_drops_below_two(monkeypatch):
    """下限是硬约束：任何核心数下都不得低于 2 路。"""
    for cores in (1, 2, 3, 4, 8, 16, 64, None):
        monkeypatch.setattr(video_optimizer.os, "cpu_count",
                            (lambda: cores) if cores is not None
                            else (lambda: None))
        assert video_optimizer._video_threads() >= 2


def test_video_threads_never_exceeds_four(monkeypatch):
    """上限 4：单个 ffmpeg 不许抢走整条流水线的资源。"""
    for cores in (1, 2, 4, 8, 16, 32, 128):
        monkeypatch.setattr(video_optimizer.os, "cpu_count", lambda: cores)
        assert video_optimizer._video_threads() <= 4
