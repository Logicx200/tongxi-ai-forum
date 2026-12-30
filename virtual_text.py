"""虚拟工程的路径、纯文本、差异及手动导出。所有操作仅在内存中进行。"""

from collections.abc import Iterable, Iterator
from difflib import SequenceMatcher
from io import BytesIO
import re
import stat
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

__all__ = ["TextError", "path_name", "file_text", "ensure_free", "diff_text", "zip_text"]


class TextError(ValueError):
    """可直接显示的校验错误，不含用户提供的路径或正文。"""


_TEXT_EXTS = frozenset("""
    txt md markdown rst log csv tsv json jsonc jsonl xml yaml yml toml ini
    html htm css scss less js jsx mjs cjs ts tsx vue svelte
    py pyi java c cc cpp cxx h hpp hxx cs go rs rb php kt swift lua sql dart
""".split())
_DEVICES = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{n}" for prefix in ("com", "lpt") for n in range(10)
}
# 即使末尾还有文本扩展名，也不接受伪装的可执行文件或快捷方式。
_RISKY_EXTS = frozenset("""
    exe com dll scr msi pif cmd bat ps1 psm1 vbs vbe wsf wsh hta reg sh lnk url scf
""".split())
# 拒绝常见的系统特殊文件、自动加载入口、构建清单及工具配置。
_AUTO_FILES = frozenset("""
    desktop.ini autorun.inf cmakelists.txt cmakepresets.json cmakeuserpresets.json
    build.xml pom.xml cargo.toml build.rs package.json pnpm-workspace.yaml
    tsconfig.json jsconfig.json deno.json deno.jsonc devcontainer.json babel.config.json
    pyproject.toml requirements.txt setup.py conftest.py sitecustomize.py
    usercustomize.py __main__.py noxfile.py tox.ini pytest.ini
    compose.yaml compose.yml docker-compose.yaml docker-compose.yml
""".split())
_BAD_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


def path_name(value: object) -> str:
    """返回 NFKC 相对路径；长度含分隔符，层数含文件名。"""
    if not isinstance(value, str) or not value:
        raise TextError("请提供非空的文件路径。")
    # 先限制规范化工作量，并为分解形式的字母留出空间。
    if len(value) > 4 * 150:
        raise TextError("文件路径不能超过 150 个字符。")
    if any(c.isspace() and c not in " \u3000" for c in value):
        raise TextError("文件路径含有不允许的空白字符。")
    name = unicodedata.normalize("NFKC", value)
    if len(name) > 150:
        raise TextError("文件路径不能超过 150 个字符。")
    parts = name.split("/")
    if len(parts) > 8:
        raise TextError("文件路径最多 8 层（含文件名）。")
    for part in parts:
        if (not part or part[0] in ". " or part[-1] in ". "
                or any(pair in part for pair in ("..", "  ", " .", ". "))):
            raise TextError("请使用相对路径，避免空目录名、隐藏项或不规范的点和空格。")
        # 韩文填充符属于字母，但会显示为空白。其兼容形式已由 NFKC 折叠。
        if any(c in "\u115f\u1160" or not (c.isalnum() or c in " ._-()[]+") for c in part):
            raise TextError("文件路径含有不允许的字符。")
        if part.partition(".")[0].casefold() in _DEVICES:
            raise TextError("文件路径不能使用保留设备名。")

    filename = parts[-1].casefold()
    stem, _, ext = filename.rpartition(".")
    if not stem or not parts[-1].rpartition(".")[2].isascii() or ext not in _TEXT_EXTS:
        raise TextError("仅支持常用的纯文本文件扩展名。")
    if _RISKY_EXTS.intersection(stem.split(".")[1:]):
        raise TextError("文件名含有不允许的扩展名。")
    if filename in _AUTO_FILES or (
        ext in {"js", "jsx", "mjs", "cjs", "ts", "tsx"}
        and (stem.endswith(".config") or stem in {"gulpfile", "gruntfile"})
    ):
        raise TextError("不支持系统特殊文件或自动加载的构建文件。")
    return name


def _checked_text(value: object) -> str:
    if not isinstance(value, str):
        raise TextError("文件内容必须是纯文本。")
    if len(value) > 40_000:
        raise TextError("每个文件最多 40000 个字符。")
    if _BAD_TEXT.search(value):
        raise TextError("文件内容含有无效控制字符或代理码。")
    return value


def file_text(value: object) -> str:
    """按输入 Unicode 码点计长，只统一 CRLF 和 CR，不改变缩进或字形。"""
    return _checked_text(value).replace("\r\n", "\n").replace("\r", "\n")


def _check_conflict(key: str, others: Iterable[str]) -> None:
    for other in others:
        if key == other or key.startswith(other + "/") or other.startswith(key + "/"):
            raise TextError("文件已存在，或文件路径与目录冲突。")


