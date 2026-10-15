"""测试公共配置：把 core/src 加入 sys.path，使 src-layout 下的 qqbot 可被导入。

不依赖 pytest 的 pythonpath ini 选项（需 pytest>=7），用最显式的方式保证可移植。
"""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
