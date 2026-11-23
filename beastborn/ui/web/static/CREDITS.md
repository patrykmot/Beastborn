# Licences and credits

Beastborn itself (the code, the labels and the pixel-art terrain) is Copyright (C) 2026 Patryk Motyczyński and
licensed under the GNU General Public License, version 3 or later: see `LICENSE` in the project root.

The files below come from others and keep their own licences. Icons, libraries and the font were downloaded with
`tools/fetch_assets.py` (pinned versions).

## Icons: game-icons.net (CC BY 3.0)

Licence: [Creative Commons Attribution 3.0](https://creativecommons.org/licenses/by/3.0/).
Source: <https://game-icons.net> / <https://github.com/game-icons/icons>, taken from the npm package `@iconify-json/game-icons@1.2.4`.

| File | Icon | Author |
|---|---|---|
| `img/units/boss.svg` | ogre | Delapouite |
| `img/units/knight.svg` | black-knight-helm (the Boss of a human player, web UI only) | Delapouite |
| `img/units/big_rat.svg` | rat | Delapouite |
| `img/units/peasant.svg` | farmer | Delapouite |
| `img/units/archer.svg` | archer | Delapouite |
| `img/terrain/grass.svg` | grass | Delapouite |
| `img/terrain/swamp.svg` | swamp | Delapouite |
| `img/terrain/hills.svg` | hills | Delapouite |
| `img/effects/venom.svg` | poison-bottle | Lorc |
| `img/effects/acid.svg` | acid | Sbed |

The page footer shows the attribution: "Icons by Delapouite, Lorc & Sbed — game-icons.net — CC BY 3.0".
Changes: the game recolours the icons in the team colours and draws them as small pixel sprites in the browser.

## Libraries (MIT)

| File | Library |
|---|---|
| `vendor/jquery/jquery-3.7.1.min.js` | [jQuery](https://jquery.com) 3.7.1 (MIT) |
| `vendor/bootstrap/*` | [Bootstrap](https://getbootstrap.com) 5.3.3 (MIT) |
| `vendor/bootstrap-icons/*` | [Bootstrap Icons](https://icons.getbootstrap.com) 1.11.3 (MIT) |
| `vendor/zzfx/ZzFX.js` | [ZzFX](https://github.com/KilledByAPixel/ZzFX) 1.4.0 by Frank Force (MIT): the procedural sound effects |

## Font: Pixelify Sans (SIL Open Font License 1.1)

`vendor/pixelify-sans/*.woff2`: [Pixelify Sans](https://fonts.google.com/specimen/Pixelify+Sans) by Stefie Justprince,
the Google Font as packaged in `@fontsource/pixelify-sans@5.3.0`: the pixel font of the page (headings, buttons,
numbers) in every language. Licence text: `vendor/pixelify-sans/OFL.txt`.

## Pixel-art terrain

`img/terrain/px/*.png`: drawn for Beastborn by `tools/make_pixel_tiles.py` (same licence as the game).

## Music (not covered by the GPL)

`music/intro.m4a`, `music/fight.m4a`, `music/wonGame.m4a` and `music/lostGame.m4a`: made with [Suno](https://suno.com)
([intro](https://suno.com/song/fb10f16a-0556-42f9-891b-bd7f930c8daa?sh=eWH9OwrQMnj4DoGS), [fight](https://suno.com/song/16c670d4-c8c3-4f61-b53d-6cbd05519d0c?sh=SRSmE8KxfvxHQYEI)); used under Suno's terms of service.
