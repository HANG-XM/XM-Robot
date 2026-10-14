"""框架层：QQ 客户端、事件标准化、消息分发、被动回复管理与发送器。

模块：
- client.py        QQ 客户端（botpy.Client 子类）
- normalizer.py    平台事件 -> MessageEvent 标准化
- dispatcher.py    消息分发（总线发布 + 命令匹配，阶段三接入插件）
- reply_manager.py 被动回复上下文（msg_seq / 超限 / 过期）
- sender.py        被动回复发送器（自动携带 msg_id + msg_seq）
- bus.py           异步事件总线
- errors.py        框架异常
"""
