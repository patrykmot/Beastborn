// SPDX-FileCopyrightText: 2026 Patryk Motyczyński
// SPDX-License-Identifier: GPL-3.0-or-later
/* Beastborn web client (jQuery + Bootstrap), pixel-art edition.
 *
 * The server owns all game state, including which unit acts now (the game picks it, players
 * cannot). This file only sends intents, draws the state JSON it gets back, shows hover
 * previews from that state and animates new moves, attacks and status ticks before drawing the new state.
 *
 * WatchState (state.watching): a bot plays. The board takes no input; the page asks the server for one
 * bot unit turn at a time (bot-step), animates it, shows what the bot says, and repeats until a human
 * is to move. Only "New game" (and "Copy link") work meanwhile.
 *
 * Sprites: the Boss of a human-played side looks like a knight (img/units/knight.svg), the bot's Boss is the ogre.
 * A unit type (or "knight") listed in img/units/sheets/sheets.json is drawn from its PNG sprite sheet (rows idle, attack,
 * hurt). Every other type is drawn from its SVG icon, turned into a small pixel sprite in a canvas (Pixels below),
 * so the game renders cleanly before any sheet exists. Sound: ZzFX (vendor/zzfx), loaded on the first click or key;
 * music: music/intro.m4a (start screen) and music/fight.m4a (game), looped. The gear menu in the navbar sets both
 * (on / off, volume); the choice is kept in localStorage.
 */
