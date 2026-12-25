/* Color themes: palettes, wallpaper and new-chat logo on top of light/dark.
   Themes use the desktop client's format and live in the same folder
   (<workspace>/system/themes, served by /api/themes), so one theme works in both.
   A theme is pure data mapped onto the --cw-* palette variables in base.css;
   anything it can't express keeps the default look, and a theme that fails
   to apply or leaves text unreadable falls back to the default theme.
   Classic script sharing one global scope; see channel/web/README.md. */

const COLOR_THEME_KEY = 'cow_theme_id';
// Last applied variables per appearance, replayed in <head> before first paint.
const COLOR_THEME_CACHE_KEY = 'cow_theme_cache';
const DEFAULT_COLOR_THEME = 'default';
// Shown until /api/themes reports the real folder.
const COLOR_THEMES_DIR_HINT = '~/cow/system/themes';

const _CT_COLOR_KEYS = [
    'accent', 'accentHover', 'accentActive', 'accentSoft', 'accentContrast',
    'bubbleUserBg', 'bubbleUserText', 'bgBase', 'bgSurface', 'bgSurface2',
    'bgElevated', 'bgInset', 'bgInset2', 'textPrimary', 'textSecondary',
    'textTertiary', 'textDisabled', 'borderDefault', 'borderStrong', 'borderSubtle',
    'sidebarBg',
];

const _CT_DARK_BORDERS = {
    borderDefault: 'rgba(255, 255, 255, 0.08)',
    borderStrong: 'rgba(255, 255, 255, 0.14)',
    borderSubtle: 'rgba(255, 255, 255, 0.04)',
};

// Curated built-in themes: merged overlapping palettes and upgraded to
// refined light & dark color systems (all verified for contrast).
function _navoraTheme(id, name, light, dark, sidebarLight, sidebarDark) {
    function colors(p, sb) {
        return {
            accent: p[0], accentHover: p[0], accentActive: p[0], accentSoft: p[1], accentContrast: '#ffffff',
            bubbleUserBg: p[2], bubbleUserText: p[3], bgBase: p[4], bgSurface: p[5], bgSurface2: p[6],
            bgElevated: p[5], bgInset: p[4], bgInset2: p[6], textPrimary: p[7], textSecondary: p[8],
            textTertiary: p[9], textDisabled: p[10], borderDefault: p[11], borderStrong: p[12], borderSubtle: p[11],
            sidebarBg: sb || p[6],
        };
    }
    return {
        id, name,
        preview: { accent: light[0], bg: sidebarLight || light[4], surface: light[5] },
        light: { colors: colors(light, sidebarLight) },
        dark: { colors: colors(dark, sidebarDark) },
    };
}

