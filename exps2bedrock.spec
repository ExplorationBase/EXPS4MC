# PyInstaller spec (Windows): pyinstaller exps2bedrock.spec
import glob

from kivy_deps import angle, glew, sdl2

# optional terrain helpers; the build still works without them
helpers = [(f, "terraingen") for f in glob.glob("tools/terraingen/terraingen-*.exe")]

a = Analysis(
    ["app/main.py"],
    pathex=["tools", "app"],
    datas=[("blocks.txt", ".")] + helpers,
    hiddenimports=["export_bedrock_old", "build_terraingen", "terrain_fill", "exps_reader",
                   "world_ir", "nbt", "leveldb_writer", "exps_ui", "PIL",
                   "tkinter", "tkinter.filedialog"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="EXPS2Bedrock", console=False)
coll = COLLECT(exe, a.binaries, a.datas,
               *[Tree(p) for p in sdl2.dep_bins + glew.dep_bins + angle.dep_bins], name="EXPS2Bedrock")
