from PyInstaller.utils.hooks import collect_data_files, copy_metadata

guides = [(name, ".") for name in ("README.rst", "editor.rst", "services.rst", "drive.rst")]
a = Analysis(
    ["documents.py", "wiki.py"],
    datas=guides + copy_metadata("keyring") + collect_data_files("spellchecker"),
    hiddenimports=["keyring.backends.Windows", "spellchecker"],
)
pyz = PYZ(a.pure)
# The extraction process needs binary stdin/stdout even though the GUI is windowed.
hooks = a.scripts[:-2]
worker = EXE(pyz, hooks + [a.scripts[-2]], exclude_binaries=True, name="WikiExtract", console=True)
app = EXE(pyz, hooks + [a.scripts[-1]], exclude_binaries=True, name="PersonalWiki", console=False)
bundle = COLLECT(app, worker, a.binaries, a.datas, name="PersonalWiki")
