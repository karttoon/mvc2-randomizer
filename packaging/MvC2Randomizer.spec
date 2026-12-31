# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the MvC2 Randomizer GUI.

Build:  py -m PyInstaller packaging/MvC2Randomizer.spec --noconfirm
Output: dist/MvC2Randomizer.exe   (onefile, windowed)

The randomizer needs Pillow (PIL), so - unlike the Mix Converter - PIL is kept
in the bundle. Skins are downloaded at runtime (not embedded). The engine
(mvc2_randomizer.py + mvc2_data/) is imported in-process, so it's declared in
hiddenimports and the repo root is on pathex.
"""
import os

ROOT = os.path.dirname(os.path.abspath(SPECPATH))    # repo root (parent of packaging/)
RANDGUI = os.path.join(ROOT, "randgui")

# Flat GUI modules (bare `import config` etc.) plus the CLI engine and its data
# package - list them so analysis doesn't miss the dynamic/in-process imports.
HIDDEN = [
    "config", "randomize", "steamcfg", "palettes", "locks", "stagegal", "presets",
    "PIL.ImageTk",
    "mvc2_randomizer",
    "mvc2_data", "mvc2_data.characters", "mvc2_data.steam", "mvc2_data.stages",
    # Cross-slot stage merge (numpy repack + stdlib merge)
    "mvc2_data.stagemerge", "mvc2_data.stagemerge.tex",
    "mvc2_data.stagemerge.repack_tex", "mvc2_data.stagemerge.merge_slot",
    "numpy",
    # Arcade tab: CPU-AI pack installer + live memory companion
    "mvc2_data.arcade_ai", "mvc2_data.ai_pack_apply", "mvc2_data.arcade_companion",
    # game check / backup / restore, and the activity log
    "mvc2_data.gamecheck", "activity",
    # HTTPS with a bundled certificate list as fallback (mvc2_data/net.py)
    "mvc2_data.net", "certifi",
    # onboarding: Home checklist, import from a game file, update checks
    "onboard", "importer", "updates",
    # stage effects (snow/bats/rats/vulture), Carnival split, detailed diagnostics
    "mvc2_data.stagemerge.stockfx", "mvc2_data.stagemerge.behind",
    "mvc2_data.stagemerge.split_merge", "diagnostics",
]

# The Arcade CPU-AI pack: manifest, the pack's AI files, the stock ones
# (restored when the AI is turned off) and earlier versions' md5s.
# Refresh from ArcadeLogic with: py tools/sync_arcade.py --build
_AI = os.path.join(ROOT, "mvc2_data", "ai_pack")
AI_DATAS = [(os.path.join(_AI, f), "mvc2_data/ai_pack")
            for f in ("ai_pack.json", "known_md5.json") if os.path.exists(os.path.join(_AI, f))]
for _sub in ("entries", "stock"):
    AI_DATAS += [(os.path.join(_AI, _sub, f), "mvc2_data/ai_pack/" + _sub)
                 for f in sorted(os.listdir(os.path.join(_AI, _sub)))]

a = Analysis(
    [os.path.join(RANDGUI, "gui.py")],
    pathex=[RANDGUI, ROOT],
    binaries=[],
    # Bundle the small stock-palette data used to reset the game to vanilla
    # (replaces keeping a full game_50.arc backup).
    datas=[(os.path.join(ROOT, "mvc2_data", "vanilla_palettes.bin"), "mvc2_data"),
           (os.path.join(ROOT, "mvc2_data", "vanilla_stage_hashes.json"), "mvc2_data"),
           # pre-1.0.7 "vanilla" blocks, so they aren't mistaken for outside edits
           (os.path.join(ROOT, "mvc2_data", "legacy_vanilla_hashes.json"), "mvc2_data"),
           (os.path.join(ROOT, "mvc2_data", "sheet_specs.json"), "mvc2_data"),
           # one sheet layout per character, for importing palettes from a game file
           (os.path.join(ROOT, "mvc2_data", "sheet_templates.zip"), "mvc2_data"),
           # Hand-curated primary/secondary color indices for gallery sorting
           (os.path.join(ROOT, "randgui", "core_colors.json"), "."),
           # FX effect-palette catalogue (verdicts + base_idx) and the effect /
           # body sprites the FX tab previews with. core_colors is also placed
           # under randgui/ where fx.py's fallback looks.
           (os.path.join(ROOT, "mvc2_data", "fx_targets.json"), "mvc2_data"),
           (os.path.join(ROOT, "mvc2_data", "fx_sprites.bin"), "mvc2_data"),
           (os.path.join(ROOT, "mvc2_data", "fx_bodysprites.bin"), "mvc2_data"),
           (os.path.join(ROOT, "randgui", "core_colors.json"), "randgui"),
           # default Arcade CPU team lists (copied to data/ on first use)
           (os.path.join(ROOT, "mvc2_data", "arcade_teams.json"), "mvc2_data"),
           # assist types per character, for the team editor
           (os.path.join(ROOT, "mvc2_data", "arcade_assists.json"), "mvc2_data"),
           (os.path.join(ROOT, "mvc2_data", "arcade_dhc.json"), "mvc2_data"),
           # stock-game reference (tools/build_stock_reference.py): every file's
           # fingerprint for the game check, and the stock stages for restore
           (os.path.join(ROOT, "mvc2_data", "stock_entries.json"), "mvc2_data"),
           (os.path.join(ROOT, "mvc2_data", "stock_stages.bin"), "mvc2_data")]
          + AI_DATAS,
    hiddenimports=HIDDEN,
    hookspath=[],
    # Guard sys.stdout/stderr (None in a windowed build) before numpy inits.
    runtime_hooks=[os.path.join(ROOT, "packaging", "rth_stdio.py")],
    excludes=["pytest", "setuptools"],   # keep PIL + numpy - the engine needs them
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MvC2Randomizer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,          # --windowed (no console popup in launcher mode)
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, "packaging", "app.ico")
        if os.path.exists(os.path.join(ROOT, "packaging", "app.ico")) else None,
)
