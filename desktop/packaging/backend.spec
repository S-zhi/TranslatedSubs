"""arm64 onedir backend, including local conversion and dynamically loaded plugins."""
from pathlib import Path
from PyInstaller.utils.hooks import (
    collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata,
)

root = Path(SPECPATH).resolve().parents[1]
datas = []
binaries = []
hiddenimports = collect_submodules("src") + collect_submodules("fontTools.ttLib.tables")
# PyInstaller's torch hook handles native assets. Explicit collection also keeps
# converter assets and Transformers' lazy imports available without a host install.
for package in ("torch", "transformers", "ctranslate2", "sentencepiece",
                "sacremoses", "faster_whisper", "tokenizers", "safetensors"):
    datas += collect_data_files(package, include_py_files=True)
    binaries += collect_dynamic_libs(package)
for package in ("ctranslate2.converters", "transformers.models.marian",
                "uvicorn", "yt_dlp"):
    hiddenimports += collect_submodules(package)
for distribution in ("torch", "transformers", "ctranslate2", "sentencepiece",
                     "sacremoses", "faster-whisper", "tokenizers", "safetensors",
                     "huggingface-hub", "yt-dlp"):
    datas += copy_metadata(distribution, recursive=True)
analysis = Analysis(
    [str(root / "desktop/packaging/backend_entry.py")], pathex=[str(root)],
    binaries=binaries, datas=datas, hiddenimports=hiddenimports,
    runtime_hooks=[str(root / "desktop/packaging/runtime_hook.py")],
    excludes=["tkinter", "matplotlib", "IPython", "pytest"],
)


def keep_torch_runtime(entry):
    destination = Path(entry[0])
    parts = destination.parts
    if parts[:2] != ("torch", "include") and parts[:3] != ("torch", "share", "cmake"):
        return not (parts[:2] == ("torch", "bin")
                    and (destination.name in {"protoc", "protoc.exe"}
                         or (destination.name.startswith("protoc-")
                             and all(c in "0123456789." for c in destination.name[7:]))))
    # Preserve importable modules, native libraries and license notices.
    return (destination.suffix.lower() in {".py", ".pyc", ".so", ".dylib", ".pyd", ".dll"}
            or ".so." in destination.name
            or destination.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")))


analysis.datas = [entry for entry in analysis.datas if keep_torch_runtime(entry)]
analysis.binaries = [entry for entry in analysis.binaries if keep_torch_runtime(entry)]
archive = PYZ(analysis.pure)
executable = EXE(
    archive, analysis.scripts, [], exclude_binaries=True,
    name="translatedsubs-backend", console=True, target_arch="arm64",
    codesign_identity=None, contents_directory="_internal",
)
bundle = COLLECT(executable, analysis.binaries, analysis.datas,
                 name="translatedsubs-backend")
