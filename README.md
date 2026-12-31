# MvC2 Randomizer

A Windows app that brings community-made art into **Marvel vs. Capcom 2** on Steam
(*MARVEL vs. CAPCOM Fighting Collection: Arcade Classics*): **13,000+ character palettes,
300+ stages - including stages ported from other fighting games**, new effect colors and
a much tougher Arcade mode.

Pick what you like and the app mixes it into your game - something new every time you
play, or exactly the setup you choose.

> **[Download MvC2Randomizer.exe from the latest release](https://github.com/karttoon/mvc2-randomizer/releases/latest)**
>
> A single Windows exe, nothing to install. See [Getting started](#getting-started).

![Home tab](docs/images/home.png)

## Getting started

> **Tip: start from a fresh, unmodded game.** It isn't required - the app can import mods
> you already have - but files changed by other tools (mod managers, ArcTool repacks,
> older patches) can cause problems we can't predict. To get a clean game, in Steam
> right-click the game > Properties > Installed Files > **Verify integrity of game files**.

1. Download **`MvC2Randomizer.exe`** from the
   [latest release](https://github.com/karttoon/mvc2-randomizer/releases/latest) and put it in
   a folder of its own. It keeps its settings in a `data` folder next to it.
2. Run it. First-time setup finds your game and backs up your game file before anything
   changes. If your game is already modded (PalMod colors, stage mods, an earlier
   randomizer), leave **Import my custom colours and stages** ticked - see
   [Already modded?](#already-modded-import-your-custom-content).

   ![First-time setup](docs/images/first-run.png)

3. Pick a starting point (you can change it later):
   - **Shuffle everything** - new colors and stages every time. Lock anything you want to keep.
   - **Just add stages - keep my colours** - your colors stay exactly as they are.
   - **I'll pick everything myself** - everything starts off and nothing in your game
     changes until you switch it on.

   ![What to change](docs/images/first-run-choose.png)

4. Follow the **Getting started** checklist at the top of the Home tab. Each step has a button:
   - **Download** the gallery - the community palettes and stages (about 830 MB). You can
     keep using the app while it downloads.
   - Optionally start from a **curated list** of hand-picked palettes, so you don't have to
     review thousands yourself.
   - **Apply to game** writes your choices into the game. Nothing changes until you do this.
   - Optionally **Set up...** the Steam launch option, so every time you press Play in Steam
     your settings are applied before the game starts.

That's it - start the game and play.

**How the random part works:** the app picks from what you've **Kept** in the galleries
(and, if **Settings > Randomize pool** says so, from everything you haven't reviewed yet).
Anything you **lock** - a palette on a button, a stage in a slot - never changes.

## What's in it

### Palettes

Over 13,000 palettes for every character and all six button colors, from the
[MvC2 Skins Gallery](https://github.com/karttoon/mvc2-skins). Browse them in the Palette
Gallery and keep or reject each one. There's no limit on how many you keep - the more you
keep, the more variety you get.

![Palette Gallery - Magneto](docs/images/palette-gallery.png)

### Stages

Play MvC2 on stages from other fighting games: 207 ports from Melty Blood: Type Lumina,
Guilty Gear, Ultimate Marvel vs. Capcom 3, Tatsunoko vs. Capcom, Dragon Ball FighterZ, the
CPS2 Marvel and Street Fighter games and more - plus 83 retextures of MvC2's own stages and
28 custom stages made from scratch.

MvC2 has 17 stage slots - the stages in the game's rotation - and ports and custom stages
can go into any slot they fit. Keep the stages you like (green), reject the rest (red), and
group favorites into playlists.

Ported stages keep the slot's own animated effects: the snow in the snowy Clock Tower,
the bats in both Caves, the rats in the Factory and the vulture in both Deserts.

![Stage Gallery - Clock Tower (snowy)](docs/images/stage-gallery.png)

### FX colors

Fireballs, beams, sparks and other effects can be recolored with ten themes (Shades,
Opposite, Rainbow, Rainbow Reverse, Grayscale, Invert, Chaos, Thermal, Night Vision and
Neon). Set one theme for everyone, or lock single effects to their own theme and color.

![FX tab - Akuma](docs/images/fx.png)

### Arcade mode

Arcade mode, turned up to 11. All 56 characters have new CPU AI with real combos - nearly
700 of them. The CPU fights at full strength from the first second and deals and takes
full damage, like a human player.

- **CPU teams** - fully random teams (any three characters, random assists, new every
  fight), or teams from your own lists - top tier, ratio, whatever you want to practice
  against.
- **Smarter behavior** - every character is tuned to play more like a real opponent.
- **Delayed hyper combos (DHC)** - the CPU can DHC.
- **Endless Tower** - after fight 7 the tower starts over with new opponents until you
  lose. No more Abyss.

![Arcade tab](docs/images/arcade.png)

Build your own CPU team lists - characters and their α / β / γ assists:

![Team lists](docs/images/team-editor.png)

The Arcade features run alongside the game, so keep the app open while you play
(minimized is fine), or start the game through Steam with the launch option.

## Locks, mixes and sharing

- **Locks** (Locks tab) - pin a palette to a character's button, or a stage to a slot, so it
  never changes. Each lock shows a preview.
- **Stage effects** - the small icon beside a slot number turns that slot's snow, bats,
  rats or vulture on (green) or off (grey). **Settings > Stage effects** turns them all off.
- **Cross-slot stages** (Settings, on by default) - ported and original stages can go in
  any slot they fit, not just Training.
- **Your mix** - pick the six palettes you want for a character (one per button) right in
  the Palette Gallery.
- **Export game file** (Home) - save your finished game file for a friend who just wants to
  drop it in, no app needed.
- **Curated mixes** (Settings) - share your keeps, rejects, locks, playlists and FX setup,
  or start from someone else's.

![Locks tab - stage slots](docs/images/locks-stages.png)

## Staying up to date

The app never goes online unless you ask it to.

- **Buttons** - download the gallery, or **Check for CPU pack updates** (Arcade tab, or
  Settings > Content), whenever you like.
- **Update checks (optional, off by default)** - **Settings > Updates** can check for a new
  app version, CPU pack and gallery content each time the app starts. Anything new shows
  as a gold dot on its tab - no pop-ups. The app can update itself in one click.

## Your game stays safe

Before changing anything, the app saves a copy of your game file exactly as it was.
**Home > Restore** puts back that original file, the stock game, or just some parts
(palettes, FX colors, stages, CPU). Anything you switch off is left alone.

![Restore](docs/images/restore.png)

## Your own palettes and stages

### Already modded? Import your custom content

Tick the box in first-time setup, or use **Home > Import custom content...** any time. The
app reads your game (or your original game file, or someone else's `game_50.arc`) and saves
what it finds as its own files, locked where they were:

- **Palettes** go to `custom\skins\<Character>\`, locked to their button.
- **Hand-edited effect colors** go to `custom\fx\` and are put back every time you apply.
- **Stages** go to `custom\stages\`, locked to their slot.

Your game looks the same after the next apply, and from then on you can mix, swap and
share it all like gallery content. Anything that turns out to be a gallery item gets its
gallery name and preview. **Unique to me** (in both galleries) shows only what's yours.

Imported stages are only offered in the slot they came from, since a stage taken from a
game file may have been made for that one slot:

![Your imported stages](docs/images/stage-gallery-yours.png)

### Adding your own files

- **Palette sheets** - use **Add my own palettes...** in the Palette Gallery, or put them in
  `custom\skins\<Character>\`. A sheet must be in the gallery format: an indexed PNG with
  that character's exact layout.
- **Stage files** (POL/TEX `.BIN` pairs) - use **Add my own stage files...** in the Stage
  Gallery, or put them in `custom\stages\`.

## Something wrong?

- **Crashes or odd visuals on a modded game?** Try a clean game first: in Steam,
  right-click the game > Properties > Installed Files > **Verify integrity of game files**,
  then Apply again. This also resets files changed by other tools, which the app's Restore
  can't touch.
- **Want your old game back?** **Home > Restore**.
- **Reporting a bug?** **Settings > Save support info** zips your settings and logs (never
  your game file) to send along with it. Tick **Detailed diagnostics** first if you're asked
  to - it adds a full profile of your install (game version, how your game file differs
  from stock, other mod tools found). It's read only and never goes online.

## Credits

Palettes and stages are made by the MvC2 community - see the
[MvC2 Skins Gallery](https://github.com/karttoon/mvc2-skins) for the artists. Palette data
and character offsets come from [PalMod](https://github.com/Preppy/PalMod)'s MvC2
definitions.

## License

MIT