const BUILTIN_COLOR_THEMES = [
    { id: 'default', name: '云岚 · Azure', preview: { accent: '#0073e6', bg: '#f1f3f6', surface: '#ffffff' } },
    _navoraTheme(
        'frost-glass', '星霜 · Frost Glass',
        ['#4f46e5', 'rgba(79,70,229,.11)', '#e8eaff', '#2e2a7a', '#edf1fa', '#ffffff', '#e6ecf8', '#0f172a', '#334155', '#64748b', '#94a3b8', '#d7e0ef', '#bfcce2'],
        ['#818cf8', 'rgba(129,140,248,.18)', '#252954', '#e4e7ff', '#0b0e16', '#121622', '#191f2f', '#f1f5f9', '#cbd5e1', '#8b99b0', '#5b677c', '#262e42', '#39445e'],
        '#eef2fb', '#0f1320'
    ),
    _navoraTheme(
        'warm-paper', '宣纸 · Warm Paper',
        ['#c85a32', 'rgba(200,90,50,.11)', '#f3e7dc', '#6c2e16', '#f4f0e8', '#fffdf9', '#ede8df', '#221f1b', '#4e483f', '#787166', '#aba396', '#e2dbd0', '#cfc6b8'],
        ['#e07b55', 'rgba(224,123,85,.18)', '#3f2a22', '#fce4d8', '#1a1816', '#23201d', '#2c2824', '#f5f2eb', '#cfc9be', '#999286', '#666057', '#39342e', '#4f4840'],
        '#ede8df', '#1e1b18'
    ),
    _navoraTheme(
        'sky-ceramic', '晴空 · Sky Ceramic',
        ['#0284c7', 'rgba(2,132,199,.10)', '#dff2fc', '#0c4a6e', '#ecf4f9', '#ffffff', '#e3eff7', '#0f2536', '#334e63', '#5d7688', '#94aab8', '#d5e5ef', '#bdd4e3'],
        ['#38bdf8', 'rgba(56,189,248,.18)', '#143347', '#dff5ff', '#0b141c', '#111d28', '#172736', '#eef6fc', '#bfd4e4', '#86a0b5', '#556e82', '#233647', '#334c63'],
        '#e8f2f9', '#0e1923'
    ),
    _navoraTheme(
        'matcha-cream', '抹茶 · Matcha',
        ['#3f7d58', 'rgba(63,125,88,.11)', '#e2f0e6', '#1f4d32', '#eff3ea', '#fcfdf9', '#e6ece0', '#1e2c23', '#425749', '#617366', '#97a79c', '#d8e1d1', '#c2d0b9'],
        ['#5bc489', 'rgba(91,196,137,.16)', '#1d3b2b', '#daf7e7', '#0f1813', '#16221b', '#1e2e24', '#edf6f0', '#bfd4c6', '#89a192', '#5b7264', '#2a3d31', '#3d5646'],
        '#e6ece0', '#131f18'
    ),
    _navoraTheme(
        'rose-quartz', '玫瑰 · Rose Quartz',
        ['#b84d69', 'rgba(184,77,105,.10)', '#f8e5eb', '#6e2439', '#f5edf0', '#fffcfd', '#efe4e8', '#2a1d23', '#57434c', '#7e6771', '#b29ea7', '#e7dadf', '#d8c4cc'],
        ['#e67a97', 'rgba(230,122,151,.18)', '#42222c', '#ffe4ec', '#161114', '#1f181c', '#292025', '#f7eff2', '#d6c4cc', '#a18c96', '#6d5a63', '#3b2e35', '#52404a'],
        '#f2e7ec', '#1c1519'
    ),
    _navoraTheme(
        'braun-studio', '钛银 · Braun',
        ['#e0531f', 'rgba(224,83,31,.11)', '#fce8df', '#7a2b0d', '#eceef2', '#ffffff', '#e4e7ec', '#16191f', '#3c424d', '#646b78', '#9aa1ad', '#d7dce4', '#c1c8d4'],
        ['#f27040', 'rgba(242,112,64,.18)', '#42251a', '#ffe4d8', '#111317', '#181b21', '#21252d', '#f3f4f6', '#c8cdd6', '#8d94a1', '#5c626e', '#2c313b', '#404754'],
        '#e4e7ec', '#15181e'
    ),
    _navoraTheme(
        'wisteria-mist', '紫藤 · Wisteria',
        ['#6d4aff', 'rgba(109,74,255,.11)', '#ede8ff', '#3a228f', '#f0ecf9', '#ffffff', '#e9e3f7', '#1e1833', '#494066', '#6b6285', '#a199b8', '#ded7f0', '#cabfe6'],
        ['#9d84ff', 'rgba(157,132,255,.18)', '#2e2554', '#eee9ff', '#110f1a', '#181524', '#211d30', '#f4f2fc', '#cbc4e0', '#968db0', '#635b7a', '#312b45', '#463e61'],
        '#ece6f8', '#151221'
    ),
];

// Gracefully migrate previously saved legacy theme IDs to their merged/upgraded equivalents.
const _CT_LEGACY_THEME_ALIASES = {
    ocean: 'sky-ceramic',
    clay: 'warm-paper',
    'navora-ink': 'warm-paper',
    sakura: 'rose-quartz',
    lavender: 'wisteria-mist',
    'navora-mist': 'wisteria-mist',
    'navora-jade': 'matcha-cream',
};

let colorThemes = BUILTIN_COLOR_THEMES.slice();
let colorThemeId = localStorage.getItem(COLOR_THEME_KEY) || DEFAULT_COLOR_THEME;
let colorThemesDir = '';

// ---- Loading ----------------------------------------------------------------
// theme.json files come from users and the agent; rebuild each one from the
// fields this format defines so a malformed value can only drop that field.

function _ctIsRecord(v) {
    return !!v && typeof v === 'object' && !Array.isArray(v);
}

