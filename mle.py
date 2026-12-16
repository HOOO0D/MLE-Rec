"""Checkout entry point. No package installation required."""
import sys
from pathlib import Path

# 将当前脚本所在目录下的 src 文件夹添加到 Python 模块搜索路径的最前面。
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from mle_rec.cli import entry

if __name__ == "__main__":
    raise SystemExit(entry())
