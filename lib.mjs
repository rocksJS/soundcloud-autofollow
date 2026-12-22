import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = path.dirname(fileURLToPath(import.meta.url));
export const API_BASE = 'https://api.soundcloud.com';
export const AUTH_BASE = 'https://secure.soundcloud.com';

const TOKENS_FILE = path.join(ROOT, '.tokens.json');

export function die(message) {
  console.error(`\nОшибка: ${message}\n`);
  process.exit(1);
}

/** Загружает .env из папки проекта, не перезаписывая уже заданные переменные. */
export function loadEnv() {
  const file = path.join(ROOT, '.env');
  if (!fs.existsSync(file)) return;
  for (const raw of fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const m = line.match(/^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/);
    if (!m) continue;
    let value = m[2].trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    if (process.env[m[1]] === undefined) process.env[m[1]] = value;
  }
}

export function getCredentials() {
  loadEnv();
  const clientId = process.env.SC_CLIENT_ID;
  const clientSecret = process.env.SC_CLIENT_SECRET;
  const redirectUri = process.env.SC_REDIRECT_URI || 'http://localhost:3000/callback';
  if (!clientId || !clientSecret) {
    die(
      'не заданы SC_CLIENT_ID и/или SC_CLIENT_SECRET.\n' +
        'Скопируйте .env.example в .env и впишите credentials приложения.'
    );
  }
  return { clientId, clientSecret, redirectUri };
}

export function readTokens() {
  if (!fs.existsSync(TOKENS_FILE)) return null;
  try {
    return JSON.parse(fs.readFileSync(TOKENS_FILE, 'utf8').replace(/^\uFEFF/, ''));
  } catch {
    die('не удалось прочитать .tokens.json — выполните вход заново: node auth.mjs');
  }
}

export function saveTokens(tokenResponse) {
  const tokens = {
    ...tokenResponse,
    expires_at: Date.now() + Number(tokenResponse.expires_in ?? 3600) * 1000,
  };
  fs.writeFileSync(TOKENS_FILE, JSON.stringify(tokens, null, 2), { mode: 0o600 });
  return tokens;
}

let tokens = null;
let refreshPromise = null;

function currentTokens() {
  if (!tokens) tokens = readTokens();
  return tokens;
}

export async function refreshTokens() {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    const current = currentTokens();
    if (!current?.refresh_token) {
      die('нет refresh-токена. Выполните вход заново: node auth.mjs');
    }
    const { clientId, clientSecret } = getCredentials();
    const res = await fetch(`${AUTH_BASE}/oauth/token`, {
      method: 'POST',
      headers: {
        Accept: 'application/json; charset=utf-8',
        'Content-Type': 'application/x-www-form-urlencoded',
      },
      body: new URLSearchParams({
        grant_type: 'refresh_token',
        client_id: clientId,
        client_secret: clientSecret,
        refresh_token: current.refresh_token,
      }),
    });
    if (!res.ok) {
      const text = await res.text();
      die(
        `не удалось обновить токен (${res.status}): ${text}\n` +
          'Скорее всего, токен отозван или истёк — выполните вход заново: node auth.mjs'
      );
    }
    const data = await res.json();
    // refresh_token одноразовый: обязательно сохраняем новую пару сразу
    tokens = saveTokens(data);
    return tokens;
  })().finally(() => {
    refreshPromise = null;
  });
  return refreshPromise;
}

export async function getAccessToken() {
  const current = currentTokens();
  if (!current?.access_token) {
    die('вы ещё не вошли в аккаунт. Выполните: node auth.mjs');
  }
  // небольшой запас, чтобы не получить 401 посреди операции
  if (!current.expires_at || Date.now() > current.expires_at - 60_000) {
    await refreshTokens();
  }
  return currentTokens().access_token;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function retryAfterMs(header) {
  if (!header) return null;
  const seconds = Number(header);
  if (Number.isFinite(seconds)) return Math.max(0, seconds * 1000);
  const date = Date.parse(header);
  if (Number.isFinite(date)) return Math.max(0, date - Date.now());
  return null;
}

/**
 * Запрос к API SoundCloud с OAuth-токеном.
 * Автоматически обновляет токен при 401, повторяет при 429/5xx.
 */
export async function api(url, { method = 'GET', retries = 5, onWait } = {}) {
  const fullUrl = /^https?:\/\//.test(url)
    ? url
    : `${API_BASE}${url.startsWith('/') ? '' : '/'}${url}`;

  let unauthorizedRetried = false;

  for (let attempt = 1; ; attempt++) {
    const token = await getAccessToken();
    const res = await fetch(fullUrl, {
      method,
      headers: {
        Accept: 'application/json; charset=utf-8',
        Authorization: `OAuth ${token}`,
      },
    });

    if (res.status === 401 && !unauthorizedRetried) {
      unauthorizedRetried = true;
      await res.body?.cancel();
      await refreshTokens();
      continue;
    }

    if ((res.status === 429 || res.status >= 500) && attempt <= retries) {
      const waitMs =
        (res.status === 429 ? retryAfterMs(res.headers.get('retry-after')) : null) ??
        Math.min(60_000, 2 ** (attempt - 1) * 1000);
      await res.body?.cancel();
      onWait?.(waitMs, res.status);
      await sleep(waitMs);
      continue;
    }

    return res;
  }
}

/** Возвращает массив пользователей, на которых подписан текущий аккаунт. */
export async function fetchFollowings() {
  const users = new Map();
  const limit = 200;
  let next = `/me/followings?limit=${limit}&linked_partitioning=true`;
  let offset = 0;
  const seenPages = new Set();

  while (next) {
    if (seenPages.has(next)) break;
    seenPages.add(next);
    const res = await api(next);
    if (!res.ok) {
      const text = await res.text();
      die(`не удалось получить список подписок (${res.status}): ${text}`);
    }
    const body = await res.json();
    const collection = Array.isArray(body) ? body : body.collection ?? [];
    const before = users.size;
    for (const u of collection) users.set(String(u.id ?? u.urn), u);

    if (Array.isArray(body)) {
      // Сервер проигнорировал linked_partitioning — листаем через offset
      if (collection.length < limit || users.size === before) break;
      offset += collection.length;
      next = `/me/followings?limit=${limit}&offset=${offset}`;
    } else {
      const href = body.next_href;
      if (!href) break;
      next = /^https?:\/\//.test(href) ? href : `${API_BASE}${href.startsWith('/') ? '' : '/'}${href}`;
    }
  }

  return [...users.values()];
}
