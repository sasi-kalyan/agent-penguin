# PyInstaller spec for the Windows build. Build with: powershell -File build\build_exe.ps1
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

# Python 3.15 ships a stable-ABI shim that cryptography's native module imports; PyInstaller misses it.
extra_binaries = []
shim = os.path.join(sys.base_prefix, "abi3t-compat", "python3t.dll")
if os.path.exists(shim):
    extra_binaries.append((shim, "."))

a = Analysis(
    ["../src/launcher.py"],
    pathex=["../src"],
    binaries=extra_binaries,
    datas=[
        ("../src/api/static", "api/static"),
        ("../assets/image.png", "assets"),
    ],
    # uvicorn picks its HTTP/loop/lifespan implementations by name at runtime.
    hiddenimports=collect_submodules("uvicorn"),
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AgentPenguin",
    console=True,  # keeps the server log visible; closing the window stops the app
)
coll = COLLECT(exe, a.binaries, a.datas, name="AgentPenguin")
