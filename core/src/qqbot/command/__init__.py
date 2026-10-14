"""命令体系：解析与注册。"""

from qqbot.command.parser import parse
from qqbot.command.registry import Command, CommandRegistry

__all__ = ["Command", "CommandRegistry", "parse"]