// Resource references are refused so a theme can't make the console fetch
// remote content through a color value.
function _ctIsCssValue(v) {
    return typeof v === 'string' && v.trim() !== '' && v.length <= 300
        && !/url\s*\(|@import|expression\s*\(/i.test(v);
}

// Images end up inside a CSS url("..."): only our own asset URLs (or inlined
// data) are allowed, and nothing that could close the url().
function _ctIsImageUrl(v) {
    return typeof v === 'string' && /^(\/api\/themes\/asset\?|data:image\/)/.test(v)
        && !/["'\\()\s]/.test(v);
}

function _ctFinite(v) {
    return typeof v === 'number' && Number.isFinite(v) ? v : undefined;
}

function _ctWallpaper(wp) {
    if (!_ctIsRecord(wp) || !_ctIsImageUrl(wp.image)) return undefined;
    return {
        image: wp.image,
        focusX: _ctFinite(wp.focusX),
        focusY: _ctFinite(wp.focusY),
        overlayOpacity: _ctFinite(wp.overlayOpacity),
        glass: wp.glass === true,
    };
}

function _ctAppearance(src) {
    if (!_ctIsRecord(src)) return undefined;
    const out = {};
    if (_ctIsRecord(src.colors)) {
        const colors = {};
        _CT_COLOR_KEYS.forEach(k => { if (_ctIsCssValue(src.colors[k])) colors[k] = src.colors[k]; });
        if (Object.keys(colors).length) out.colors = colors;
    }
    const wp = _ctWallpaper(src.wallpaper);
    if (wp) out.wallpaper = wp;
    return out.colors || out.wallpaper ? out : undefined;
}

function _ctNormalize(raw) {
    if (!_ctIsRecord(raw) || typeof raw.id !== 'string' || !raw.id.trim()) return null;
    const theme = {
        id: raw.id,
        name: typeof raw.name === 'string' && raw.name.trim() ? raw.name.slice(0, 64) : raw.id,
    };
    const light = _ctAppearance(raw.light);
    const dark = _ctAppearance(raw.dark);
    // One wallpaper serves both appearances: an appearance's own wins, then the
    // top-level shared one, then the other appearance's.
    const shared = _ctWallpaper(raw.wallpaper);
    const lightWp = (light && light.wallpaper) || shared || (dark && dark.wallpaper);
    const darkWp = (dark && dark.wallpaper) || shared || (light && light.wallpaper);
    if (light || lightWp) theme.light = { ...light, wallpaper: lightWp };
    if (dark || darkWp) theme.dark = { ...dark, wallpaper: darkWp };
    const logo = _ctIsRecord(raw.identity) ? raw.identity.logo : undefined;
    if (_ctIsImageUrl(logo)) theme.identity = { logo };
    const p = raw.preview;
    if (_ctIsRecord(p) && _ctIsCssValue(p.accent) && _ctIsCssValue(p.bg) && _ctIsCssValue(p.surface)) {
        theme.preview = { accent: p.accent, bg: p.bg, surface: p.surface };
    } else {
        const c = (theme.dark && theme.dark.colors) || (theme.light && theme.light.colors) || {};
        theme.preview = { accent: c.accent || '#4abe6e', bg: c.bgBase || '#111111', surface: c.bgSurface || '#1c1c1f' };
    }
    return theme;
}

function registerColorThemes(list) {
    const loaded = [];
    const taken = new Set(BUILTIN_COLOR_THEMES.map(th => th.id));
    (Array.isArray(list) ? list : []).forEach(raw => {
        const theme = _ctNormalize(raw);
        if (!theme) return;
        // A theme written straight into the folder may reuse a built-in (or
        // another theme's) id; suffix it so it still shows up.
        let id = theme.id;
        for (let n = 2; taken.has(id); n++) id = `${theme.id}-${n}`;
        taken.add(id);
        loaded.push(id === theme.id ? theme : { ...theme, id });
    });
    colorThemes = BUILTIN_COLOR_THEMES.concat(loaded);
}

let _ctLastLoad = 0;
let _ctLoaded = false;
// Re-scan the themes folder so themes added since the page loaded (imported,
// copied in by hand, or written by the agent) show up.
function loadColorThemes(force) {
    if (!force && Date.now() - _ctLastLoad < 1500) return Promise.resolve();
    _ctLastLoad = Date.now();
    return fetch('/api/themes').then(r => r.json()).then(data => {
        if (!data || data.status !== 'success') return;
        colorThemesDir = data.dir || '';
        registerColorThemes(data.themes);
        _ctLoaded = true;
        applyColorTheme();
        renderColorThemeMenu();
    }).catch(() => {});
}

function getColorTheme(id) {
    const resolved = _CT_LEGACY_THEME_ALIASES[id] || id;
    return colorThemes.find(th => th.id === resolved) || colorThemes[0];
}

// ---- Colors -----------------------------------------------------------------

function _ctParse(value) {
    if (typeof value !== 'string') return null;
    const v = value.trim();
    let m = /^#([0-9a-f]{3})$/i.exec(v);
    if (m) return m[1].split('').map(c => parseInt(c + c, 16)).concat(1);
    m = /^#([0-9a-f]{6})$/i.exec(v);
    if (m) return [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16)).concat(1);
    m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/i.exec(v);
    if (!m) return null;
    let a = m[4] === undefined ? 1 : parseFloat(m[4]);
    if (m[4] && m[4].endsWith('%')) a /= 100;
    return [+m[1], +m[2], +m[3], Math.min(1, Math.max(0, a))];
}

function _ctMix(a, b, t) {
    return [0, 1, 2].map(i => a[i] + (b[i] - a[i]) * t);
}

const _CT_WHITE = [255, 255, 255];
const _CT_BLACK = [0, 0, 0];
// The sidebar's nav text (text-neutral-400).
const _CT_SIDEBAR_TEXT = [163, 163, 163];

function _ctLuminance(c) {
    const ch = (v) => {
        const s = Math.min(255, Math.max(0, v)) / 255;
        return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2]);
}

function _ctContrast(a, b) {
    const [hi, lo] = [_ctLuminance(a), _ctLuminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
}

function _ctTriple(c) {
    return c.slice(0, 3).map(v => Math.round(Math.min(255, Math.max(0, v)))).join(' ');
}

// The --cw-* variables for one appearance of a theme, or null when its text
// would be unreadable. Keys the theme doesn't set keep the default.
function _ctVars(colors, darkColors, dark) {
    const surfaceDefault = dark ? [26, 26, 26] : _CT_WHITE;
    const baseDefault = dark ? [17, 17, 17] : [249, 250, 251];
    const raw = (k) => _ctParse(colors[k]);
    const surface = raw('bgSurface') || surfaceDefault;
    // Translucent colors are flattened onto the surface they sit on.
    const c = (k) => {
        const v = raw(k);
        return v ? _ctMix(surface, v, v[3]) : null;
    };
    const base = c('bgBase') || baseDefault;
    const text = c('textPrimary');
    if (text && (_ctContrast(text, base) < 3 || _ctContrast(text, surface) < 3)) return null;

    const vars = {};
    const set = (name, color) => { if (color) vars['--cw-' + name] = _ctTriple(color); };
    const mix = (a, b, t) => (a && b ? _ctMix(a, b, t) : null);
    set('canvas', c('bgBase'));
    set('panel', c('bgSurface'));

    const accent = c('accent');
    if (accent) {
        [[50, 0.9], [100, 0.8], [200, 0.6], [300, 0.4]].forEach(([s, t]) => set('primary-' + s, _ctMix(accent, _CT_WHITE, t)));
        set('primary-400', accent);
        [[500, 0.1], [600, 0.22], [700, 0.38], [800, 0.52], [900, 0.62]].forEach(([s, t]) => set('primary-' + s, _ctMix(accent, _CT_BLACK, t)));
        set('accent-ink', dark ? _ctMix(accent, _CT_WHITE, 0.35) : _ctMix(accent, _CT_BLACK, 0.3));
    }
    // Text on a fill: the theme's own pick when it reads, else white or black.
    const ink = (bg, want) => {
        if (want && _ctContrast(want, bg) >= 3) return want;
        return _ctContrast(_CT_WHITE, bg) >= 2.5 ? _CT_WHITE : _CT_BLACK;
    };
    if (accent) set('on-accent', ink(accent, c('accentContrast')));
    // The user's bubble sits on the page, so flatten its fill onto the base.
    const bubbleRaw = raw('bubbleUserBg');
    const bubble = bubbleRaw ? _ctMix(base, bubbleRaw, bubbleRaw[3]) : accent;
    if (bubble) {
        set('bubble-user', bubble);
        set('bubble-user-text', ink(bubble, bubbleRaw ? c('bubbleUserText') : c('accentContrast')));
    }

    const t1 = text, t2 = c('textSecondary'), t3 = c('textTertiary'), t4 = c('textDisabled');
    if (dark) {
        set('slate-50', t1); set('slate-100', t1);
        set('slate-200', mix(t1, t2, 0.5));
        set('slate-300', t2);
        set('slate-400', mix(t2, t3, 0.5));
        set('slate-500', t3);
        set('slate-600', t4);
        set('slate-700', c('borderStrong'));
        set('slate-800', c('bgElevated'));
        set('slate-900', c('bgBase'));
    } else {
        set('slate-50', c('bgInset'));
        set('slate-100', c('bgSurface2'));
        set('slate-200', c('borderDefault'));
        set('slate-300', c('borderStrong'));
        set('slate-400', mix(t3, t4, 0.5));
        set('slate-500', t3);
        set('slate-600', t2);
        set('slate-700', mix(t2, t1, 0.5));
        set('slate-800', t1); set('slate-900', t1);
    }
    // Select readable sidebar text for either a light or dark themed surface.
    const sidebarBg = raw('sidebarBg') || (darkColors && _ctParse(darkColors.sidebarBg));
    const darkBase = darkColors && _ctParse(darkColors.bgBase);
    if (sidebarBg && sidebarBg[3] === 1) {
        const lightSidebar = _ctContrast(_CT_BLACK, sidebarBg) > _ctContrast(_CT_WHITE, sidebarBg);
        set('sidebar', sidebarBg);
        set('sidebar-text', lightSidebar ? (t2 || [60, 68, 76]) : [225, 232, 228]);
        set('sidebar-muted', lightSidebar ? (t3 || [95, 105, 110]) : [177, 190, 184]);
        set('sidebar-active', lightSidebar ? (accent || [0, 90, 179]) : _ctMix(accent || [100, 160, 220], _CT_WHITE, 0.55));
        vars['--cw-sidebar-active-alpha'] = lightSidebar ? '0.12' : '0.22';
    } else if (sidebarBg && _ctContrast(_CT_SIDEBAR_TEXT, sidebarBg) >= 3) {
        set('sidebar', sidebarBg);
        let alpha = sidebarBg[3];
        while (alpha < 1 && _ctContrast(_CT_SIDEBAR_TEXT, _ctMix(_CT_WHITE, sidebarBg, alpha)) < 3) alpha = Math.min(1, alpha + 0.05);
        if (alpha < 1) { vars['--cw-sidebar-alpha'] = alpha.toFixed(2); vars['--cw-sidebar-blur'] = 'blur(20px) saturate(1.4)'; }
    } else if (darkBase) {
        set('sidebar', _ctMix(darkBase, _CT_BLACK, 0.35));
    }
    return vars;
}

// Everything needed to paint one appearance of a theme; cached for <head>.
function _ctResolve(theme, dark) {
    const app = dark ? theme.dark : theme.light;
    const darkColors = theme.dark && theme.dark.colors;
    const vars = _ctVars((app && app.colors) || {}, darkColors, dark);
    if (!vars) return null;
    const wp = app && app.wallpaper;
    if (wp) {
        const clamp = (n, d) => Math.min(1, Math.max(0, n === undefined ? d : n));
        const opacity = clamp(wp.overlayOpacity, dark ? 0.3 : 0.4);
        vars['--cw-wallpaper-image'] = `url("${wp.image}")`;
        vars['--cw-wallpaper-position'] = `${clamp(wp.focusX, 0.5) * 100}% ${clamp(wp.focusY, 0.5) * 100}%`;
        vars['--cw-wallpaper-overlay'] = `rgba(${dark ? '0, 0, 0' : '255, 255, 255'}, ${opacity})`;
        if (wp.glass) vars['--cw-glass-alpha'] = dark ? '0.72' : '0.78';
    }
    const logo = theme.identity && theme.identity.logo;
    if (logo) vars['--cw-theme-logo'] = `url("${logo}")`;
    return { vars, wallpaper: wp ? (wp.glass ? 'glass' : 'on') : '', logo: !!logo };
}

function _ctPaint(state) {
    const root = document.documentElement;
    // Includes the variables <head> replayed from the cache.
    for (let i = root.style.length - 1; i >= 0; i--) {
        if (root.style[i].startsWith('--cw-')) root.style.removeProperty(root.style[i]);
    }
    root.removeAttribute('data-wallpaper');
    root.removeAttribute('data-theme-logo');
    if (!state) return;
    Object.entries(state.vars).forEach(([name, value]) => root.style.setProperty(name, value));
    if (state.wallpaper) root.setAttribute('data-wallpaper', state.wallpaper);
    if (state.logo) root.setAttribute('data-theme-logo', '');
}

function _ctCachedState(dark) {
    const cached = JSON.parse(localStorage.getItem(COLOR_THEME_CACHE_KEY) || 'null');
    return cached && cached.id === colorThemeId ? cached[dark ? 'dark' : 'light'] : null;
}

// Apply the selected theme for the current light/dark appearance. Called
// from applyTheme() in theme.js on every appearance change.
function applyColorTheme() {
    const dark = document.documentElement.classList.contains('dark');
    document.documentElement.toggleAttribute('data-default-palette', colorThemeId === DEFAULT_COLOR_THEME);
    // Theme folders aren't listed until /api/themes answers (after login):
    // keep painting the cached theme instead of dropping to the default.
    if (!_ctLoaded && !colorThemes.some(th => th.id === colorThemeId)) {
        try { _ctPaint(_ctCachedState(dark)); } catch (_) { /* first paint already has it */ }
        return;
    }
    const theme = getColorTheme(colorThemeId);
    document.documentElement.setAttribute('data-color-theme', theme.id);
    let state = null;
    try {
        if (theme.id !== DEFAULT_COLOR_THEME) {
            state = _ctResolve(theme, dark);
            if (!state) console.warn(`[theme] "${theme.id}" has unreadable text colors, using the default theme`);
        }
        _ctPaint(state);
    } catch (e) {
        console.warn(`[theme] failed to apply "${theme.id}", using the default theme:`, e);
        state = null;
        try { _ctPaint(null); } catch (_) { /* the base stylesheet still applies */ }
    }
    try {
        if (!state) localStorage.removeItem(COLOR_THEME_CACHE_KEY);
        else localStorage.setItem(COLOR_THEME_CACHE_KEY, JSON.stringify({
            id: theme.id, light: _ctResolve(theme, false), dark: _ctResolve(theme, true),
        }));
    } catch (_) { /* storage full or unavailable: only the first paint is affected */ }
}

function selectColorTheme(id) {
    colorThemeId = id;
    localStorage.setItem(COLOR_THEME_KEY, id);
    applyColorTheme();
    renderColorThemeMenu();
    renderHeaderSkinMenu();
}

// ---- Theme menu -------------------------------------------------------------

function renderColorThemeMenu() {
    const list = document.getElementById('color-theme-list');
    if (!list) return;
    const active = getColorTheme(colorThemeId).id;
    list.innerHTML = colorThemes.map(th => {
        const p = th.preview || { accent: '#4abe6e', bg: '#111', surface: '#1c1c1f' };
        const swatch = [p.bg, p.surface, p.accent]
            .map(c => `<span style="background:${escapeHtml(c)}"></span>`).join('');
        return `<button type="button" class="color-theme-item" data-theme-id="${escapeHtml(th.id)}">
                    <span class="color-theme-swatch">${swatch}</span>
                    <span class="color-theme-name">${escapeHtml(th.name)}</span>
                    ${th.id === active ? '<i class="fas fa-check color-theme-check"></i>' : ''}
                </button>`;
    }).join('');
}

// The theme list flies out of the sidebar's footer menu on hover (or a tap),
// bottom-aligned with it, and stays open while picking so themes can be
// compared in place.
let _ctMenuCloseTimer = 0;

function openColorThemeMenu() {
    clearTimeout(_ctMenuCloseTimer);
    const menu = document.getElementById('color-theme-menu');
    const anchor = document.getElementById('update-menu');
    if (!menu || !anchor || anchor.classList.contains('hidden') || !menu.classList.contains('hidden')) return;
    // Layout offsets, not the anchor's own rect: that one moves while the
    // menu's slide-in animation runs.
    const parent = anchor.offsetParent || document.body;
    const base = parent.getBoundingClientRect();
    const left = base.left + parent.clientLeft + anchor.offsetLeft + anchor.offsetWidth;
    const bottom = base.top + parent.clientTop + anchor.offsetTop + anchor.offsetHeight;
    menu.style.left = `${left}px`;
    menu.style.bottom = `${window.innerHeight - bottom}px`;
    renderColorThemeMenu();
    menu.classList.remove('hidden');
    loadColorThemes();
}

function closeColorThemeMenu() {
    clearTimeout(_ctMenuCloseTimer);
    const menu = document.getElementById('color-theme-menu');
    if (menu) menu.classList.add('hidden');
}

// The row and the list are separate boxes: leaving one closes the list only
// if the pointer doesn't reach the other in time.
function scheduleCloseColorThemeMenu() {
    clearTimeout(_ctMenuCloseTimer);
    _ctMenuCloseTimer = setTimeout(closeColorThemeMenu, 120);
}

document.addEventListener('click', (e) => {
    const menu = document.getElementById('color-theme-menu');
    const item = e.target.closest && e.target.closest('.color-theme-item[data-theme-id]');
    if (menu && item && menu.contains(item)) selectColorTheme(item.dataset.themeId);
});

function renderHeaderSkinMenu() {
    const list = document.getElementById('header-skins-list');
    if (!list) return;
    const active = getColorTheme(colorThemeId).id;
    list.innerHTML = colorThemes.map(th => {
        const p = th.preview || {accent:'#4abe6e', bg:'#f5f5f5', surface:'#fff'};
        const swatch = [p.bg, p.surface, p.accent].map(c => `<span style="background:${escapeHtml(c)}"></span>`).join('');
        return `<button type="button" role="menuitemradio" aria-checked="${th.id === active}" class="header-skins-item" data-header-theme="${escapeHtml(th.id)}"><span class="header-skins-swatch">${swatch}</span><span>${escapeHtml(th.name)}</span>${th.id === active ? '<i class="fas fa-check"></i>' : ''}</button>`;
    }).join('');
}
function closeHeaderSkinMenu() {
    document.getElementById('header-skins-menu')?.classList.add('hidden');
    document.getElementById('header-skins-toggle')?.setAttribute('aria-expanded', 'false');
}
function toggleHeaderSkinMenu(event) {
    event.stopPropagation();
    const menu = document.getElementById('header-skins-menu');
    if (!menu.classList.contains('hidden')) { closeHeaderSkinMenu(); return; }
    closeColorThemeMenu(); renderHeaderSkinMenu(); menu.classList.remove('hidden');
    document.getElementById('header-skins-toggle').setAttribute('aria-expanded', 'true');
    loadColorThemes().then(renderHeaderSkinMenu);
}
document.addEventListener('click', e => {
    const choice = e.target.closest && e.target.closest('[data-header-theme]');
    if (choice) { selectColorTheme(choice.dataset.headerTheme); closeHeaderSkinMenu(); return; }
    if (!e.target.closest || !e.target.closest('.header-skins-wrap')) closeHeaderSkinMenu();
});
document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !document.getElementById('header-skins-menu')?.classList.contains('hidden')) {
        closeHeaderSkinMenu(); document.getElementById('header-skins-toggle')?.focus();
    }
});

