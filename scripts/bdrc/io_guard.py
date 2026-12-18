"""Filesystem output guards shared by CLI, template generator and tools.

The project is read-only: every module that writes files must call
``ensure_output_safe`` before creating or overwriting anything. It rejects
output paths inside the project root, the project root itself, symlinked
output files and pre-existing files whose resolved target points back into
the project.
"""
from __future__ import annotations

from pathlib import Path


def project_root(project_path) -> Path:
    path = Path(project_path)
    if path.suffix == ".eprj3" or path.is_file():
        return path.resolve().parent
    return path.resolve()


def ensure_output_safe(project_path, out_path, filenames=()) -> Path:
    """Validate an output directory/file list before writing.

    Returns the resolved output path. Raises ValueError with a precise reason
    when the output could modify the project directory (including through
    symlinks). ``filenames`` are optional file names directly under out_path
    whose pre-existing symlink/resolved targets are also checked.
    """
    root = project_root(project_path)
    raw_out = Path(out_path)
    try:
        target = raw_out.resolve(strict=False)
    except OSError as exc:
        raise ValueError(f"无法解析输出路径 {raw_out}: {exc}") from exc
    if target == root or root in target.parents:
        raise ValueError(f"输出路径 ({raw_out}) 不能位于工程目录内，保持只读约定")
    if raw_out.exists() and raw_out.is_symlink():
        raise ValueError(f"输出路径 ({raw_out}) 不能是指向工程/其他位置的符号链接")
    for name in filenames or ():
        candidate = target / str(name)
        if candidate.is_symlink():
            raise ValueError(f"输出文件 {candidate} 已存在且为符号链接，拒绝覆盖")
        try:
            resolved = candidate.resolve(strict=False)
        except OSError as exc:
            raise ValueError(f"无法解析输出文件 {candidate}: {exc}") from exc
        if resolved == root or root in resolved.parents:
            raise ValueError(f"输出文件 {candidate} 指向工程目录内，保持只读约定")
    return target
