import http from 'node:http';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { AUTH_BASE, getCredentials, saveTokens, die } from './lib.mjs';

const TIMEOUT_MS = 5 * 60 * 1000;

function openBrowser(url) {
  const platform = process.platform;
  try {
    if (platform === 'win32') {
      spawn('cmd', ['/c', 'start', '', url], { detached: true, stdio: 'ignore' }).unref();
    } else if (platform === 'darwin') {
      spawn('open', [url], { detached: true, stdio: 'ignore' }).unref();
    } else {
      spawn('xdg-open', [url], { detached: true, stdio: 'ignore' }).unref();
    }
  } catch {
    // не критично: ссылку всё равно печатаем в консоль
  }
}

function page(title, text) {
  return `<!doctype html><html lang="ru"><meta charset="utf-8">
<title>${title}</title>
<body style="font-family:system-ui,sans-serif;max-width:560px;margin:80px auto;padding:0 20px">
<h2>${title}</h2><p>${text}</p></body></html>`;
}

async function main() {
  const { clientId, clientSecret, redirectUri } = getCredentials();
  const redirect = new URL(redirectUri);

  const state = crypto.randomBytes(16).toString('hex');
  const verifier = crypto.randomBytes(48).toString('base64url');
  const challenge = crypto.createHash('sha256').update(verifier).digest('base64url');

  const authUrl = new URL(`${AUTH_BASE}/authorize`);
  authUrl.searchParams.set('client_id', clientId);
  authUrl.searchParams.set('redirect_uri', redirectUri);
  authUrl.searchParams.set('response_type', 'code');
  authUrl.searchParams.set('code_challenge', challenge);
  authUrl.searchParams.set('code_challenge_method', 'S256');
  authUrl.searchParams.set('state', state);
  if (process.env.SC_SCOPE) authUrl.searchParams.set('scope', process.env.SC_SCOPE);

  const server = http.createServer();
  let finish;
  const result = new Promise((resolve, reject) => {
    finish = { resolve, reject };
  });

  const timer = setTimeout(() => {
    finish.reject(new Error('время ожидания входа истекло (5 минут)'));
  }, TIMEOUT_MS);

  server.on('request', async (req, res) => {
    const url = new URL(req.url, redirectUri);
    if (url.pathname !== redirect.pathname) {
      res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' }).end('Not found');
      return;
    }

    const send = (status, html) => {
      res.writeHead(status, { 'Content-Type': 'text/html; charset=utf-8' }).end(html);
    };

    try {
      const error = url.searchParams.get('error');
      const errorDescription = url.searchParams.get('error_description');
      if (error) {
        send(400, page('Ошибка входа', `SoundCloud вернул ошибку: ${error} ${errorDescription ?? ''}`));
        finish.reject(new Error(`SoundCloud вернул ошибку: ${error} ${errorDescription ?? ''}`));
        return;
      }
      if (url.searchParams.get('state') !== state) {
        send(400, page('Ошибка', 'Неверный state. Попробуйте войти ещё раз.'));
        finish.reject(new Error('state не совпадает'));
        return;
      }
      const code = url.searchParams.get('code');
      if (!code) {
        send(400, page('Ошибка', 'В ответе нет параметра code.'));
        finish.reject(new Error('в ответе нет code'));
        return;
      }

      const tokenRes = await fetch(`${AUTH_BASE}/oauth/token`, {
        method: 'POST',
        headers: {
          Accept: 'application/json; charset=utf-8',
          'Content-Type': 'application/x-www-form-urlencoded',
        },
        body: new URLSearchParams({
          grant_type: 'authorization_code',
          client_id: clientId,
          client_secret: clientSecret,
          redirect_uri: redirectUri,
          code_verifier: verifier,
          code,
        }),
      });

      const text = await tokenRes.text();
      if (!tokenRes.ok) {
        send(500, page('Ошибка входа', `Не удалось обменять code на токен (${tokenRes.status}). Подробности в терминале.`));
        finish.reject(new Error(`обмен code на токен не удался (${tokenRes.status}): ${text}`));
        return;
      }

      let data;
      try {
        data = JSON.parse(text);
      } catch {
        send(500, page('Ошибка входа', 'Некорректный ответ сервера авторизации.'));
        finish.reject(new Error(`некорректный JSON от token endpoint: ${text}`));
        return;
      }
      if (!data.access_token) {
        send(500, page('Ошибка входа', 'В ответе нет access_token.'));
        finish.reject(new Error(`в ответе нет access_token: ${text}`));
        return;
      }

      saveTokens(data);
      send(200, page('Готово', 'Вход выполнен, токен сохранён в .tokens.json. Эту вкладку можно закрыть.'));
      finish.resolve();
    } catch (err) {
      try {
        send(500, page('Ошибка входа', 'Что-то пошло не так. Подробности в терминале.'));
      } catch {
        // ответ уже отправлен
      }
      finish.reject(err);
    }
  });

  server.on('error', (err) => {
    if (err.code === 'EADDRINUSE') {
      finish.reject(
        new Error(
          `порт ${redirect.port || 80} занят. Закройте программу, которая его использует, ` +
            'или поменяйте SC_REDIRECT_URI (и Redirect URI в настройках приложения).'
        )
      );
    } else {
      finish.reject(err);
    }
  });

  try {
    await new Promise((resolve, reject) => {
      server.once('listening', resolve);
      server.once('error', reject);
      server.listen(Number(redirect.port || 80), redirect.hostname);
    });

    console.log('\nОткройте ссылку и разрешите доступ приложению:\n');
    console.log(authUrl.toString());
    console.log('\nПосле подтверждения вернитесь в терминал.\n');
    openBrowser(authUrl.toString());

    await result;
    console.log('Вход выполнен, токен сохранён.');
    console.log('Дальше:  node unfollow.mjs list');
  } catch (err) {
    die(err.message);
  } finally {
    clearTimeout(timer);
    server.close();
    // закрываем возможные keep-alive соединения, чтобы процесс завершился
    server.closeAllConnections?.();
  }
}

main();