def ensure_free(path: str, existing: Iterable[str]) -> None:
    """按规范化、不区分大小写的路径检查重名及双向父子冲突。"""
    if isinstance(existing, (str, bytes, bytearray)) or not isinstance(existing, Iterable):
        raise TextError("请提供有效的已有文件路径集合。")
    _check_conflict(path_name(path).casefold(), (path_name(p).casefold() for p in existing))


_CONTEXT = 3
_MAX_ROWS = 240
_MAX_DISPLAY = 12_000
_MAX_ROW = 1_000
_Op = tuple[str, int, int, int, int]


def _groups(a: list[str], b: list[str]) -> tuple[list[list[_Op]], bool]:
    # 线性跳过相同首尾，保留上下文。大文件中的局部修改也能精确比较。
    left, i, j = 0, len(a), len(b)
    while left < min(i, j) and a[left] == b[left]:
        left += 1
    while i > left and j > left and a[i - 1] == b[j - 1]:
        i -= 1
        j -= 1
    start = max(0, left - _CONTEXT)
    tail = min(_CONTEXT, len(a) - i)
    n, m = i + tail - start, j + tail - start
    if n * m > 250_000 or max(n, m) > 2_000:
        # 重复行的逐行匹配可能是平方级。降级时将中段整体计为替换。
        return [[("equal", start, left, start, left),
                 ("replace", left, i, left, j),
                 ("equal", i, i + tail, j, j + tail)]], True
    matcher = SequenceMatcher(None, a[start:i + tail], b[start:j + tail], autojunk=False)
    groups = [[(tag, x + start, y + start, u + start, v + start)
               for tag, x, y, u, v in group]
              for group in matcher.get_grouped_opcodes(_CONTEXT)]
    return groups, False


def _span(start: int, end: int) -> str:
    count = end - start
    if not count:
        return f"{start},0"
    return str(start + 1) if count == 1 else f"{start + 1},{count}"


def _line(kind: str, line: str) -> Iterator[tuple[str, str]]:
    # 文本本身不加 +/- 前缀。非 LF 行尾和缺少终止换行都需在界面上可见。
    if line.endswith("\r\n"):
        yield kind, line[:-2] + " 〔CRLF〕"
    elif line.endswith("\n"):
        yield kind, line[:-1]
    elif line.endswith(("\r", "\u2028", "\u2029")):
        yield kind, line[:-1] + f" 〔U+{ord(line[-1]):04X}〕"
    else:
        yield kind, line
        yield "hunk", "\\ 文件末尾无换行符"


def _rows(a: list[str], b: list[str], groups: list[list[_Op]]) -> Iterator[tuple[str, str]]:
    for group in groups:
        old = _span(group[0][1], group[-1][2])
        new = _span(group[0][3], group[-1][4])
        yield "hunk", f"@@ -{old} +{new} @@"
        for tag, x, y, u, v in group:
            for i in range(x, y):
                yield from _line("same" if tag == "equal" else "del", a[i])
            if tag != "equal":
                for j in range(u, v):
                    yield from _line("add", b[j])


def diff_text(before: str, after: str) -> dict:
    """生成纯文本统一差异；统计不受显示截断影响，降级或截断时 limited 为真。"""
    a = _checked_text(before).splitlines(keepends=True)
    b = _checked_text(after).splitlines(keepends=True)
    groups, limited = _groups(a, b)
    added = removed = 0
    for group in groups:
        for tag, x, y, u, v in group:
            if tag != "equal":
                added += v - u
                removed += y - x

    lines = []
    remaining = _MAX_DISPLAY
    for kind, text in _rows(a, b, groups):
        if len(lines) >= _MAX_ROWS or not remaining:
            limited = True
            break
        width = min(remaining, _MAX_ROW)
        if len(text) > width:
            head = width // 2
            text = text[:head] + "…" + text[len(text) - (width - head - 1):]
            limited = True
        lines.append({"kind": kind, "text": text})
        remaining -= len(text)
    return {"lines": lines, "added": added, "removed": removed, "limited": limited}


def zip_text(files: list[tuple[str, str]]) -> bytes:
    """重验整个工程，以普通非可执行文件导出。总量按未压缩的 UTF-8 字节计。"""
    if not isinstance(files, list) or not files:
        raise TextError("请提供非空的工程文件列表。")
    if len(files) > 80:
        raise TextError("每次最多导出 80 个文件。")
    entries: list[tuple[str, bytes]] = []
    keys: list[str] = []
    total = 0
    for item in files:
        if not isinstance(item, tuple) or len(item) != 2:
            raise TextError("工程文件条目格式无效。")
        name = path_name(item[0])
        key = name.casefold()
        _check_conflict(key, keys)
        keys.append(key)
        data = file_text(item[1]).encode("utf-8")
        total += len(data)
        if total > 4 * 1024 * 1024:
            raise TextError("导出文件的 UTF-8 总大小不能超过 4 MiB。")
        entries.append((name, data))

    out = BytesIO()
    with ZipFile(out, "w", allowZip64=False) as archive:
        for name, data in entries:
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)
    return out.getvalue()
