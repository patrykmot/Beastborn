# Task: Upgrade Beastborn UI, Pixel Art Animations \& Audio

We are upgrading the frontend of **Beastborn** (a DOM-based tactical grid game built with HTML, Bootstrap 5, jQuery, and custom CSS/JS). Keep the core game logic intact, and focus on visual polish, pixel-art rendering, unit animations, and sound effects.

## 1\. Tech Stack \& Recommended Libraries

* **Core:** Keep existing jQuery 3.7 and Bootstrap 5.3 structure (`#board`, `.tile`, `.unit`, `#fx`).
* **Audio (Zero-Asset Retro SFX):** Integrate **ZzFX** (tiny procedural Web Audio synthesizer) for UI blips, footsteps, attacks, venom ticks, and error buzzes. Optionally support standard HTML5 `Audio` / **Howler.js** if loading `.ogg`/`.mp3` files later.
* **Fonts:** Load a crisp pixel/fantasy font via Google Fonts (e.g., *Silkscreen* or *Press Start 2P* for headers/numbers, paired with a clean readable UI font).

## 2\. Pixel Art \& Animated Beasts (CSS + DOM)

* **Pixel Rendering:** Update `.tile` and `.sprite` CSS to use `image-rendering: pixelated;` and transition from single static SVGs to horizontal PNG spritesheets (e.g., 32x32 frames scaled up to `--tile: 64px`).
* **Team Color Separation:** Since multi-colored pixel art cannot use solid SVG masks, apply `--team` colors to the unit's base pedestal/ring (`.disc`), drop-shadow, or status badges instead of tinting the whole sprite.
* **Sprite Animations:**

  * Implement CSS `steps()` keyframe animations for **Idle** (looping, staggered with random negative `animation-delay` so units don't bob in sync), **Attack**, and **Hurt** states.
  * Add horizontal flipping (`.face-left` using `transform: scaleX(-1)`) based on movement/attack direction.
  * Trigger one-off attack/hurt sprite swaps and physical lunge transitions in JS when combat events resolve, returning to idle on `animationend`.
* **2.5D Terrain \& Elevation:** Enhance `.terrain-grass`, `.terrain-mud`, and `.elev-1` / `.elev-2` with pixel-art tile textures and faux-3D cliff depth (`translateY` offset + bottom border/box-shadow).

## 3\. UI \& "Juice" Improvements

* **World-Space Combat Text (`#fx`):** Spawn animated floating numbers (`-4 HP`, `-2 Venom`, `-6 EN`) over tiles in the existing `#fx` overlay during actions.
* **Cursor Floating Tooltip:** Replace/supplement the static bottom-right `#hover-info` card with a compact floating tooltip near the hovered tile showing terrain info and a **combat damage preview** when hovering over attackable enemies.
* **Action Telegraphing:** Clearly highlight attackable enemy tiles in range (e.g., red target border/reticle) and preview movement paths/EN costs on hover.
* **Audio Controls:** Add a mute/unmute toggle button in the top `<nav>` bar (persisted in `localStorage`) and initialize the Web Audio context on the user's first click.
* **Theme Polish:** Sharpen Bootstrap card/button border radii and refine dark-mode contrast to match a tactical pixel-art aesthetic.

## Deliverables

Provide the updated `index.html`, `beastborn.css`, and `beastborn.js` (plus placeholder/fallback handling so the game still renders cleanly before final PNG spritesheets are dropped into `/static/img/`).
