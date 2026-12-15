"""0.3.32 框架清理的防回归：合并后的单一来源不能被再次复制。

- `_parse_timestamp` 曾在 events.py 与 normalizer.py 各写一份逐字相同的实现；
- `_NO_PREFIX_DEFAULTS` 曾是手写的 `Settings.no_prefix` 镜像，靠注释维持同步。

负向断言（"死代码不存在了"）价值低，这里钉的是**正向契约**：共用同一函数对象、
解析行为不变、默认值从配置模型派生。
"""

from qqbot.framework import events, normalizer
from qqbot.framework._time import parse_timestamp


def test_timestamp_parser_has_single_source():
    assert events.parse_timestamp is parse_timestamp
    assert normalizer.parse_timestamp is parse_timestamp


def test_timestamp_parser_behavior_unchanged():
    assert parse_timestamp(1700000000) == 1700000000
    assert parse_timestamp(1700000000.9) == 1700000000
    assert parse_timestamp("2023-11-14T22:13:20Z") == 1700000000
    assert parse_timestamp("not-a-time") > 0  # 失败回退当前时间


def test_no_prefix_defaults_derived_from_config():
    from qqbot.api.routes_config import _NO_PREFIX_DEFAULTS
    from qqbot.config import NoPrefixConfig

    assert _NO_PREFIX_DEFAULTS == NoPrefixConfig().model_dump()