$(function () {
  "use strict";

  console.info(document.title);

  /** A CSS colour as #rrggbb (the pixel sprites need numbers). */
  function toHex(cssColor, fallback) {
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.fillStyle = fallback;
    ctx.fillStyle = cssColor || fallback;  // an invalid colour is ignored and the fallback stays
    return /^#[0-9a-f]{6}$/i.test(ctx.fillStyle) ? ctx.fillStyle : fallback;
  }
  // Team colours come from --player-1 / --player-2 in index.html (the one place to change them)
  const rootStyle = getComputedStyle(document.documentElement);
  const PLAYER_COLORS = [
    toHex(rootStyle.getPropertyValue("--player-1").trim(), "#eab308"),  // Player 1, the good side
    toHex(rootStyle.getPropertyValue("--player-2").trim(), "#9333ea"),  // Player 2 or the bot, the bad side
  ];
  const SPRITES = new Set(["boss", "knight", "big_rat", "peasant", "archer"]);  // pictures in img/units
  const MIN_TILE = 28, MAX_TILE = 64, TILE_STEP = 16;  // tiles snap to multiples of 16 px: crisp 16x16 textures
  const BOT_SEAT = 1;        // "Player vs Bot": the bot plays Player 2, the human moves first
  const IDLE_MS = 1200;      // one idle bob (CSS idle-bob)

  let state = null;          // last state from the server
  let busy = false;          // a request is in flight
  let hover = null;          // {x, y} of the tile under the mouse
  let gameOverShown = null;  // game id for which the modal was already shown
  let seenSeq = 0;           // last action already shown; only newer steps are animated
  let watchXhr = null;       // the bot-step request in flight (WatchState)
  let generation = 0;        // bumped on every new / loaded game: late responses of an old game are dropped
  let watchFailed = false;   // a bot-step failed: show a "Continue" button instead of the spinner
  let lastActiveUnit = null; // to play a sound when a human's unit gets its turn
  const facing = new Map();  // unit id -> true when it looks left (kept across redraws)
  const WATCH_PAUSE_MS = 350; // short breath between two bot turns
  const gameOverModal = new bootstrap.Modal("#game-over-modal");

  // ------------------------------------------------------------------ storage (may be missing or throw)
  const store = {
    get(name) { try { return window.localStorage.getItem(name); } catch (err) { return null; } },
    set(name, value) { try { window.localStorage.setItem(name, value); } catch (err) { /* private mode */ } },
  };

  // ------------------------------------------------------------------ translations (labels from GET /api/labels/<language>)
  /** Every text on the page comes from the server's labels_<language>.json. Default: the browser's language
   * (Polish -> pl, anything else -> en); the settings menu changes it, kept in localStorage. */
  const I18n = (() => {
    const KEY = "beastborn.lang";
    const LANGUAGES = ["en", "pl"];
    const detect = () => {
      const wanted = (navigator.languages && navigator.languages[0]) || navigator.language || "en";
      return String(wanted).toLowerCase().startsWith("pl") ? "pl" : "en";
    };
    let language = LANGUAGES.includes(store.get(KEY)) ? store.get(KEY) : detect();
    let labels = {};
    let plurals = new Intl.PluralRules(language);
    const loaded = {};  // language -> labels, fetched once

    const fill = (template, params, show) =>
      template.replace(/\{(\w+)\}/g, (match, name) => (name in params ? show(params[name]) : match));
    const plain = (value) => (value && typeof value === "object" ? TX(value) : String(value));

    /** The label of ``key`` with its {placeholders} filled (a parameter may be a Text JSON from the server). */
    function T(key, params = {}, fallback = undefined) {
      return fill(labels[key] ?? fallback ?? key, params, plain);
    }
    /** A plural label: key.one / key.few / key.many / key.other, chosen for ``count`` in this language. */
    function TN(key, count, params = {}) {
      const form = `${key}.${plurals.select(count)}`;
      return T(form in labels ? form : `${key}.other`, { count, ...params });
    }
    /** A Text JSON from the server: {key, params, fallback}. */
    function TX(text) {
      return text ? T(text.key, text.params || {}, text.fallback) : "";
    }
    /** As HTML: the label escaped, the parameters inserted as given (they are HTML already). */
    function TH(key, html = {}) {
      return fill(esc(labels[key] ?? key), html, String);
    }

    /** Puts labels into the static page: data-i18n (text), data-i18n-title / -placeholder / -aria-label. */
    function apply(root = document) {
      const set = (attr, write) => $(root).find(`[${attr}]`).each(function () {
        const text = labels[this.getAttribute(attr)];
        if (text !== undefined) write(this, text);
      });
      set("data-i18n", (el, text) => { el.textContent = text; });
      set("data-i18n-title", (el, text) => { el.title = text; });
      set("data-i18n-placeholder", (el, text) => { el.placeholder = text; });
      set("data-i18n-aria-label", (el, text) => { el.setAttribute("aria-label", text); });
      $("[data-lang]").each(function () { $(this).toggleClass("active", this.dataset.lang === language); });
    }

    /** Fetches the labels of ``wanted`` (once) and shows the page in it. Keeps the old labels if that fails. */
    async function use(wanted) {
      if (!LANGUAGES.includes(wanted)) wanted = "en";
      try {
        if (!loaded[wanted]) {
          const response = await fetch(`/api/labels/${wanted}`);
          if (!response.ok) throw new Error(`labels ${wanted}: ${response.status}`);
          loaded[wanted] = (await response.json()).labels;
        }
      } catch (err) {
        console.warn("labels unavailable", err);
        return false;
      }
      language = wanted;
      labels = loaded[wanted];
      plurals = new Intl.PluralRules(language);
      document.documentElement.lang = language;
      apply();
      return true;
    }

    function choose(wanted) {
      store.set(KEY, wanted);
      return use(wanted);
    }

    return { T, TN, TX, TH, use, choose, apply, get language() { return language; } };
  })();
  const { T, TN, TX, TH } = I18n;

  // ------------------------------------------------------------------ audio settings (kept in localStorage)
  /** Music and sound effects: each can be switched on / off and has a volume 0-100. */
  const Settings = (() => {
    const KEY = "beastborn.audio";
    const CHANNELS = ["music", "sfx"];
    const DEFAULT_VOLUME = { music: 10, sfx: 50 };  // until the player changes them
    let saved = null;
    try { saved = JSON.parse(store.get(KEY) || "null"); } catch (err) { saved = null; }
    const values = {};
    for (const channel of CHANNELS) {
      const s = (saved && saved[channel]) || {};
      const volume = Number(s.volume);
      values[channel] = {
        on: typeof s.on === "boolean" ? s.on : true,
        volume: Number.isFinite(volume) ? Math.max(0, Math.min(100, Math.round(volume))) : DEFAULT_VOLUME[channel],
      };
    }
    if (!saved && store.get("beastborn.muted") === "1") values.sfx.on = false;  // the old sound on / off switch
    const listeners = [];
    return {
      CHANNELS,
      get: (channel) => ({ ...values[channel] }),
      /** 0..1; 0 when the channel is switched off. */
      level: (channel) => (values[channel].on ? values[channel].volume / 100 : 0),
      set(channel, patch) {
        Object.assign(values[channel], patch);
        store.set(KEY, JSON.stringify(values));
        listeners.forEach((listener) => listener(channel));
      },
      onChange: (listener) => listeners.push(listener),
    };
  })();

  // ------------------------------------------------------------------ sound effects (ZzFX, procedural: no audio files)
  const Sound = (() => {
    const SFX = {
      blip: [0.35, 0, 880, 0, 0.02, 0.04, 1],
      select: [0.3, 0, 520, 0, 0.03, 0.07, 1, 1, 0, 0, 260, 0.04],
      step: [0.22, 0.2, 70, 0.005, 0.01, 0.04, 4, 2, 0, 0, 0, 0, 0, 2],
      swing: [0.45, 0.05, 320, 0.01, 0.02, 0.12, 4, 1.5, -14],
      bow: [0.45, 0.05, 760, 0.005, 0.03, 0.12, 1, 1, -28],
      hit: [0.7, 0.05, 150, 0, 0.03, 0.16, 2, 2, -8, 0, 0, 0, 0, 1.2],
      hurt: [0.5, 0.1, 240, 0, 0.04, 0.18, 3, 1.5, -6, 0, 0, 0, 0, 0.4],
      die: [0.6, 0.05, 300, 0.02, 0.18, 0.45, 2, 1.5, -3, 0, 0, 0, 0, 0.6, 0, 0.2],
      venom: [0.4, 0.1, 620, 0.01, 0.05, 0.14, 0, 1, -15, 0, 0, 0, 0.06, 0, 0, 0, 0, 0.8],
      error: [0.4, 0, 110, 0, 0.08, 0.08, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0.3],
      win: [0.5, 0, 392, 0.02, 0.24, 0.35, 1, 1, 0, 0, 196, 0.12, 0.12],
      lose: [0.5, 0, 330, 0.02, 0.3, 0.4, 1, 1, -2, 0, -110, 0.15],
      // the end of a game against the bot: a happy boing per hop and a little fanfare, or a sad cry and a thud
      hop: [0.4, 0, 300, 0.01, 0.05, 0.12, 1, 1, 14],
      yay: [0.45, 0, 523, 0.02, 0.22, 0.3, 1, 1, 0, 0, 262, 0.06, 0.12, 0, 0, 0, 0, 0.8],
      cry: [0.45, 0.05, 560, 0.04, 0.3, 0.5, 2, 1.6, -7, -0.3, 0, 0, 0, 0.05, 0, 0.05, 0, 0.75, 0.05, 0.3],
      thud: [0.6, 0.1, 70, 0, 0.04, 0.22, 4, 1, -2, 0, 0, 0, 0, 0.6, 0, 0.3],
    };
    const MASTER = 0.5;  // ZzFX volume at 100%
    let engine = null;   // ZZFX once loaded
    let loading = null;

    /** The Web Audio context starts on the user's first click or key (browsers block it before). */
    function unlock() {
      if (loading) return loading;
      loading = import("/static/vendor/zzfx/ZzFX.js")
        .then((module) => {
          engine = module.ZZFX;
          return engine.audioContext.resume();
        })
        .catch((err) => console.warn("sound unavailable", err));
      return loading;
    }

    /** ``pitch``: the sound's frequency times this (1.26 = a major third up). */
    function play(name, volume = 1, pitch = 1) {
      const level = Settings.level("sfx");
      if (level === 0) return;
      if (!engine) {
        if (loading) loading.then(() => engine && play(name, volume, pitch));
        return;
      }
      try {
        engine.volume = MASTER * level;
        const params = [...SFX[name]];
        params[2] *= pitch;
        engine.playSamples([engine.buildSamples(...params)], volume);
      } catch (err) { /* a sound must never break the game */ }
    }

    return { play, unlock };
  })();

  // ------------------------------------------------------------------ music (looped tracks, HTML5 Audio)
  /** intro.m4a on the start screen, fight.m4a in a game; tracks fade into each other. */
  const Music = (() => {
    const TRACKS = {
      intro: "/static/music/intro.m4a",  // start screen
      fight: "/static/music/fight.m4a",  // a game
      won: "/static/music/wonGame.m4a",  // the human beat the bot
      lost: "/static/music/lostGame.m4a",  // the bot won
    };
    const FADE_MS = 700;
    const players = {};      // track name -> Audio, made when first needed
    const fades = new Map(); // Audio -> interval id
    let current = null;      // the track that should play now
    let unlocked = false;    // browsers allow playing only after the first click or key

    function player(name) {
      if (!players[name]) {
        const audio = new Audio(TRACKS[name]);
        audio.loop = true;
        audio.preload = "auto";
        audio.volume = 0;
        players[name] = audio;
      }
      return players[name];
    }

    function fadeTo(audio, target, ms, then) {
      clearInterval(fades.get(audio));
      fades.delete(audio);
      const from = audio.volume, start = performance.now();
      const stepTo = (t) => { audio.volume = Math.max(0, Math.min(1, from + (target - from) * t)); };
      if (ms <= 0) { stepTo(1); if (then) then(); return; }
      const id = setInterval(() => {
        const t = Math.min(1, (performance.now() - start) / ms);
        stepTo(t);
        if (t >= 1) {
          clearInterval(id);
          fades.delete(audio);
          if (then) then();
        }
      }, 40);
      fades.set(audio, id);
    }

    /** Plays what should play now at the set volume, fades out the rest. */
    function sync(ms = FADE_MS) {
      const level = Settings.level("music");
      const audible = unlocked && level > 0 && !document.hidden;
      for (const [name, audio] of Object.entries(players)) {
        if ((name !== current || !audible) && !audio.paused) fadeTo(audio, 0, ms, () => audio.pause());
      }
      if (!current || !audible) return;
      const audio = player(current);
      if (audio.paused) {
        audio.volume = 0;
        audio.play().catch((err) => console.warn("music blocked", err));
      }
      fadeTo(audio, level, ms);
    }

    return {
      play(name) { if (current !== name) { current = name; sync(); } },
      unlock() { if (!unlocked) { unlocked = true; sync(); } },
      sync,
    };
  })();

  // ------------------------------------------------------------------ settings menu (navbar, every screen)
  function renderSettings() {
    for (const channel of Settings.CHANNELS) {
      const { on, volume } = Settings.get(channel);
      $(`#set-${channel}-on`).prop("checked", on);
      $(`#set-${channel}-vol`).val(volume).prop("disabled", !on);
      $(`#set-${channel}-val`).text(volume);
    }
    const silent = Settings.level("music") === 0 && Settings.level("sfx") === 0;
    $("#btn-settings").toggleClass("muted", silent)
      .html(`<i class="bi ${silent ? "bi-volume-mute-fill" : "bi-gear-fill"}"></i>`);
  }

  Settings.onChange((channel) => {
    renderSettings();
    if (channel === "music") Music.sync(150);
  });
  for (const channel of Settings.CHANNELS) {
    $(`#set-${channel}-on`).on("change", function () {
      Settings.set(channel, { on: this.checked });
      if (channel === "sfx") Sound.play("blip");
    });
    $(`#set-${channel}-vol`).on("input", function () { Settings.set(channel, { volume: Number(this.value) }); });
  }
  $("#set-sfx-vol").on("change", () => Sound.play("blip"));  // hear the new level on release
  $("[data-lang]").on("click", function () {
    Sound.play("blip");
    I18n.choose(this.dataset.lang).then(() => {
      StartMaps.render();
      HallOfFame.render();
      if (state) render();
    });
  });

  /** M: everything off, or (when all is off) everything back on. */
  function toggleAllSound() {
    const anyOn = Settings.CHANNELS.some((channel) => Settings.get(channel).on);
    Settings.CHANNELS.forEach((channel) => Settings.set(channel, { on: !anyOn }));
    if (!anyOn) Sound.play("blip");
  }

  renderSettings();
  $(document).one("pointerdown keydown", () => { Sound.unlock(); Music.unlock(); });
  $(document).on("visibilitychange", () => Music.sync(200));  // silent while the tab is hidden

  // ------------------------------------------------------------------ pixel sprites
  /** Unit sprites: PNG sheets from sheets.json, else the SVG icon drawn as a pixel sprite (data URL). */
  const Pixels = (() => {
    const RES = 24;          // fallback sprites are RES x RES pixels
    const OUTLINE = [13, 15, 19];
    const cache = new Map(); // "type|#color" -> data URL, or a Promise while drawing
    const sheets = {};       // unit type -> {url, frame, idle, attack, hurt, cols}

    const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
    const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));

    function loadImage(url) {
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve(img);
        img.onerror = reject;
        img.src = url;
      });
    }

    /**
     * An SVG icon as an image with a real size. The icons have only a viewBox; Firefox draws such an SVG
     * on a canvas as if it were 300 x 150 (the icon centred in it), so it came out squashed to half width.
     */
    async function loadSvg(url, px) {
      const response = await fetch(url);
      if (!response.ok) throw new Error(`${url}: ${response.status}`);
      let text = await response.text();
      text = text.replace(/<svg\b([^>]*)>/, (tag, attrs) =>
        /\swidth=/.test(attrs) ? tag : `<svg width="${px}" height="${px}"${attrs}>`);
      const blobUrl = URL.createObjectURL(new Blob([text], { type: "image/svg+xml" }));
      try {
        return await loadImage(blobUrl);
      } finally {
        URL.revokeObjectURL(blobUrl);
      }
    }

    /** The icon's shape, thresholded to RES x RES pixels, filled with a team-tinted ramp and a dark outline. */
    async function draw(type, hex) {
      const img = await loadSvg(`/static/img/units/${type}.svg`, RES * 8);
      const size = RES - 2;  // one pixel of room for the outline on each side
      const shape = document.createElement("canvas");
      shape.width = shape.height = RES;
      const sctx = shape.getContext("2d", { willReadFrequently: true });
      sctx.drawImage(img, 1, 1, size, size);
      const alpha = sctx.getImageData(0, 0, RES, RES).data;
      const inside = (x, y) => x >= 0 && y >= 0 && x < RES && y < RES && alpha[(y * RES + x) * 4 + 3] >= 110;

      const base = rgb(hex);
      const light = mix(base, [255, 255, 255], 0.45), shade = mix(base, [0, 0, 0], 0.35);
      const out = document.createElement("canvas");
      out.width = out.height = RES;
      const octx = out.getContext("2d");
      const pixels = octx.createImageData(RES, RES);
      for (let y = 0; y < RES; y++) {
        for (let x = 0; x < RES; x++) {
          let color = null;
          if (inside(x, y)) {
            if (!inside(x, y - 1) || !inside(x - 1, y)) color = light;   // lit from the top left
            else if (!inside(x, y + 1) || !inside(x + 1, y)) color = shade;
            else color = mix(base, [255, 255, 255], 0.12);
          } else if (inside(x - 1, y) || inside(x + 1, y) || inside(x, y - 1) || inside(x, y + 1)) {
            color = OUTLINE;
          }
          if (color) pixels.data.set([...color, 255], (y * RES + x) * 4);
        }
      }
      octx.putImageData(pixels, 0, 0);
      return out.toDataURL("image/png");
    }

    /** The data URL now, or null (drawing starts and onReady runs when it is done). */
    function get(type, hex, onReady) {
      if (!SPRITES.has(type)) return null;
      const id = `${type}|${hex}`;
      const hit = cache.get(id);
      if (typeof hit === "string") return hit;
      if (!hit) {
        const promise = draw(type, hex)
          .then((url) => { cache.set(id, url); return url; })
          .catch((err) => { console.warn("pixel sprite failed", type, err); cache.delete(id); return null; });
        cache.set(id, promise);
      }
      if (onReady) cache.get(id).then((url) => url && onReady(url));
      return null;
    }

    /** Reads sheets.json and preloads every sheet it lists; resolves to true when at least one is usable. */
    async function loadSheets() {
      let list;
      try {
        const response = await fetch("/static/img/units/sheets/sheets.json", { cache: "no-cache" });
        if (!response.ok) return false;
        list = await response.json();
      } catch (err) {
        return false;
      }
      const jobs = Object.entries(list).filter(([type]) => !type.startsWith("_")).map(async ([type, s]) => {
        const counts = [s.idle, s.attack, s.hurt].map((n) => Math.max(1, Number(n) || 1));
        const url = `/static/img/units/sheets/${s.file}`;
        try {
          await loadImage(url);
        } catch (err) {
          console.warn(`sprite sheet ${url} not found: ${type} uses its built-in sprite`);
          return false;
        }
        sheets[type] = { url, idle: counts[0], attack: counts[1], hurt: counts[2], cols: Math.max(...counts) };
        return true;
      });
      return (await Promise.all(jobs)).some(Boolean);
    }

    /** Swaps the SVG masks of static .sprite[data-px] elements (start screen, brand, winner) for pixel sprites. */
    function hydrate(root = document) {
      $(root).find(".sprite[data-px]").addBack(".sprite[data-px]").each(function () {
        const el = this;
        const hex = el.dataset.color || PLAYER_COLORS[Number(el.dataset.team) || 0];
        const apply = (url) => { el.style.setProperty("--px", `url(${url})`); el.classList.add("px-ready"); };
        const url = get(el.dataset.px, hex, apply);
        if (url) apply(url);
      });
    }

    return { get, loadSheets, hydrate, sheet: (type) => sheets[type] || null };
  })();

  // ------------------------------------------------------------------ API
  const gameUrl = (id) => `/api/games/${encodeURIComponent(id)}`;
  const api = {
    create: (body) => request("POST", "/api/games", body),
    get: (id) => request("GET", gameUrl(id)),
    intent: (id, body) => request("POST", `${gameUrl(id)}/intents`, body),
    botStep: (id) => request("POST", `${gameUrl(id)}/bot-step`),
    maps: () => request("GET", "/api/maps"),
    hallOfFame: () => request("GET", "/api/hall-of-fame"),
    joinHallOfFame: (id, body) => request("POST", `${gameUrl(id)}/hall-of-fame`, body),
  };

  function request(method, url, body) {
    return $.ajax({
      method,
      url,
      contentType: body ? "application/json" : undefined,
      data: body ? JSON.stringify(body) : undefined,
      dataType: "json",
    });
  }

  function errorText(xhr) {
    const detail = xhr.responseJSON && xhr.responseJSON.detail;
    if (xhr.status === 404) return T("ui.error.expired");
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length) return detail[0].msg;
    return xhr.status ? T("ui.error.server", { status: xhr.status }) : T("ui.error.offline");
  }

  // ------------------------------------------------------------------ helpers
  const esc = (text) => $("<div>").text(String(text)).html();
  const color = (player) => PLAYER_COLORS[player];
  /** Dark or light text, whichever reads better on a team colour (gold needs dark text). */
  const inkOn = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.5 ? "#14161b" : "#fff";
  };
  const teamBadge = (player, text) =>
    `<span class="badge" style="background:${color(player)}; color:${inkOn(color(player))}">${text}</span>`;
  const team = (player) => `--team:${color(player)}`;
  const key = (x, y) => `${x},${y}`;
  const pct = (value, max) => Math.max(0, Math.min(100, Math.round((100 * value) / max)));
  const playerName = (p) => (p.label ? TX(p.label) : p.name);
  const unitName = (u) => T(`unit.${u.type}`, {}, u.name);
  const effectName = (kind) => T(`effect.${kind}`, {}, kind);
  const capitalize = (text) => text.charAt(0).toUpperCase() + text.slice(1);
  const shortName = (player) => T("ui.player.short", { number: player + 1 });
  const spriteUrl = (type) => `url(/static/img/units/${type}.svg)`;
  const $tile = (x, y) => $(`#board .tile[data-x=${x}][data-y=${y}]`);
  const $unitEl = (id) => $(`#board .unit[data-unit=${id}]`);
  const urlGameId = () => new URLSearchParams(location.search).get("game");
  const variant = (x, y) => ((x * 7 + y * 13 + ((x * y) % 5)) % 3);  // which grass / mud texture a tile gets
  /** Redraw once a pixel sprite or sheet is ready (several may finish together: one redraw per frame). */
  const rerender = (() => {
    let queued = false;
    return () => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; if (state && !busy && !watchXhr) render(); });
    };
  })();

  /** A human-played side's Boss is drawn as a knight (the bot keeps the ogre). Only the picture changes. */
  const bossLook = (owner) => (state && state.players[owner] && !state.players[owner].bot ? "knight" : "boss");
  const look = (unit) => (unit.type === "boss" ? bossLook(unit.owner) : unit.type);

  /** A small sprite for cards and the tooltip: pixel art when ready, else the SVG mask, else the unit's letter. */
  function spriteHtml(unit, owner = unit.owner, extraClass = "") {
    const type = look(unit);
    if (!SPRITES.has(type)) return `<span class="letter px-font">${esc(unit.code)}</span>`;
    const url = Pixels.get(type, color(owner), rerender);
    const style = `--sprite:${spriteUrl(type)}; ${team(owner)}${url ? `; --px:url(${url})` : ""}`;
    return `<span class="sprite ${url ? "px-ready" : ""} ${extraClass}" style="${style}"></span>`;
  }

  function chipHtml(player, text, extraClass = "") {
    return `<span class="player-chip ${extraClass}" style="${team(player)}"><span class="dot"></span>${text}</span>`;
  }

  /** What is under the mouse: the tile, a unit on it, its move cost and attack preview. */
  function hovered() {
    if (!hover || !state) return null;
    const { x, y } = hover;
    const unit = state.units.find((u) => u.x === x && u.y === y);
    return {
      x,
      y,
      tile: state.board.tiles[y][x],
      unit,
      reach: state.reachable.find((r) => r.x === x && r.y === y),
      target: unit && state.targets.find((t) => t.unit_id === unit.id),
    };
  }

  function toast(text, kind = "danger") {
    const $t = $(`
      <div class="toast align-items-center text-bg-${kind} border-0" role="alert">
        <div class="d-flex">
          <div class="toast-body">${esc(text)}</div>
          <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
        </div>
      </div>`);
    $("#toasts").append($t);
    $t.on("hidden.bs.toast", () => $t.remove());
    new bootstrap.Toast($t[0], { delay: 2500 }).show();
    if (kind === "danger") Sound.play("error");
  }

  function setBusy(value) {
    busy = value;
    $("body").toggleClass("busy", value);
    $("#btn-start").prop("disabled", value);
  }

  // ------------------------------------------------------------------ start screen: hand-made map or random map
  /** The battlefield of a new game: one of the hand-made maps (GET /api/maps, beastborn/data/maps.json; the first
   * one is selected) with a small preview, or a random map from a seed (the seed field, as before). */
  const StartMaps = (() => {
    let maps = [];        // as the server sent them, in the file's order
    let loaded = false;   // the request finished (maps may still be empty if it failed)

    const selected = () => maps.find((m) => m.key === $("#map-select").val()) || maps[0] || null;
    /** True when the game should be played on a random map (chosen, or no hand-made map could be loaded). */
    const random = () => $("input[name=map-kind]:checked").val() === "random" || (loaded && !maps.length);

    function load() {
      return api.maps()
        .done((body) => { maps = body.maps || []; })
        .fail((xhr) => { maps = []; console.warn("maps unavailable", errorText(xhr)); })
        .always(() => { loaded = true; render(); });
    }

    /** One small square per tile (the board's own pixel textures), lighter the higher it is; a team dot = a Boss. */
    function previewHtml(map) {
      const starts = new Map(map.starts.map((s) => [key(s.x, s.y), s.player]));
      const tiles = map.board.tiles.map((row, y) => row.map((tile, x) => {
        const player = starts.get(key(x, y));
        const title = T(`terrain.${tile.terrain}`, {}, tile.terrain) +
          (tile.elevation ? ` · ${T("ui.tooltip.height", { level: tile.elevation })}` : "");
        const mark = player === undefined ? "" : `<i class="map-start" style="${team(player)}"></i>`;
        return `<span class="map-tile map-${esc(tile.terrain)} map-elev-${tile.elevation}" title="${esc(title)}">${mark}</span>`;
      }).join("")).join("");
      return `<div class="map-grid" style="--cols:${map.board.width}">${tiles}</div>`;
    }

    /** Draws the choice in the current language (again after a language change). */
    function render() {
      const $select = $("#map-select");
      const current = $select.val();
      $select.html(maps.map((m) => `<option value="${esc(m.key)}">${esc(TX(m.name))}</option>`).join(""));
      if (maps.some((m) => m.key === current)) $select.val(current);  // else the first map stays selected
      const none = loaded && !maps.length;
      $("#map-kind-map").prop("disabled", none);
      if (none) $("#map-kind-random").prop("checked", true);
      $("#maps-empty").toggleClass("d-none", !none);
      $("#map-panel").toggleClass("d-none", random());
      $("#random-panel").toggleClass("d-none", !random());
      const map = selected();
      $("#map-preview").html(map ? previewHtml(map) : "");
      $("#map-description").text(map ? TX(map.description) : "");
    }

    /** The part of the new-game request that picks the battlefield. */
    function choice() {
      const map = selected();
      if (random() || !map) {
        const seed = $("#seed").val();
        return { seed: seed === "" ? null : Number(seed) };
      }
      return { map: map.key };
    }

    return { load, render, choice };
  })();

  // ------------------------------------------------------------------ screens
  function showScreen(inGame) {
    $("#start-screen").toggleClass("d-none", inGame);
    $("body").toggleClass("on-start", !inGame);  // the start screen shows img/start_background.jpg
    if (!inGame) {  // the "New game" card flies in from the bottom (again each time the start screen opens)
      const card = $("#start-screen .card")[0];
      card.classList.remove("fly-in");
      void card.offsetWidth;  // restart the animation
      card.classList.add("fly-in");
    }
    $("#game-screen, #game-badge, #btn-copy-link").toggleClass("d-none", !inGame);
    Music.play(inGame ? "fight" : "intro");
    HallOfFame.idle();  // nobody touches the start screen for a while: the Hall of Fame shows up by itself
  }

  function showStart() {
    HallOfFame.hide();
    hideEnding();
    stopWatching();
    state = null;
    hover = null;
    facing.clear();
    lastActiveUnit = null;
    $("#tooltip").addClass("d-none");
    history.replaceState(null, "", "/");
    showScreen(false);
  }

  function setState(newState) {
    state = newState;
    rememberBosses();
    seenSeq = state.actions.seq;
    if (urlGameId() !== state.game_id) history.replaceState(null, "", `/?game=${state.game_id}`);
    $("#game-badge").text(state.game_id.slice(0, 8)).attr("title", T("ui.game_title", { id: state.game_id }));
    showScreen(true);
    render();
    if (state.message.error && state.message.text) toast(TX(state.message.text));
    if (state.active_unit !== lastActiveUnit) {
      lastActiveUnit = state.active_unit;
      if (state.human_turn && state.phase !== "game_over") Sound.play("select", 0.7);
    }
    if (state.phase === "game_over" && gameOverShown !== state.game_id) {
      gameOverShown = state.game_id;
      showGameOver();
    }
    if (state.players.some((p) => p.bot)) preloadEnding();
    if (state.watching) setTimeout(watchStep, WATCH_PAUSE_MS, generation);
  }

  // WatchState: the bot plays one unit turn per request, and the page shows each one
  function watchStep(gen) {
    if (gen !== generation || !state || !state.watching || watchXhr || watchFailed) return;
    const xhr = api.botStep(state.game_id);
    const release = () => { if (watchXhr === xhr) watchXhr = null; };  // never clear a newer game's request
    watchXhr = xhr;
    xhr
      .then((newState) => {
        if (gen !== generation) return null;  // a new game was started meanwhile
        return playActions(newSteps(newState)).then(() => newState);
      })
      .done((newState) => {
        release();
        if (newState && gen === generation) setState(newState);
      })
      .fail((failed) => {
        release();
        if (gen !== generation || failed.statusText === "abort") return;
        toast(errorText(failed));
        if (failed.status === 404) { showStart(); return; }
        watchFailed = true;  // the "Continue" button restarts the loop
        renderTurn();
      });
  }

  function stopWatching() {
    generation += 1;
    watchFailed = false;
    if (watchXhr) watchXhr.abort();
    watchXhr = null;
    $("#fx").empty();  // no bubble, arrow or number of the old game stays on screen
  }

  // ------------------------------------------------------------------ actions
  function startGame() {
    if (busy) return;
    Sound.play("blip");
    const vsBot = $("input[name=mode]:checked").val() === "pvb";
    stopWatching();
    facing.clear();
    lastActiveUnit = null;
    setBusy(true);
    api.create({
      ...StartMaps.choice(),  // { map } or { seed }
      bots: vsBot ? [BOT_SEAT] : [],
    })
      .done(setState)
      .fail((xhr) => toast(errorText(xhr)))
      .always(() => setBusy(false));
  }

  function loadGame(id) {
    stopWatching();
    setBusy(true);
    api.get(id)
      .done(setState)
      .fail((xhr) => {
        toast(errorText(xhr), "warning");
        showStart();
      })
      .always(() => setBusy(false));
  }

  function sendIntent(body) {
    if (busy || !state || state.watching) return;  // WatchState: only the bot plays
    setBusy(true);
    if (body.type === "end_turn") Sound.play("blip", 0.6);
    api.intent(state.game_id, body)
      .then((newState) => playActions(newSteps(newState)).then(() => newState))
      .done(setState)
      .fail((xhr) => {
        toast(errorText(xhr));
        if (xhr.status === 404) showStart();
      })
      .always(() => setBusy(false));
  }

  // ------------------------------------------------------------------ rendering
  function tileSize() {
    const byWidth = Math.floor(($("#board-wrap").width() - 8) / state.board.width);
    const byHeight = Math.floor((window.innerHeight - 160) / state.board.height);
    const fit = Math.min(MAX_TILE, byWidth, byHeight);
    return fit >= 2 * TILE_STEP ? Math.floor(fit / TILE_STEP) * TILE_STEP : Math.max(MIN_TILE, fit);
  }

  function render() {
    renderBoard();
    renderTurn();
    renderActive();
    renderLog();
    $("body").toggleClass("watching", state.watching);
    $("#btn-end-turn").prop("disabled", state.phase === "game_over" || !state.human_turn);
  }

  function renderBoard() {
    const { width, height, tiles } = state.board;
    const unitsAt = new Map(state.units.map((u) => [key(u.x, u.y), u]));
    const reach = new Map(state.reachable.map((r) => [key(r.x, r.y), r]));
    const targets = new Map(state.targets.map((t) => [t.unit_id, t]));

    const html = [];
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const tile = tiles[y][x];
        const unit = unitsAt.get(key(x, y));
        const r = reach.get(key(x, y));
        const classes = ["tile", `terrain-${tile.terrain}`, `elev-${tile.elevation}`, `v${variant(x, y)}`];
        if (r) classes.push("reachable");
        if (unit && unit.id === state.active_unit) classes.push("active-unit");
        const target = unit && targets.get(unit.id);
        if (target) classes.push(target.move ? "target-move" : "target");

        let inner = tile.elevation > 0 ? '<span class="cliff"></span>' : "";
        if (r) inner += `<span class="cost">${r.cost}</span>`;
        if (unit) inner += unitHtml(unit);
        if (target) inner += '<span class="reticle"></span>';
        html.push(`<div class="${classes.join(" ")}" data-x="${x}" data-y="${y}">${inner}</div>`);
      }
    }
    $("#board")
      .css({ "--cols": width, "--tile": `${tileSize()}px` })
      .html(html.join(""));
    $("#board-wrap").css("--tile", $("#board").css("--tile"));
    applyHover();
  }

  function facesLeft(u) {
    return facing.has(u.id) ? facing.get(u.id) : u.owner === 1;  // Player 2 starts bottom-right, looking left
  }

  function unitHtml(u) {
    const classes = ["unit"];
    if (u.boss) classes.push("boss");
    if (u.owner !== state.active_player) classes.push("inactive");
    if (facesLeft(u)) classes.push("face-left");
    const now = performance.now();
    const poseStyle = `--idle-delay:-${Math.round((now + u.id * 397) % IDLE_MS)}ms`;
    const type = look(u);
    if (type === "knight") classes.push("knight");
    const sheet = Pixels.sheet(type);
    let body;
    if (sheet) {
      const period = sheet.idle * 160;
      body = `<div class="body sheet" style="--sheet:url(${sheet.url}); --sheet-cols:${sheet.cols}; ` +
        `--n-idle:${sheet.idle}; --n-attack:${sheet.attack}; --n-hurt:${sheet.hurt}; ` +
        `--sheet-delay:-${Math.round((now + u.id * 211) % period)}ms"></div>`;
    } else if (SPRITES.has(type)) {
      const url = Pixels.get(type, color(u.owner), rerender);
      body = `<div class="body" style="${url ? `--px:url(${url})` : ""}"></div>`;
    } else {
      body = `<div class="body"><span class="letter">${esc(u.code)}</span></div>`;
    }
    const venom = u.effects.some((e) => e.kind === "venom") ? '<span class="badge-effect"></span>' : "";
    return `
      <div class="${classes.join(" ")}" data-unit="${u.id}" style="${team(u.owner)}">
        <div class="pedestal"></div>
        <div class="actor"><div class="pose" style="${poseStyle}">${body}</div></div>
        ${venom}
        <div class="bars">
          <div class="bar"><span style="width:${pct(u.hp, u.max_hp)}%"></span></div>
          <div class="bar en"><span style="width:${pct(u.energy, u.max_en)}%"></span></div>
        </div>
      </div>`;
  }

  function renderTurn() {
    const active = state.players[state.active_player];
    const unit = state.units.find((u) => u.id === state.active_unit);
    $("#turn-info").html(
      chipHtml(active.index, esc(playerName(active)), "active") +
      (unit ? ` <span class="ms-1">${esc(unitName(unit))}</span>` : "") +
      ` <span class="ms-1 text-secondary small round">${esc(T("ui.turn.round", { round: state.round }))}</span>` +
      ` <span class="badge text-bg-dark border ms-1" title="${esc(T("ui.turn.score_title", { player: playerName(active) }))}">` +
      `<i class="bi bi-trophy-fill text-warning"></i> ${state.score}</span>` +
      watchBadge()
    );
    $("#seed-info").text(
      state.map ? T("ui.turn.map", { map: state.map }) : state.seed === null ? "" : T("ui.turn.seed", { seed: state.seed })
    );
    $("#players").html(state.players.map((p) => chipHtml(
      p.index,
      (p.bot ? '<i class="bi bi-robot"></i> ' : "") +
        esc(p.eliminated ? T("ui.player.out", { player: playerName(p) }) : TN("ui.player.units", p.units, { player: playerName(p) })),
      p.eliminated ? "eliminated" : ""
    )).join(""));
    Sands.render();
  }

  // ------------------------------------------------------------------ the sands of time (games against the bot)
  /* A game against the bot lasts at most MAX_GAME_TURNS unit turns (state.time); a game of humans has no limit
   * (state.time is null). A small pixel hourglass and a wooden bar show the turns left: gold, amber when a quarter is
   * left, ember red (and a slow glow) near the end. When the sand runs out every Boss falls: the "Time's up" ending. */
  const Sands = (() => {
    // 11 x 13 pixels: T / D = the wooden caps, P = the posts, # = glass, o / u = top / bottom bulb, n = the neck
    const GLASS = [
      ".TTTTTTTTT.",
      "TDDDDDDDDDT",
      ".P#ooooo#P.",
      ".P#ooooo#P.",
      ".P.#ooo#.P.",
      ".P..#o#..P.",
      ".P..#n#..P.",
      ".P..#u#..P.",
      ".P.#uuu#.P.",
      ".P#uuuuu#P.",
      ".P#uuuuu#P.",
      "TDDDDDDDDDT",
      ".TTTTTTTTT.",
    ];
    const INK = { T: "#c08a4a", D: "#6e4524", P: "#8a5a2e", "#": "rgb(176 210 228 / 0.8)" };
    const LOW = 0.25;       // amber from a quarter of the time left
    const CRITICAL = 0.08;  // ember red for the last 8% (16 of 200 unit turns: about two rounds)
    const cells = (kind) => {
      const found = [];
      GLASS.forEach((row, y) => [...row].forEach((c, x) => { if (c === kind) found.push([x, y]); }));
      return found;
    };
    // Sand lies at the bottom of each bulb. The top one drains from its middle (a funnel), the bottom one piles up
    // from its middle (a mound), so both are filled bottom row first; in a half-filled row: sides / middle first.
    const middle = (GLASS[0].length - 1) / 2;
    const TOP = cells("o").sort((a, b) => b[1] - a[1] || Math.abs(b[0] - middle) - Math.abs(a[0] - middle));
    const BOTTOM = cells("u").sort((a, b) => b[1] - a[1] || Math.abs(a[0] - middle) - Math.abs(b[0] - middle));
    const NECK = cells("n");

    /** The hourglass as an SVG: ``fraction`` of the sand still on top; ``running`` = a grain falls through. */
    function svg(fraction, running, scale = 2) {
      const top = Math.round(Math.max(0, Math.min(1, fraction)) * TOP.length);
      const sand = new Set([...TOP.slice(0, top), ...BOTTOM.slice(0, BOTTOM.length - top)].map(([x, y]) => key(x, y)));
      const rects = [];
      GLASS.forEach((row, y) => [...row].forEach((c, x) => {
        let fill = INK[c];
        let cls = "";
        if (c === "o" || c === "u") fill = sand.has(key(x, y)) ? "var(--sand)" : "var(--glass-empty)";
        if (c === "n") [fill, cls] = running ? ["var(--sand)", "grain"] : ["var(--glass-empty)", ""];
        if (fill) rects.push(`<rect x="${x}" y="${y}" width="1" height="1" fill="${fill}"${cls ? ` class="${cls}"` : ""}/>`);
      }));
      // the grain under the neck, when the bottom bulb is not full up to it yet
      if (running && NECK.length && !sand.has(key(NECK[0][0], NECK[0][1] + 1))) {
        rects.push(`<rect x="${NECK[0][0]}" y="${NECK[0][1] + 1}" width="1" height="1" fill="var(--sand)" class="grain late"/>`);
      }
      const [w, h] = [GLASS[0].length, GLASS.length];
      return `<svg viewBox="0 0 ${w} ${h}" width="${w * scale}" height="${h * scale}" shape-rendering="crispEdges" ` +
        `aria-hidden="true">${rects.join("")}</svg>`;
    }

    let shownLeft = null;  // the count shown last: a change gives the number a little bump

    function render() {
      const time = state && state.time;
      const $sands = $("#sands");
      if (!time) { $sands.addClass("d-none"); shownLeft = null; return; }
      const fraction = time.max_turns ? time.left / time.max_turns : 0;
      const level = time.out ? "out" : fraction <= CRITICAL ? "critical" : fraction <= LOW ? "low" : "full";
      const running = !time.out && state.phase !== "game_over";
      const title = time.out ? T("ui.time.out") : T("ui.time.title", { left: time.left, max: time.max_turns });
      $sands.removeClass("d-none full low critical out").addClass(level).attr({ title, "aria-label": title });
      $sands.find(".sands-glass").html(svg(fraction, running));
      $sands.find(".sands-fill").css("width", `${(100 * fraction).toFixed(1)}%`);
      const $count = $sands.find(".sands-count");
      $count.html(`${time.left}<small>/${time.max_turns}</small>`);
      if (shownLeft !== null && shownLeft !== time.left && !REDUCED_MOTION) {
        $count.removeClass("tick");
        void $count[0].offsetWidth;  // play the bump again
        $count.addClass("tick");
      }
      shownLeft = time.left;
    }

    return { svg, render };
  })();

  function watchBadge() {
    if (!state.watching) return "";
    if (watchFailed) {
      return ` <button id="btn-watch-continue" class="btn btn-sm btn-warning py-0 ms-1">` +
        `<i class="bi bi-play-circle"></i> ${esc(T("ui.turn.continue"))}</button>`;
    }
    return ` <span class="badge text-bg-info ms-1 bot-thinking"><i class="bi bi-robot"></i> ${esc(T("ui.turn.thinking"))} ` +
      `<span class="spinner-border" role="status" aria-hidden="true"></span></span>`;
  }

  function statRow(icon, barClass, value, max, extra = "") {
    return `
        <div class="d-flex align-items-center gap-2 small">
          <i class="bi ${icon}"></i>
          <div class="progress flex-grow-1 stat-bar"><div class="progress-bar ${barClass}" style="width:${pct(value, max)}%"></div></div>
          <span class="text-nowrap num">${value}/${max}${extra}</span>
        </div>`;
  }

  function unitCard(u) {
    const def = u.current_def !== u.def
      ? `<span class="num">${u.current_def}</span> <span class="text-secondary">${esc(T("ui.unit.def_terrain", { base: u.def }))}</span>`
      : `<span class="num">${u.def}</span>`;
    const effects = u.effects.map((e) => `<span class="badge text-bg-success">` +
      `${esc(T("ui.unit.effect", { effect: effectName(e.kind), magnitude: e.magnitude, turns: e.turns }))}</span>`).join(" ");
    const onHit = u.on_hit.map((k) => `<span class="badge text-bg-dark border">${esc(T("ui.unit.on_hit", { effect: effectName(k) }))}</span>`).join(" ");
    return `
      <div class="unit-card">
        <div class="d-flex align-items-center gap-2 mb-1">
          ${spriteHtml(u)}
          <strong>${esc(unitName(u))}</strong>
          ${teamBadge(u.owner, esc(shortName(u.owner)))}
          ${u.boss ? `<span class="badge text-bg-warning">${esc(T("ui.unit.boss"))}</span>` : ""}
        </div>
        <div class="mb-1">
          ${statRow("bi-heart-fill text-danger", "bg-success", u.hp, u.max_hp)}
          ${statRow("bi-lightning-charge-fill text-info", "bg-info", u.energy, u.max_en, ` <span class="text-secondary">+${u.reg_en}</span>`)}
        </div>
        <div class="stats small">
          <span>${esc(T("ui.unit.atk"))} <strong class="num">${u.atk}</strong></span>
          <span>${esc(T("ui.unit.def"))} ${def}</span>
          <span>${esc(T("ui.unit.range"))} <span class="num">${u.range}</span>${u.range > 1 ? ` <i class="bi bi-bullseye" title="${esc(T("ui.unit.ranged_title"))}"></i>` : ""}</span>
          <span>${TH("ui.unit.attack_cost", { cost: `<span class="num">${u.en_atk}</span>` })}</span>
          ${u.move_penalty ? `<span class="text-warning">${esc(T("ui.unit.slow", { penalty: u.move_penalty }))}</span>` : ""}
        </div>
        <div class="mt-1">${effects} ${onHit}</div>
      </div>`;
  }

  function renderActive() {
    const u = state.units.find((unit) => unit.id === state.active_unit);
    if (!u) {
      $("#active-info").html(`<span class="text-secondary">${esc(T("ui.active.game_over"))}</span>`);
      return;
    }
    if (state.watching) {
      $("#active-info").html(unitCard(u) + '<div class="small text-secondary mt-1"><i class="bi bi-eye"></i> ' + esc(T("ui.active.watching")) + '</div>');
      return;
    }
    const moves = state.reachable.length;
    const inRange = state.targets.filter((t) => !t.move).length;
    const afterMove = state.targets.length - inRange;
    const summary = [TN("ui.active.reachable", moves), TN("ui.active.targets", inRange)];
    if (afterMove) summary.push(T("ui.active.after_move", { count: afterMove }));
    $("#active-info").html(unitCard(u) + `<div class="small text-secondary mt-1">${esc(summary.join(" · "))}</div>`);
  }

  function renderLog() {
    const $log = $("#log");
    $log.html(state.log.map((entry) => {
      const turn = entry.key === "log.round";
      const line = TX(entry);
      return `<li class="list-group-item ${turn ? "turn-line" : ""}">${esc(turn ? line.replace(/-/g, "").trim() : line)}</li>`;
    }).join(""));
    $log.scrollTop($log[0].scrollHeight);
  }

  // ------------------------------------------------------------------ hover: telegraphing + floating tooltip
  /** Hover effects without a full re-render: path, attack-from tile, damage popup, tooltip. */
  function applyHover() {
    $("#board .on-path").removeClass("on-path");
    $("#board .attack-from").removeClass("attack-from");
    $("#board .hovered").removeClass("hovered");
    $("#board .dmg-pop").remove();
    const h = hovered();
    if (!h) { $("#tooltip").addClass("d-none"); return; }

    const $hovered = $tile(h.x, h.y).addClass("hovered");
    if (!state.watching) {
      if (h.reach) h.reach.path.slice(1).forEach(([x, y]) => $tile(x, y).addClass("on-path"));
      if (h.target && h.target.move) {
        const m = h.target.move;
        m.path.slice(1).forEach(([x, y]) => $tile(x, y).addClass("on-path"));
        $tile(m.x, m.y).addClass("attack-from");
      }
      if (h.target) {
        const lethal = h.target.damage >= h.unit.hp;
        $hovered.append(`<span class="dmg-pop ${lethal ? "lethal" : ""}">-${h.target.damage}${lethal ? ` ${esc(T("ui.ko"))}` : ""}</span>`);
      }
    }
    showTooltip(h, $hovered);
  }

  function showTooltip(h, $hovered) {
    const elevation = h.tile.elevation ? ` · ${T("ui.tooltip.height", { level: h.tile.elevation })}` : "";
    const en = (cost) => `<span class="tt-num tt-en">${esc(T("ui.fx.en", { n: cost }))}</span>`;
    let html = `<div class="tt-head tt-row"><span class="tt-swatch ${esc(h.tile.terrain)}"></span>` +
      `${esc(T(`terrain.${h.tile.terrain}`, {}, h.tile.terrain) + elevation)}</div>`;
    if (h.tile.terrain === "mud") html += `<div class="text-secondary small">${esc(T("ui.tooltip.mud"))}</div>`;
    if (h.reach && !state.watching) html += `<div>${TH("ui.tooltip.move", { cost: en(h.reach.cost) })}</div>`;
    if (h.unit) {
      html += `<div class="tt-row mt-1">${spriteHtml(h.unit)}<span class="tt-title">${esc(unitName(h.unit))}</span>` +
        `${teamBadge(h.unit.owner, esc(shortName(h.unit.owner)))}</div>` +
        `<div>${TH("ui.tooltip.unit_stats", {
          hp: `<span class="tt-num text-danger">${h.unit.hp}/${h.unit.max_hp}</span>`,
          en: `<span class="tt-num tt-en">${h.unit.energy}/${h.unit.max_en}</span>`,
        })}` +
        (h.unit.effects.some((e) => e.kind === "venom") ? ` · <span class="text-success">${esc(T("ui.tooltip.poisoned"))}</span>` : "") +
        "</div>";
    }
    if (h.target && !state.watching) {
      const t = h.target;
      const hpAfter = Math.max(0, h.unit.hp - t.damage);
      if (t.move) html += `<div>${TH("ui.tooltip.move_then_attack", { cost: en(t.move.cost) })}</div>`;
      html += `<div class="tt-hit"><i class="bi bi-crosshair"></i> ` +
        TH("ui.tooltip.hit", { damage: `<span class="tt-num">-${t.damage}</span>`, hp: `<span class="tt-num">${hpAfter}</span>` }) +
        `${hpAfter === 0 ? ` <strong>${esc(T("ui.ko"))}</strong>` : ""}</div>` +
        `<div class="tt-formula">${esc(TX(t.formula))}</div>`;
    }
    const $tt = $("#tooltip").html(html).removeClass("d-none");
    const wrap = $("#board-wrap")[0], tile = $hovered[0];
    if (!wrap || !tile) return;
    const w = wrap.getBoundingClientRect(), r = tile.getBoundingClientRect();
    const left = r.left - w.left + wrap.scrollLeft, top = r.top - w.top + wrap.scrollTop;
    const ttW = $tt.outerWidth(), ttH = $tt.outerHeight(), gap = 8;
    let x = left + r.width + gap;                                         // right of the tile...
    if (x + ttW > wrap.scrollWidth - 2) x = left - ttW - gap;             // ...or left of it
    x = Math.max(2, x);
    const y = Math.max(2, Math.min(top + r.height / 2 - ttH / 2, wrap.scrollHeight - ttH - 2));
    $tt.css({ left: `${Math.round(x)}px`, top: `${Math.round(y)}px` });
  }

  function setHover(value) {
    hover = value;
    applyHover();
  }

  // ------------------------------------------------------------------ animations
  const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const ARROW_SVG = `
    <svg viewBox="0 0 64 16" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <path d="M2 3 H8 L13 8 L8 13 H2 L7 8 Z" fill="currentColor"/>
      <rect x="8" y="7" width="44" height="2" fill="#e9d8a6"/>
      <path d="M64 8 L52 2 V6 H50 V10 H52 V14 Z" fill="#d9dee3" stroke="#0d0f13" stroke-width="1"/>
    </svg>`;

  const newSteps = (s) => s.actions.steps.filter((a) => a.seq > seenSeq);
  const MAX_WALK_MS = 600; // a long walk steps faster, so the board is not blocked for long
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const speed = (ms) => (REDUCED_MOTION ? Math.min(ms, 120) : ms);
  const unitAt = ([x, y]) => $tile(x, y).children(".unit");
  const at = (p, dx = 0, dy = 0) => `translate(${p.x + dx}px, ${p.y + dy}px) translate(-50%, -50%)`;

  function run(el, keyframes, options) {
    if (!el || !el.animate) return wait(options.duration || 0);
    return el.animate(keyframes, options).finished.catch(() => {});
  }

  /** Runs an animation on an #fx element and removes the element afterwards. */
  const runOnce = ($el, keyframes, options) => run($el[0], keyframes, options).then(() => $el.remove());

  // CSS animations that end each state: the one-frame pose, or a sprite sheet's row
  const POSE_ENDS = {
    "anim-attack": ["pose-attack", "sheet-attack"],
    "anim-hurt": ["pose-hurt", "sheet-hurt"],
    "anim-die": ["pose-die"],
    "anim-cheer": ["pose-cheer"],
    "anim-fall": ["pose-fall"],
  };
  const POSE_STAYS = new Set(["anim-die", "anim-fall"]);  // the unit stays in the last frame

  /** Plays a CSS state animation (anim-attack / anim-hurt / anim-die) on a unit; resolves on animationend. */
  function pose($unit, name, fallbackMs) {
    if (!$unit || !$unit.length) return Promise.resolve();
    const el = $unit[0];
    el.classList.remove("anim-attack", "anim-hurt");
    void el.offsetWidth;  // restart the animation if the class was already there
    return new Promise((resolve) => {
      let timer = null;
      const done = () => {
        clearTimeout(timer);
        el.removeEventListener("animationend", onEnd);
        if (!POSE_STAYS.has(name)) el.classList.remove(name);  // back to idle
        resolve();
      };
      const onEnd = (e) => { if (POSE_ENDS[name].includes(e.animationName)) done(); };
      timer = setTimeout(done, fallbackMs + 80);  // no animationend (hidden tab, reduced motion)
      el.addEventListener("animationend", onEnd);
      el.classList.add(name);
    });
  }

  function face($unit, id, dx) {
    if (!dx || !$unit.length) return;
    facing.set(id, dx < 0);
    $unit.toggleClass("face-left", dx < 0);
  }

  /** Centre of a board tile in #fx coordinates (the overlay inside #board-wrap). */
  function tileCenter([x, y]) {
    const wrap = $("#board-wrap")[0];
    const tile = $tile(x, y)[0];
    if (!tile) return null;
    const w = wrap.getBoundingClientRect(), r = tile.getBoundingClientRect();
    return {
      x: r.left - w.left + wrap.scrollLeft + r.width / 2,
      y: r.top - w.top + wrap.scrollTop + r.height / 2,
      size: r.width,
    };
  }

  /** World-space combat text over a tile: rises in pixel steps and fades. */
  function floatText(pos, text, kind, delay = 0) {
    const c = tileCenter(pos);
    if (!c) return;
    const $t = $(`<div class="fx-text ${kind}">${esc(text)}</div>`).appendTo("#fx");
    const rise = Math.min(c.size * 0.9, Math.max(0, c.y - 10));
    runOnce($t, [
      { transform: at(c, 0, -c.size * 0.15), opacity: 0 },
      { transform: at(c, 0, -c.size * 0.15 - rise * 0.35), opacity: 1, offset: 0.15 },
      { transform: at(c, 0, -c.size * 0.15 - rise * 0.75), opacity: 1, offset: 0.7 },
      { transform: at(c, 0, -c.size * 0.15 - rise), opacity: 0 },
    ], { duration: REDUCED_MOTION ? 800 : 1200, delay, easing: "steps(12, end)", fill: "both" });
  }

  /** Plays the new steps one after another. Never rejects: a failed animation must not block the game. */
  async function playActions(steps) {
    if (!steps.length || !state) return;
    $("#board .dmg-pop").remove();
    $("#tooltip").addClass("d-none");
    for (const a of steps) {
      try {
        if (a.kind === "move") await walk(a);
        else if (a.kind === "say") await speak(a);
        else if (a.kind === "tick") await tick(a);
        else await (a.ranged ? shoot(a) : strike(a));
      } catch (err) {
        console.warn("animation skipped", err);
      }
    }
  }

  /** Move: the unit walks its path on the old board, with footsteps, then stands on the last tile. */
  async function walk(a) {
    const path = a.path;
    if (path.length < 2) return;
    const first = path[0], last = path[path.length - 1];
    const start = tileCenter(first);
    const $from = $tile(first[0], first[1]);
    const $unit = $from.children(".unit");
    if (!start || !$unit.length) return;
    face($unit, a.unit_id, last[0] - first[0]);
    const frames = path.map((p, i) => {
      const c = tileCenter(p) || start;
      return { transform: `translate(${c.x - start.x}px, ${c.y - start.y}px)`, offset: i / (path.length - 1) };
    });
    $from.css("z-index", 7); // above the tiles it walks over
    const duration = speed(Math.min(150 * (path.length - 1), MAX_WALK_MS));
    const stepMs = duration / (path.length - 1);
    for (let i = 1; i < path.length; i++) setTimeout(() => Sound.play("step", 0.8), stepMs * (i - 0.5));
    await run($unit[0], frames, { duration, easing: "linear" });
    $from.css("z-index", "");
    $unit.appendTo($tile(last[0], last[1])); // shoot / strike find the attacker on its new tile
    if (a.cost) floatText(last, T("ui.fx.en", { n: a.cost }), "en");
  }

  /** Ranged: the shooter draws, an arrow flies along an arc and sticks in the target. */
  async function shoot(a) {
    const from = tileCenter(a.from), to = tileCenter(a.to);
    if (!from || !to) return;
    const $attacker = unitAt(a.from);
    face($attacker, a.attacker_id, a.to[0] - a.from[0]);
    if (a.energy) floatText(a.from, `-${a.energy} EN`, "en");
    await pose($attacker, "anim-attack", 320);
    Sound.play("bow");

    const dx = to.x - from.x, dy = to.y - from.y;
    const length = Math.hypot(dx, dy);
    const lift = Math.min(length * 0.3, from.size * 1.3); // arc height: lob over the tiles in between
    const frames = [];
    for (let i = 0, steps = 24; i <= steps; i++) {
      const t = i / steps;
      const x = from.x + dx * t, y = from.y + dy * t - lift * 4 * t * (1 - t);
      const angle = (Math.atan2(dy - lift * 4 * (1 - 2 * t), dx) * 180) / Math.PI;
      frames.push({ transform: `${at({ x, y })} rotate(${angle}deg)`, offset: t });
    }
    const $arrow = $(`<div class="fx-arrow" style="${team(a.owner)}; width:${Math.round(from.size * 0.85)}px">${ARROW_SVG}</div>`)
      .appendTo("#fx");
    await run($arrow[0], frames, { duration: speed(240 + length * 1.6), easing: "cubic-bezier(.3,.1,.7,1)", fill: "forwards" });
    runOnce($arrow, [{ opacity: 1 }, { opacity: 0 }], { duration: 320, delay: 120, fill: "forwards" });
    await impact(a, to);
  }

  /** Melee: the attacker winds up and lunges at the target and back. */
  async function strike(a) {
    const from = tileCenter(a.from), to = tileCenter(a.to);
    if (!from || !to) return;
    const $attacker = unitAt(a.from);
    face($attacker, a.attacker_id, a.to[0] - a.from[0]);
    if (a.energy) floatText(a.from, `-${a.energy} EN`, "en");
    const dx = (to.x - from.x) * 0.45, dy = (to.y - from.y) * 0.45;
    const actor = $attacker.find(".actor")[0];
    $attacker.closest(".tile").css("z-index", 6);
    pose($attacker, "anim-attack", 320);
    Sound.play("swing");
    const lunge = run(actor, [
      { transform: "translate(0, 0)" },
      { transform: `translate(${dx}px, ${dy}px)`, offset: 0.45 },
      { transform: "translate(0, 0)" },
    ], { duration: speed(300), easing: "steps(6, end)" });
    await wait(speed(135));
    await Promise.all([lunge, impact(a, to)]);
    $attacker.closest(".tile").css("z-index", "");
  }

  /** Burst, hurt (or death) of the target, and the floating damage number. */
  async function impact(a, to) {
    const $burst = $('<div class="fx-burst"></div>').css({ width: to.size * 0.8, height: to.size * 0.8 }).appendTo("#fx");
    runOnce($burst, [
      { transform: `${at(to)} scale(0.3) rotate(0deg)`, opacity: 1 },
      { transform: `${at(to)} scale(1.1) rotate(45deg)`, opacity: 0 },
    ], { duration: speed(320), easing: "steps(5, end)", fill: "forwards" });

    Sound.play(a.damage > 0 ? "hit" : "blip");
    if (a.damage > 0) floatText(a.to, T("ui.fx.hp", { n: a.damage }), `hp ${a.damage >= 8 ? "big" : ""}`);
    else floatText(a.to, "0", "zero");
    const $target = unitAt(a.to);
    if (a.killed) {
      floatText(a.to, T("ui.fx.ko"), "ko", 250);
      Sound.play("die");
      await pose($target, "anim-die", 700);
    } else {
      setTimeout(() => Sound.play("hurt", 0.6), 60);
      await pose($target, "anim-hurt", 360);
      await wait(speed(120));
    }
  }

  /** A status effect ticks at the start of a unit's turn (Venom): hurt, green number, a bubbly sound. */
  async function tick(a) {
    const $unit = $unitEl(a.unit_id).length ? $unitEl(a.unit_id) : unitAt(a.at);
    Sound.play(a.effect === "venom" ? "venom" : "hurt");
    floatText(a.at, T("ui.fx.effect", { n: a.amount, effect: capitalize(effectName(a.effect)) }), a.effect === "venom" ? "venom" : "hp");
    if (a.killed) {
      Sound.play("die");
      await pose($unit, "anim-die", 700);
    } else {
      await pose($unit, "anim-hurt", 360);
      await wait(speed(200));
    }
  }

  /** The bot's line in a bubble above its Boss (only the Boss speaks); it stays a moment after the board is
   *  redrawn: long enough for small kids to read it. */
  async function speak(a) {
    $("#fx .fx-speech").remove();  // one bubble at a time: the Boss says one thing after another
    const tile = $(`#board .unit[data-unit=${a.unit_id}]`).closest(".tile")[0];
    if (!tile) return;
    const c = tileCenter([Number(tile.dataset.x), Number(tile.dataset.y)]);
    if (!c) return;
    const $bubble = $(`<div class="fx-speech" style="${team(a.player)}">${esc(TX(a.text))}</div>`).appendTo("#fx");
    const lift = c.size * 0.55 + $bubble.outerHeight() / 2 + 10;
    // keep the bubble inside the board horizontally
    const half = $bubble.outerWidth() / 2, maxX = $("#board-wrap")[0].scrollWidth;
    const x = Math.max(half + 2, Math.min(maxX - half - 2, c.x));
    const y = Math.max($bubble.outerHeight() / 2 + 2, c.y - lift);
    const pos = { x, y };
    Sound.play("select", 0.4);
    runOnce($bubble, [
      { transform: `${at(pos, 0, 8)} scale(0.85)`, opacity: 0 },
      { transform: at(pos), opacity: 1, offset: 0.08 },
      { transform: at(pos), opacity: 1, offset: 0.85 },
      { transform: at(pos, 0, -6), opacity: 0 },
    ], { duration: REDUCED_MOTION ? 3200 : 3800, easing: "steps(38, end)", fill: "forwards" });
    await wait(1900);  // time to read it before the next bot turn starts
  }

  // ------------------------------------------------------------------ the end of a game against the bot
  /* Where each player's Boss last stood (this game): a Boss that fell (killed, or the sand ran out) is off the
   * board in the last state, so the finale draws it there again to fall over. */
  const lastBoss = new Map();
  let lastBossGame = null;

  function rememberBosses() {
    if (lastBossGame !== state.game_id) { lastBoss.clear(); lastBossGame = state.game_id; }
    state.units.filter((u) => u.boss).forEach((u) => lastBoss.set(u.owner, u));
  }

  /** Before the big ending of a game against the bot (about 2.5 s, never more than 3): the human's Boss hops three
   *  times for joy with a happy boing and a fanfare (won), or cries out and falls over (lost: killed or out of time). */
  async function finale(kind) {
    const human = state.players.find((p) => !p.bot);
    await wait(300);  // a look at the last move first
    if (!human) return;
    if (kind === "win") {
      const boss = state.units.find((u) => u.boss && u.owner === human.index);
      const $unit = boss ? $unitEl(boss.id) : $();
      if (!$unit.length) return;
      $unit.closest(".tile").css("z-index", 7);  // jumps above the tiles around it
      [0, 450, 900].forEach((ms, i) => setTimeout(() => Sound.play("hop", 0.8, [1, 1.26, 1.5][i]), ms));
      setTimeout(() => Sound.play("yay"), 1350);
      await pose($unit, "anim-cheer", 1350);
      await wait(800);
      return;
    }
    const boss = lastBoss.get(human.index);
    const $where = boss ? $tile(boss.x, boss.y) : $();
    if (!$where.length) return;
    $where.children(".unit").remove();  // an empty tile: it fell there (or the sand took it)
    const $ghost = $(unitHtml({ ...boss, effects: [] })).addClass("fallen").appendTo($where);
    Sound.play("cry");
    setTimeout(() => Sound.play("thud", 0.8), 1050);
    await pose($ghost, "anim-fall", 1300);
    await wait(700);
  }

  const ENDING_PICTURES = ["/static/img/win_game.jpg", "/static/img/lost_game.jpg"];
  let endingPreloaded = false;
  let endingShown = false;

  /** The pictures are big: load them while the game is played, so the ending appears at once. */
  function preloadEnding() {
    if (endingPreloaded) return;
    endingPreloaded = true;
    ENDING_PICTURES.forEach((url) => { new Image().src = url; });
  }

  /** Full screen: win = epic (flash, zoom, golden rays and sparks), lost = dramatic (out of black, shake, ash).
   *  ``timeOut``: lost because the sand ran out: an empty hourglass over the title, and golden sand falls, not ash. */
  function showEnding(kind, timeOut = false, hofGame = null) {
    const $ending = $("#ending");
    HallOfFame.hideAsk();
    const text = timeOut ? "time" : kind;
    $("#ending-title").text(T(`ui.end.${text}_title`));
    $("#ending-sub").text(T(`ui.end.${text}_text`));
    $("#ending-hourglass").html(timeOut ? Sands.svg(0, false, 8) : "");
    $("#ending-rounds").text(TN("ui.over.rounds", state.round));
    const $fx = $ending.find(".ending-fx").empty();
    const count = kind === "win" ? 46 : 60;
    for (let i = 0; i < count; i++) {
      const style = [
        `left:${(Math.random() * 100).toFixed(1)}%`,
        `--s:${2 + Math.round(Math.random() * (kind === "win" ? 6 : 4))}px`,
        `--d:${(kind === "win" ? 4 : 7) + Math.random() * 6}s`,
        `--delay:${(kind === "win" ? 1 : 2) + Math.random() * 6}s`,
        `--drift:${Math.round((Math.random() - 0.5) * 120)}px`,
      ].join(";");
      const cls = kind === "win" ? "spark" : timeOut ? "ash sand" : `ash${Math.random() < 0.25 ? " ember" : ""}`;
      $fx.append(`<span class="${cls}" style="${style}"></span>`);
    }
    $ending.removeClass("d-none win lost time play").addClass(kind).toggleClass("time", timeOut);
    void $ending[0].offsetWidth;  // start the animations from the beginning
    $ending.addClass("play");
    endingShown = true;
    Music.play(kind === "win" ? "won" : "lost");
    setTimeout(() => {
      if (!endingShown) return;
      if (hofGame) HallOfFame.ask(hofGame);  // the hero writes a name (the Close button skips it)
      else $("#btn-ending-close").trigger("focus");
    }, kind === "win" ? 2800 : 4800);
  }

  function hideEnding() {
    if (!endingShown) return;
    endingShown = false;
    $("#ending").addClass("d-none").removeClass("play win lost time").find(".ending-fx").empty();
    HallOfFame.hideAsk();
  }

  function showGameOver() {
    const winner = state.winner;
    const bot = state.players.find((p) => p.bot);
    const timeOut = Boolean(state.time && state.time.out);  // the sand ran out: every Boss fell, you have lost
    if (bot && (winner !== null || timeOut)) {  // against the bot: the big ending instead of the small window
      const kind = timeOut || winner === bot.index ? "lost" : "win";
      const gen = generation;
      // the Hall of Fame: only a win against the bot on a hand-made map (a battlefield), not on a random one
      const hofGame = kind === "win" && state.map ? state.game_id : null;
      finale(kind)
        .catch((err) => console.warn("finale skipped", err))  // the ending must come anyway
        .then(() => { if (gen === generation && state) showEnding(kind, timeOut, hofGame); });
      return;
    }
    $("#winner-text").text(timeOut ? T("ui.end.time_title")
      : winner === null ? T("ui.over.draw") : T("ui.over.wins", { player: playerName(state.players[winner]) }));
    const $sprite = $("#winner-sprite").toggleClass("d-none", winner === null).removeClass("px-ready");
    if (winner !== null) {
      const boss = bossLook(winner);
      $sprite.attr({ style: `--sprite:${spriteUrl(boss)}; ${team(winner)}`, "data-px": boss, "data-team": winner });
      $sprite[0].removeAttribute("data-color");
      Pixels.hydrate($sprite[0]);
    }
    $("#winner-subtext").text(TN("ui.over.rounds", state.round));
    const botWon = winner !== null && state.players[winner].bot;
    Sound.play(botWon ? "lose" : "win");
    gameOverModal.show();
  }


  // ------------------------------------------------------------------ Hall of Fame
  /** The heroes who beat the bot on a battlefield, most points first (GET /api/hall-of-fame; the server keeps them in
   *  ~/.beastborn/hof.json). Shown full screen over img/hof.jpg:
   *  - after a win: the hero writes a name (remembered in this browser for next time) and sees the new record,
   *  - from the start screen's button,
   *  - by itself when nobody touches the start screen for IDLE_MS; and back to the start screen when nobody touches
   *    the Hall of Fame for IDLE_MS. Close = the start screen. */
  const HallOfFame = (() => {
    const IDLE_MS = 15000;
    const NAME_KEY = "beastborn.hof.name";
    const PICTURE = "/static/img/hof.jpg";
    const MEDALS = ["🥇", "🥈", "🥉"];
    let shown = false;
    let entries = null;    // as the server sent them (null = loading, false = failed)
    let mine = -1;         // place of the record just saved (highlighted)
    let idleTimer = null;
    let askGame = null;    // game id whose winner is writing a name
    let saving = false;

    const $hof = () => $("#hof");
    /** The start screen is showing and nothing covers it (no game, ending, window or open menu). */
    const onStartScreen = () => !state && !endingShown && !$("#start-screen").hasClass("d-none") &&
      !$(".modal.show").length && !$(".dropdown-menu.show").length;
    const mapName = (e) => (e.map_key ? T(`map.${e.map_key}.name`, {}, e.map) : e.map);
    const dateText = (e) => String(e.date).replace(/-/g, ".");

    function rowHtml(e, index) {
      const place = index < MEDALS.length
        ? `<span class="hof-place hof-medal" aria-label="${index + 1}">${MEDALS[index]}</span>`
        : `<span class="hof-place">${index + 1}</span>`;
      const you = index === mine ? `<span class="hof-you">${esc(T("ui.hof.you"))}</span>` : "";
      const classes = ["hof-row", index < 3 ? `top-${index + 1}` : "", index === mine ? "mine" : ""].join(" ");
      const delay = Math.min(index, 12) * 0.05;  // the rows come in one after another
      return `<li class="${classes}" style="animation-delay:${delay}s">${place}
        <div><div class="hof-name">${esc(e.name)}${you}</div>
          <div class="hof-details"><span><i class="bi bi-map-fill"></i>${esc(mapName(e))}</span> · <span><i class="bi bi-calendar-event"></i>${esc(dateText(e))}</span></div></div>
        <div class="hof-points"><i class="bi bi-trophy-fill"></i> ${esc(e.points)}<small>${esc(T("ui.hof.points"))}</small></div></li>`;
    }

    /** Draws the list in the current language (again after a language change). */
    function render() {
      const $list = $("#hof-list");
      if (entries === null) $list.html(`<li class="hof-message">${esc(T("ui.hof.loading"))}</li>`);
      else if (entries === false) $list.html(`<li class="hof-message">${esc(T("ui.hof.error"))}</li>`);
      else if (!entries.length) $list.html(`<li class="hof-message">${esc(T("ui.hof.empty"))}</li>`);
      else $list.html(entries.map(rowHtml).join(""));
    }

    /** Opens it; ``list``/``place``: just saved (no need to ask the server again), the hero's row is highlighted. */
    function show(list = null, place = -1) {
      entries = list;
      mine = list ? place : -1;
      shown = true;
      $hof().removeClass("d-none");
      $("#hof-list").scrollTop(0);
      render();
      if (list) {
        const $mine = $("#hof-list .hof-row.mine");
        if ($mine.length) setTimeout(() => $mine[0].scrollIntoView({ block: "center", behavior: "smooth" }), 450);
      } else {
        api.hallOfFame()
          .done((body) => { if (shown && entries === null) { entries = body.entries || []; render(); } })
          .fail((xhr) => {
            console.warn("hall of fame unavailable", errorText(xhr));
            if (shown && entries === null) { entries = false; render(); }
          });
      }
      $("#btn-hof-close").trigger("focus");
      idle();
    }

    function hide() {
      if (!shown) return;
      shown = false;
      $hof().addClass("d-none");
      idle();
    }

    /** The Close button (or Escape, or nobody touched it for IDLE_MS): back to the start screen. */
    function close() {
      const inGame = Boolean(state) || endingShown;
      hide();
      if (inGame) showStart();
    }

    /** (Re)starts the idle clock: shown -> close it; start screen -> show it. Anything else: no clock. */
    function idle() {
      clearTimeout(idleTimer);
      idleTimer = null;
      if (shown) idleTimer = setTimeout(close, IDLE_MS);
      else if (onStartScreen()) idleTimer = setTimeout(() => { if (onStartScreen()) show(); else idle(); }, IDLE_MS);
    }

    // ---------------------------------------------------------------- the name box on the victory screen
    function ask(gameId) {
      askGame = gameId;
      saving = false;
      const $input = $("#hof-name").val(store.get(NAME_KEY) || "");  // the name from last time
      $("#btn-hof-save").prop("disabled", false);
      $("#hof-ask").removeClass("d-none shake");
      $input.trigger("focus");
      $input[0].select();
    }

    function hideAsk() {
      askGame = null;
      $("#hof-ask").addClass("d-none");
    }

    function save() {
      if (!askGame || saving) return;
      const $input = $("#hof-name");
      const name = String($input.val()).trim();
      if (!name) {  // nothing written yet: wiggle the box
        const box = $("#hof-ask").removeClass("shake")[0];
        void box.offsetWidth;
        box.classList.add("shake");
        Sound.play("error");
        $input.trigger("focus");
        return;
      }
      store.set(NAME_KEY, name);
      saving = true;
      $("#btn-hof-save").prop("disabled", true);
      const gameId = askGame;
      api.joinHallOfFame(gameId, { name, language: I18n.language })
        .done((body) => {
          if (askGame !== gameId) return;  // closed meanwhile
          Sound.play("yay");
          hideAsk();
          show(body.entries || [], body.place);
        })
        .fail((xhr) => {
          if (askGame !== gameId) return;
          toast(errorText(xhr));
          hideAsk();
          if (xhr.status === 409) show();  // saved already: show the list anyway
          else $("#btn-ending-close").trigger("focus");
        })
        .always(() => { saving = false; $("#btn-hof-save").prop("disabled", false); });
    }

    // anything the player does counts: a click, a key, a touch, the wheel, scrolling the list, moving the mouse
    ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"].forEach((type) =>
      document.addEventListener(type, () => { if (idleTimer !== null) idle(); }, { capture: true, passive: true }));
    setTimeout(() => { new Image().src = PICTURE; }, 3000);  // a big picture: load it before it is needed

    return { show, hide, close, idle, ask, hideAsk, save, render, get shown() { return shown; } };
  })();

  // ------------------------------------------------------------------ events
  $("#start-form").on("submit", (e) => { e.preventDefault(); startGame(); });
  /** Start screen: Player 2's Boss is the knight when a human plays it, the ogre when the bot does. */
  function syncStartBoss() {
    const boss = $("input[name=mode]:checked").val() === "pvp" ? "knight" : "boss";
    const el = $("#start-boss-2")[0];
    if (!el || el.dataset.px === boss) return;
    el.dataset.px = boss;
    el.classList.remove("px-ready");
    el.style.setProperty("--sprite", spriteUrl(boss));
    el.style.removeProperty("--px");
    Pixels.hydrate(el);
  }
  $("input[name=mode]").on("change", () => { syncStartBoss(); Sound.play("blip", 0.5); });
  $("input[name=map-kind]").on("change", () => { StartMaps.render(); Sound.play("blip", 0.5); });
  $("#map-select").on("change", () => { StartMaps.render(); Sound.play("blip", 0.5); });
  syncStartBoss();
  $("#turn-info").on("click", "#btn-watch-continue", () => {
    watchFailed = false;
    renderTurn();
    watchStep(generation);
  });
  $("#btn-new-game").on("click", () => { Sound.play("blip"); showStart(); });
  $("#btn-modal-new-game").on("click", () => { gameOverModal.hide(); showStart(); });
  $("#btn-ending-close").on("click", () => { Sound.play("blip"); showStart(); });
  $("#btn-hof").on("click", () => { Sound.play("blip"); HallOfFame.show(); });
  $("#btn-hof-close").on("click", () => { Sound.play("blip"); HallOfFame.close(); });
  $("#hof-ask").on("submit", (e) => { e.preventDefault(); HallOfFame.save(); });
  $("#btn-end-turn").on("click", () => sendIntent({ type: "end_turn" }));
  $("#btn-copy-link").on("click", () => {
    navigator.clipboard.writeText(location.href)
      .then(() => toast(T("ui.toast.link_copied"), "success"))
      .catch(() => toast(location.href, "secondary"));
  });

  $("#board")
    .on("click", ".tile", function () {
      if (state && state.watching) return;  // WatchState
      sendIntent({ type: "click", x: Number(this.dataset.x), y: Number(this.dataset.y) });
    })
    .on("mouseenter", ".tile", function () { setHover({ x: Number(this.dataset.x), y: Number(this.dataset.y) }); })
    .on("mouseleave", () => setHover(null));

  $(document).on("keydown", (e) => {
    if (HallOfFame.shown) {
      if (e.key === "Escape") HallOfFame.close();
      return;
    }
    if (endingShown) {
      if (e.key === "Escape") showStart();
      return;
    }
    if ($(e.target).is("input, select, textarea") || $(".modal.show").length) return;
    if (e.key === "m" || e.key === "M") { toggleAllSound(); return; }
    if (!state || state.watching) return;
    if (["e", "E", " "].includes(e.key)) { e.preventDefault(); sendIntent({ type: "end_turn" }); }
  });

  let resizeTimer = null;
  $(window).on("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => state && renderBoard(), 120);
  });

  Pixels.hydrate();
  SPRITES.forEach((type) => PLAYER_COLORS.forEach((hex) => Pixels.get(type, hex)));  // draw them before a game starts
  Pixels.loadSheets().then((any) => { if (any) rerender(); });

  const reveal = () => document.documentElement.classList.remove("i18n-loading");
  setTimeout(reveal, 1500);  // never stay hidden, even if the labels cannot be loaded
  const mapsLoaded = StartMaps.load();
  I18n.use(I18n.language).finally(() => {
    reveal();
    mapsLoaded.always(() => StartMaps.render());  // map names in the page's language
    const gameId = urlGameId();
    if (gameId) loadGame(gameId); else showStart();
  });
});