// ---- Custom theme dialog ----------------------------------------------------

function _themeDocsUrl() {
    return `${currentLang === 'zh' ? 'https://docs.cowagent.ai/zh' : 'https://docs.cowagent.ai'}/extensions/custom-theme`;
}

function openThemeAddModal() {
    closeHeaderSkinMenu();
    closeColorThemeMenu();
    if (typeof closeUpdateMenu === 'function') closeUpdateMenu();
    const overlay = document.getElementById('theme-add-overlay');
    if (!overlay) return;
    _setThemeImportBusy(false);
    _setThemeImportError('');
    document.getElementById('theme-add-docs').href = _themeDocsUrl();
    const dir = document.getElementById('theme-add-dir');
    dir.textContent = colorThemesDir || COLOR_THEMES_DIR_HINT;
    loadColorThemes(true).then(() => { dir.textContent = colorThemesDir || COLOR_THEMES_DIR_HINT; });
    overlay.classList.remove('hidden');
}

function closeThemeAddModal() {
    const overlay = document.getElementById('theme-add-overlay');
    if (overlay) overlay.classList.add('hidden');
}

let _themeImportBusy = false;

function _setThemeImportBusy(busy) {
    _themeImportBusy = busy;
    const zone = document.getElementById('theme-drop-zone');
    if (!zone) return;
    zone.classList.toggle('is-busy', busy);
    document.getElementById('theme-drop-icon').className = busy ? 'fas fa-spinner fa-spin' : 'fas fa-file-arrow-up';
    document.getElementById('theme-drop-idle').classList.toggle('hidden', busy);
    document.getElementById('theme-drop-busy').classList.toggle('hidden', !busy);
}

