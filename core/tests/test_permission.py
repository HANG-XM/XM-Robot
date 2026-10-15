"""权限模型测试：未知角色名必须 fail-closed（不允许静默放宽为 user 级）。"""

from dataclasses import dataclass, field

import pytest

from qqbot.plugin import permission


@dataclass
class FakeConfig:
    superusers: list[str] = field(default_factory=list)


@pytest.fixture
def cfg():
    return FakeConfig(superusers=["1000"])


UNKNOWN_VALUES = ["superuesr", "reply", "", "root", "SUPER_USER", "管理员", None]


@pytest.mark.parametrize("required", UNKNOWN_VALUES)
def test_unknown_required_is_denied(cfg, required):
    """未知/拼错/空/None 的权限声明一律拒绝，不得回落到 user 级。"""
    assert permission.check("999", required, cfg) is False


@pytest.mark.parametrize(
    "uid, required, expected",
    [
        ("999", "user", True),
        ("999", "USER", True),
        ("999", "guest", True),
        ("1000", "user", True),
        ("1000", "admin", True),
        ("1000", "superuser", True),
        ("999", "admin", False),
        ("999", "superuser", False),
    ],
)
def test_known_required_unchanged(cfg, uid, required, expected):
    """已知角色名的判定结果不得被本次修复改变。"""
    assert permission.check(uid, required, cfg) is expected
