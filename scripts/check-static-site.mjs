import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, extname, join, resolve } from 'node:path';

import { applyAppearance, normalizeAppearance, resolveAppearance, storedAppearance } from '../src/appearance.ts';

const root = process.cwd();
const failures = [];
const sourceExtensions = new Set(['.ts', '.tsx', '.js', '.jsx', '.css', '.html', '.json', '.xml', '.txt', '.svg', '.webmanifest']);
function filesIn(directory) {
  if (!existsSync(directory)) return [];
  return readdirSync(directory, { withFileTypes: true }).flatMap(entry => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? filesIn(path) : [path];
  });
}

const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'));
for (const name of Object.keys({ ...pkg.dependencies, ...pkg.devDependencies })) {
  if (/^@supabase\//i.test(name)) {
    failures.push(`Remove provider dependency: ${name}`);
  }
}
for (const path of ['supabase', 'src/integrations/supabase', 'src/lib/mcp']) {
  if (filesIn(join(root, path)).length) failures.push(`Remove obsolete integration files: ${path}`);
}
if (existsSync(join(root, '.env'))) failures.push('A static site must not require a tracked .env file.');
for (const path of ['src/contexts/LanguageContext.tsx', 'src/components/LanguageToggle.tsx']) {
  if (existsSync(join(root, path))) failures.push(`Remove obsolete language selection: ${path}`);
}

const html = readFileSync(join(root, 'index.html'), 'utf8');
if (!/<html\b[^>]*\blang=["']he["'][^>]*\bdir=["']rtl["']/i.test(html)) {
  failures.push('The document must declare Hebrew content and right-to-left direction.');
}

const files = [...filesIn(join(root, 'src')), ...filesIn(join(root, 'public')), join(root, 'index.html'), join(root, 'vite.config.ts')];
for (const path of files) {
  if (!sourceExtensions.has(extname(path)) || !existsSync(path)) continue;
  const text = readFileSync(path, 'utf8');
  if (/@supabase\/|https?:\/\/[^\s"'`<>]*supabase\.(?:co|com)/i.test(text)) {
    failures.push(`Provider reference remains: ${path.slice(root.length + 1)}`);
  }
  if (/['"]\/(?:admin|auth)(?:[/'"])/i.test(text)) failures.push(`Private route remains: ${path.slice(root.length + 1)}`);
  if (/LanguageContext|LanguageProvider|LanguageToggle|useLanguage|setLanguage|Select language|[?&]lang=|\bhreflang\s*=/i.test(text)) {
    failures.push(`Legacy language selection remains: ${path.slice(root.length + 1)}`);
  }
  if (/(?:localStorage|sessionStorage)\s*\.\s*(?:getItem|setItem)\s*\(\s*["'](?:language|lang|locale|site-lang)["']/i.test(text)) {
    failures.push(`Language preference storage remains: ${path.slice(root.length + 1)}`);
  }
  if (!/\.[jt]sx?$/.test(path)) continue;
  for (const match of text.matchAll(/(?:from\s*|import\s*\(\s*|import\s*)['"]([^'"]+)['"]/g)) {
    const specifier = match[1].split('?')[0];
    if (!specifier.startsWith('.') && !specifier.startsWith('@/')) continue;
    const base = specifier.startsWith('@/') ? resolve(root, 'src', specifier.slice(2)) : resolve(dirname(path), specifier);
    const candidates = [base, ...['.ts', '.tsx', '.js', '.jsx', '.json', '/index.ts', '/index.tsx', '/index.js'].map(extension => base + extension)];
    if (!candidates.some(candidate => existsSync(candidate) && statSync(candidate).isFile())) {
      failures.push(`Unresolved local import in ${path.slice(root.length + 1)}: ${specifier}`);
    }
  }
}

const toolbar = readFileSync(join(root, 'src/components/TopToolbar.tsx'), 'utf8');
const appearanceMenu = toolbar.match(/<nav id="mobile-navigation"[^>]*hidden=\{!menuOpen\}[^>]*>([\s\S]*?)<\/nav>/);
if ((toolbar.match(/<AppearanceSelect\s*\/>/g) || []).length !== 1 || !appearanceMenu?.[1].includes('<AppearanceSelect />')) {
  failures.push('The display selector must be mounted once inside the initially closed menu.');
}

const palette = readFileSync(join(root, 'src/atelier.css'), 'utf8').split('/* Shared Osher dark chrome')[1] || '';
for (const entry of [
  '--atelier-cream: #111827', '--atelier-dark-surface: #1c2638', '--atelier-dark-menu: #172032',
  '--atelier-ink: #edf1fa', '--atelier-muted: #b9c5dc', '--atelier-wine: #a5b8ff',
  '--atelier-dark-line: #42506a', '--atelier-dark-line-strong: #61718f',
  '--atelier-order-accent: #f1bac7', '--atelier-dark-action: #71364c',
]) if (!palette.includes(entry + ';')) failures.push('Unexpected dark appearance token: ' + entry);

// Appearance remains opt-in, survives restricted storage, and follows the device only when selected.
if (normalizeAppearance(null) !== 'light' || normalizeAppearance('unknown') !== 'light' ||
    resolveAppearance('light', true) !== 'light' || resolveAppearance('dark', false) !== 'dark' ||
    resolveAppearance('system', false) !== 'light' || resolveAppearance('system', true) !== 'dark' ||
    storedAppearance(() => 'dark') !== 'dark' || storedAppearance(() => 'system') !== 'system' ||
    storedAppearance(() => { throw new Error('restricted storage'); }) !== 'light') {
  failures.push('Appearance default, preference parsing, or system mode is incorrect.');
}

if (!html.includes('<meta name="theme-color" content="#faf6ee" />')) {
  failures.push('The initial light browser theme color changed.');
}

const appliedTheme = {};
const appearanceDataset = {};
let systemDark = false;
globalThis.window = { matchMedia: () => ({ matches: systemDark }) };
globalThis.document = {
  documentElement: { dataset: appearanceDataset },
  querySelector: selector => ({
    setAttribute: (attribute, value) => { appliedTheme[selector + attribute] = value; },
  }),
};
try {
  for (const [preference, system, theme, color] of [
    ['dark', false, 'dark', '#111827'],
    ['light', true, 'light', '#faf6ee'],
    ['system', true, 'dark', '#111827'],
    ['system', false, 'light', '#faf6ee'],
  ]) {
    systemDark = system;
    applyAppearance(preference);
    if (appearanceDataset.theme !== theme ||
        appliedTheme['meta[name="color-scheme"]content'] !== theme ||
        appliedTheme['meta[name="theme-color"]content'] !== color) {
      failures.push('Incorrect browser theme for ' + preference + '/' + system);
    }
  }
} finally {
  delete globalThis.window;
  delete globalThis.document;
}

if (failures.length) {
  console.error(failures.join('\n'));
  process.exitCode = 1;
} else {
  console.log('Static site checks passed: Hebrew-only content setup, no language selector, provider SDKs, private routes, or unresolved local imports.');
}