function _setThemeImportError(msg) {
    const el = document.getElementById('theme-add-error');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('hidden', !msg);
}

// Upload [{file, path}] and install the theme; asks before replacing one
// with the same id, and switches to it once imported.
async function importThemeFiles(entries, overwrite) {
    if (_themeImportBusy || !entries.length) return;
    _setThemeImportBusy(true);
    _setThemeImportError('');
    try {
        const form = new FormData();
        entries.forEach(({ file, path }) => {
            form.append('files', file, file.name);
            form.append('paths', path || file.name);
        });
        form.append('reserved', JSON.stringify(BUILTIN_COLOR_THEMES.map(th => th.id)));
        if (overwrite) form.append('overwrite', '1');
        const res = await fetch('/api/themes/import', { method: 'POST', body: form }).then(r => r.json());
        _setThemeImportBusy(false);
        if (res.status === 'exists') {
            showConfirmDialog({
                title: t('theme_import_replace_title'),
                message: t('theme_import_replace_msg').replace('{name}', res.name),
                okText: t('theme_import_replace_ok'),
                tone: 'primary',
                onConfirm: () => importThemeFiles(entries, true),
            });
        } else if (res.status === 'ok') {
            await loadColorThemes(true);
            selectColorTheme(res.id);
            closeThemeAddModal();
        } else {
            _setThemeImportError(t(`theme_import_err_${res.code || 'failed'}`));
        }
    } catch (_) {
        _setThemeImportBusy(false);
        _setThemeImportError(t('theme_import_err_failed'));
    }
}

