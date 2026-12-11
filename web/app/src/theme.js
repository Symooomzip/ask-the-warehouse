// Three light colour themes; Daylight is the default. CSS tokens live in style.css under [data-theme];
// this module switches them, remembers the choice, and re-tints the
// illustration (a pre-rendered SVG plus a Three.js parcel) to match.

const STORAGE_KEY = 'atw-theme';

export const DEFAULT_THEME = 'daylight';
export const THEMES = {
  daylight: {
    label: 'Daylight',
    // Machine body: purple greys in the artwork become light steel.
    machine: { hue: 214, sat: 0.38, light: l => 0.44 + l * 0.72 },
    // Pink accents (tape, lamps) take the theme accent hue.
    accent: { hue: 221, sat: 0.95, light: l => Math.min(l, 0.55) },
  },
  aurora: {
    label: 'Aurora',
    machine: { hue: 255, sat: 0.3, light: l => 0.46 + l * 0.7 },
    accent: { hue: 268, sat: 0.85, light: l => Math.min(l, 0.52) },
  },
  lagoon: {
    label: 'Lagoon',
    machine: { hue: 178, sat: 0.22, light: l => 0.45 + l * 0.7 },
    accent: { hue: 187, sat: 0.85, light: l => Math.min(l, 0.38) },
  },
};

export function currentTheme() {
  const name = document.documentElement.dataset.theme;
  return THEMES[name] ? name : DEFAULT_THEME;
}

export function setTheme(name) {
  if (!THEMES[name]) return;
  document.documentElement.dataset.theme = name;
  try { localStorage.setItem(STORAGE_KEY, name); } catch { /* private mode */ }
  document.querySelectorAll('[data-theme-option]').forEach(button => {
    button.setAttribute('aria-checked', String(button.dataset.themeOption === name));
  });
  document.dispatchEvent(new CustomEvent('themechange', { detail: name }));
}

// ---------- colour re-tinting for the illustration ----------

function rgbToHsl(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}

function hslToHex(h, s, l) {
  const k = n => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = n => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return '#' + [f(0), f(8), f(4)].map(x => Math.round(x * 255).toString(16).padStart(2, '0')).join('');
}

/** Map one artwork colour to the theme. Cardboard, paper and the scanner keep their colour. */
export function retint(r, g, b, themeName = currentTheme()) {
  const clamp = v => Math.max(0, Math.min(255, v));
  const [h, s, l] = rgbToHsl(clamp(r), clamp(g), clamp(b));
  const theme = THEMES[themeName];
  if (s > 0.35 && (h >= 315 || h < 5)) {
    const { hue, sat, light } = theme.accent;
    return hslToHex(hue, Math.min(1, s * sat), light(l));
  }
  if (h >= 240 && h < 350) {
    const { hue, sat, light } = theme.machine;
    return hslToHex(hue, Math.min(1, s * sat), Math.min(0.96, light(l)));
  }
  return hslToHex(h, s, l);
}

export function retintHex(hex, themeName) {
  const n = parseInt(hex.slice(1), 16);
  return retint(n >> 16, (n >> 8) & 255, n & 255, themeName);
}

/** Re-tint SVG paths drawn with inline rgb() fills, remembering their original colour. */
export function retintPaths(paths, themeName = currentTheme()) {
  for (const path of paths) {
    if (!path.dataset.rgb) {
      const match = /fill:rgb\((\d+),(\d+),(\d+)\)/.exec(path.getAttribute('style') || '');
      if (!match) continue;
      path.dataset.rgb = match.slice(1).join(',');
    }
    const [r, g, b] = path.dataset.rgb.split(',').map(Number);
    path.style.fill = retint(r, g, b, themeName);
  }
}

// Static artwork (the home page's pre-drawn scene). The live scene re-tints itself.
// Collected once: after re-tinting, the browser rewrites the style text, so a
// "fill:rgb" selector would no longer match.
let staticPaths;
function staticArtwork() {
  staticPaths ??= [...document.querySelectorAll('.sorter-picture:not([data-live]) path[style*="fill:rgb"]')];
  return staticPaths;
}

// ---------- switcher ----------

function mountSwitchers() {
  for (const group of document.querySelectorAll('.theme-pick')) {
    group.querySelectorAll('[data-theme-option]').forEach(button => {
      button.setAttribute('aria-checked', String(button.dataset.themeOption === currentTheme()));
      button.addEventListener('click', () => setTheme(button.dataset.themeOption));
      button.addEventListener('keydown', event => {
        if (!['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp'].includes(event.key)) return;
        event.preventDefault();
        const options = [...group.querySelectorAll('[data-theme-option]')];
        const step = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1;
        const next = options[(options.indexOf(button) + step + options.length) % options.length];
        setTheme(next.dataset.themeOption);
        next.focus();
      });
    });
  }
}

mountSwitchers();
retintPaths(staticArtwork());
document.addEventListener('themechange', event => retintPaths(staticArtwork(), event.detail));
