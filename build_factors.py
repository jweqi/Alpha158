"""从 qlib 官方源码中抽取 Alpha158 / Alpha360 因子定义。

来源: vendor/qlib_src/qlib/contrib/data/loader.py (pyqlib 0.9.7 wheel 解包)
不依赖 qlib 运行时, 只取出 get_feature_config() 的返回值, 保证因子表达式与上游逐字一致。
"""
from __future__ import annotations

import ast
import json
import tempfile
import textwrap
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "screener/alpha_factors.json"
REL = "qlib/contrib/data/loader.py"


def source_path() -> Path:
    """优先用已解包的源码，否则直接从 vendor 里的 wheel 读。"""
    unpacked = ROOT / "vendor/qlib_src" / REL
    if unpacked.exists():
        return unpacked
    whl = next((ROOT / "vendor").glob("pyqlib-*.whl"), None)
    if whl is None:
        raise SystemExit("缺少 vendor/pyqlib-*.whl，请先 pip download pyqlib --no-deps -d vendor/")
    tmp = Path(tempfile.mkdtemp())
    with zipfile.ZipFile(whl) as z:
        z.extract(REL, tmp)
    return tmp / REL


SRC = source_path()


def extract(cls_name: str) -> tuple[list[str], list[str]]:
    tree = ast.parse(SRC.read_text())
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == "get_feature_config":
                    code = textwrap.dedent(ast.get_source_segment(SRC.read_text(), fn))
                    ns: dict = {}
                    exec(code, ns)  # 函数体只用到 Python 内置, 无 qlib 依赖
                    return ns["get_feature_config"]()
    raise RuntimeError(f"{cls_name} not found")


def main() -> None:
    fields, names = extract("Alpha158DL")
    assert len(fields) == len(names) == 158, (len(fields), len(names))
    payload = {
        "source": "microsoft/qlib pyqlib-0.9.7 qlib/contrib/data/loader.py::Alpha158DL",
        "count": len(names),
        "factors": [{"name": n, "expr": f} for n, f in zip(names, fields)],
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False))

    f360, n360 = extract("Alpha360DL")
    print(f"Alpha158: {len(names)} 个因子 -> {OUT}")
    print(f"Alpha360: {len(n360)} 个因子 (参考, 65*6 形态)")
    print("前 12 个:", ", ".join(names[:12]))
    print("后 6 个 :", ", ".join(names[-6:]))


if __name__ == "__main__":
    main()