// Walk a dropped folder into [{file, path}] (paths keep the folder name).
function _readDroppedEntry(entry, out) {
    if (entry.isFile) {
        return new Promise(resolve => entry.file(file => {
            out.push({ file, path: entry.fullPath.replace(/^\//, '') });
            resolve();
        }, () => resolve()));
    }
    if (!entry.isDirectory) return Promise.resolve();
    const reader = entry.createReader();
    const readAll = () => new Promise(resolve => reader.readEntries(async items => {
        if (!items.length) return resolve();
        await Promise.all(items.map(item => _readDroppedEntry(item, out)));
        resolve(readAll());
    }, () => resolve()));
    return readAll();
}

function _bindThemeAddModal() {
    const overlay = document.getElementById('theme-add-overlay');
    const zone = document.getElementById('theme-drop-zone');
    const input = document.getElementById('theme-file-input');
    if (!overlay || !zone || !input) return;

    overlay.addEventListener('mousedown', (e) => { if (e.target === overlay) closeThemeAddModal(); });
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !overlay.classList.contains('hidden')) closeThemeAddModal();
    });
    const pick = () => { if (!_themeImportBusy) input.click(); };
    zone.addEventListener('click', pick);
    zone.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); }
    });
    input.addEventListener('change', () => {
        const files = Array.from(input.files || []);
        input.value = '';
        importThemeFiles(files.map(file => ({ file, path: file.name })));
    });
    // While the dialog is open, file drags anywhere but the drop zone are
    // inert so they can't reach the chat input's attachment drop.
    ['dragenter', 'dragover', 'drop'].forEach(type => window.addEventListener(type, (e) => {
        if (overlay.classList.contains('hidden') || zone.contains(e.target)) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.dataTransfer) e.dataTransfer.dropEffect = 'none';
    }, true));
    zone.addEventListener('dragenter', (e) => { e.preventDefault(); if (!_themeImportBusy) zone.classList.add('is-over'); });
    zone.addEventListener('dragover', (e) => { e.preventDefault(); e.stopPropagation(); });
    zone.addEventListener('dragleave', (e) => {
        if (!zone.contains(e.relatedTarget)) zone.classList.remove('is-over');
    });
    zone.addEventListener('drop', async (e) => {
        e.preventDefault();
        e.stopPropagation();
        zone.classList.remove('is-over');
        if (_themeImportBusy) return;
        const items = Array.from(e.dataTransfer.items || []);
        const entries = [];
        const roots = items.map(item => item.webkitGetAsEntry && item.webkitGetAsEntry()).filter(Boolean);
        if (roots.length) {
            await Promise.all(roots.map(entry => _readDroppedEntry(entry, entries)));
        } else {
            Array.from(e.dataTransfer.files || []).forEach(file => entries.push({ file, path: file.name }));
        }
        if (entries.length) importThemeFiles(entries);
        else _setThemeImportError(t('theme_import_err_no_theme'));
    });
}

// Start a new chat with the theme prompt typed in, ready for the user to
// describe the style and send.
function startThemeWithAgent() {
    closeThemeAddModal();
    const prompt = t('theme_agent_prompt').replace('{dir}', colorThemesDir || COLOR_THEMES_DIR_HINT);
    if (currentView !== 'chat') navigateTo('chat');
    newChat();
    chatInput.value = prompt;
    chatInput.dispatchEvent(new Event('input', { bubbles: true }));
    chatInput.focus();
    chatInput.selectionStart = chatInput.selectionEnd = chatInput.value.length;
}

// auth.js loads after this file; wait until every script has run.
document.addEventListener('DOMContentLoaded', () => {
    _bindThemeAddModal();
    requestAuthGatedStart(() => loadColorThemes(true));
});
