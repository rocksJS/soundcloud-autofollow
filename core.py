"""Логика SoundCloud Unfollow: OAuth 2.1 + PKCE и работа с API.

Используются только официальные эндпоинты SoundCloud:
  GET    /me
  GET    /me/followings
  DELETE /me/followings/{user_urn}
"""

from __future__ import annotations

import base64
import errno
import hashlib
import html
import http.server
import json
import queue
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

API_BASE = "https://api.soundcloud.com"
AUTH_BASE = "https://secure.soundcloud.com"
USER_AGENT = "sc-unfollow-gui/1.0"

Log = Callable[[str], None]


class SoundCloudError(Exception):
    """Ошибка SoundCloud или сети."""


class AuthError(SoundCloudError):
    """Ошибка авторизации/токена."""


class Cancelled(Exception):
    """Операция отменена пользователем."""


# --------------------------------------------------------------------- HTTP


def _http(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
    timeout: float = 30,
) -> tuple[int, dict[str, str], str]:
    data = urllib.parse.urlencode(form).encode("utf-8") if form is not None else None
    all_headers = {"Accept": "application/json; charset=utf-8", "User-Agent": USER_AGENT}
    if form is not None:
        all_headers["Content-Type"] = "application/x-www-form-urlencoded"
    if headers:
        all_headers.update(headers)

    request = urllib.request.Request(url, data=data, headers=all_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace") if error.fp else ""
        return error.code, dict(error.headers.items()) if error.headers else {}, body
    except urllib.error.URLError as error:
        raise SoundCloudError(f"Нет соединения с SoundCloud: {error.reason}") from error
    except (TimeoutError, OSError) as error:
        raise SoundCloudError(f"Сетевая ошибка: {error}") from error


def _header(headers: dict[str, str], name: str) -> str | None:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(value)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return max(0.0, (moment - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _error_text(body: str) -> str:
    try:
        data = json.loads(body)
        if isinstance(data, dict):
            for key in ("error_description", "message", "error"):
                value = data.get(key)
                if isinstance(value, str) and value:
                    return value
    except ValueError:
        pass
    return (body or "").strip()[:300]


def interruptible_sleep(seconds: float, cancelled: Callable[[], bool] | None = None) -> None:
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        if cancelled and cancelled():
            raise Cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.1, remaining))


# ------------------------------------------------------------------ клиент


class SoundCloudClient:
    """Клиент API SoundCloud с OAuth 2.1 (Authorization Code + PKCE)."""

    def __init__(
        self,
        client_id: str = "",
        client_secret: str = "",
        tokens: dict | None = None,
        on_tokens: Callable[[dict], None] | None = None,
    ):
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.tokens: dict = dict(tokens) if tokens else {}
        self.on_tokens = on_tokens

    # ---- OAuth ---------------------------------------------------------

    def _save(self, tokens: dict) -> None:
        self.tokens = tokens
        if self.on_tokens:
            self.on_tokens(dict(tokens))

    def _token_request(self, form: dict[str, str]) -> dict:
        status, _headers, body = _http("POST", f"{AUTH_BASE}/oauth/token", form=form)
        if not 200 <= status < 300:
            raise AuthError(f"SoundCloud отклонил авторизацию ({status}): {_error_text(body)}")
        try:
            data = json.loads(body)
        except ValueError as error:
            raise AuthError("Некорректный ответ сервера авторизации SoundCloud") from error
        if not isinstance(data, dict) or not data.get("access_token"):
            raise AuthError("В ответе сервера авторизации нет access_token")
        data["expires_at"] = int(time.time() * 1000) + int(data.get("expires_in") or 3600) * 1000
        self._save(data)
        return data

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> dict:
        if not self.client_id or not self.client_secret:
            raise AuthError("Не заданы Client ID и/или Client Secret")
        return self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
                "code": code,
            }
        )

    def refresh(self) -> dict:
        current = self.tokens
        refresh_token = current.get("refresh_token")
        if not refresh_token:
            raise AuthError("Нет refresh-токена — выполните вход через SoundCloud")
        if not self.client_id or not self.client_secret:
            raise AuthError("Не заданы Client ID и/или Client Secret")
        try:
            return self._token_request(
                {
                    "grant_type": "refresh_token",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": refresh_token,
                }
            )
        except AuthError as error:
            raise AuthError(
                f"Не удалось обновить токен: {error}. Выполните вход через SoundCloud заново."
            ) from error

    def access_token(self) -> str:
        current = self.tokens
        if not current.get("access_token"):
            raise AuthError("Вы ещё не вошли в аккаунт — нажмите «Войти через SoundCloud»")
        expires_at = int(current.get("expires_at") or 0)
        if not expires_at or int(time.time() * 1000) > expires_at - 60_000:
            self.refresh()
        return str(self.tokens["access_token"])

    # ---- API -----------------------------------------------------------

    def request(
        self,
        method: str,
        path_or_url: str,
        *,
        retries: int = 5,
        log: Log | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> tuple[int, str]:
        if path_or_url.startswith(("http://", "https://")):
            url = path_or_url
        else:
            url = API_BASE + (path_or_url if path_or_url.startswith("/") else "/" + path_or_url)

        unauthorized_retried = False
        attempt = 0
        while True:
            if cancelled and cancelled():
                raise Cancelled()
            attempt += 1
            token = self.access_token()
            status, headers, body = _http(method, url, headers={"Authorization": f"OAuth {token}"})

            if status == 401 and not unauthorized_retried:
                unauthorized_retried = True
                self.refresh()
                continue

            if (status == 429 or status >= 500) and attempt <= retries:
                if status == 429:
                    wait = _retry_after_seconds(_header(headers, "Retry-After"))
                    if wait is None:
                        wait = min(60.0, float(2 ** (attempt - 1)))
                else:
                    wait = min(60.0, float(2 ** (attempt - 1)))
                if log:
                    log(f"  {status} — ждём {wait:.1f} с и повторяем запрос…")
                interruptible_sleep(wait, cancelled)
                continue

            return status, body

    def me(self, *, log: Log | None = None, cancelled: Callable[[], bool] | None = None) -> dict:
        status, body = self.request("GET", "/me", log=log, cancelled=cancelled)
        if status != 200:
            raise SoundCloudError(f"Не удалось получить данные аккаунта ({status}): {_error_text(body)}")
        try:
            data = json.loads(body)
        except ValueError as error:
            raise SoundCloudError("Некорректный ответ /me") from error
        if not isinstance(data, dict):
            raise SoundCloudError("Некорректный ответ /me")
        return data

    def _paginated_users(
        self,
        path: str,
        what: str,
        *,
        log: Log | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> list[dict]:
        """Загружает коллекцию пользователей с пагинацией (collection/next_href или массив)."""
        users: dict[str, dict] = {}
        limit = 200
        next_url = f"{path}?limit={limit}&linked_partitioning=true"
        offset = 0
        seen_urls: set[str] = set()

        while next_url:
            if cancelled and cancelled():
                raise Cancelled()
            if next_url in seen_urls:
                break
            seen_urls.add(next_url)

            status, body = self.request("GET", next_url, log=log, cancelled=cancelled)
            if status != 200:
                raise SoundCloudError(f"Не удалось получить {what} ({status}): {_error_text(body)}")
            try:
                payload = json.loads(body)
            except ValueError as error:
                raise SoundCloudError(f"Некорректный ответ: {what}") from error

            if isinstance(payload, list):
                collection = payload
            elif isinstance(payload, dict):
                collection = payload.get("collection") or []
            else:
                collection = []

            before = len(users)
            for user in collection:
                if isinstance(user, dict):
                    key = str(user.get("id") or user.get("urn") or "")
                    if key:
                        users[key] = user

            if isinstance(payload, list):
                # Сервер проигнорировал linked_partitioning — листаем через offset
                if len(collection) < limit or len(users) == before:
                    break
                offset += len(collection)
                next_url = f"{path}?limit={limit}&offset={offset}"
            else:
                href = payload.get("next_href") if isinstance(payload, dict) else None
                if not href:
                    break
                next_url = str(href)

        return list(users.values())

    def followings(
        self, *, log: Log | None = None, cancelled: Callable[[], bool] | None = None
    ) -> list[dict]:
        return self._paginated_users("/me/followings", "список подписок", log=log, cancelled=cancelled)

    def related(
        self,
        user: dict,
        *,
        log: Log | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> list[dict]:
        """Рекомендации пользователей для подписки: GET /users/{user_urn}/related."""
        urn = user.get("urn") or user.get("id")
        if not urn:
            raise SoundCloudError("Не удалось определить URN аккаунта для рекомендаций")
        encoded = urllib.parse.quote(str(urn), safe=":")
        return self._paginated_users(
            f"/users/{encoded}/related",
            "рекомендации пользователей",
            log=log,
            cancelled=cancelled,
        )

    def follow(
        self,
        user: dict,
        *,
        log: Log | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> tuple[int, str]:
        urn = user.get("urn") or user.get("id")
        if not urn:
            raise SoundCloudError("У пользователя нет id/urn")
        encoded = urllib.parse.quote(str(urn), safe=":")
        return self.request("PUT", f"/me/followings/{encoded}", log=log, cancelled=cancelled)

    def unfollow(
        self,
        user: dict,
        *,
        log: Log | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> tuple[int, str]:
        urn = user.get("urn") or user.get("id")
        if not urn:
            raise SoundCloudError("У пользователя нет id/urn")
        # Двоеточия в URN оставляем как есть: soundcloud:users:123
        encoded = urllib.parse.quote(str(urn), safe=":")
        return self.request("DELETE", f"/me/followings/{encoded}", log=log, cancelled=cancelled)


# ------------------------------------------------------------ OAuth-логин


def _page(title: str, text: str) -> str:
    return (
        "<!doctype html><html lang=\"ru\"><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title>"
        "<body style=\"font-family:system-ui,sans-serif;max-width:560px;margin:80px auto;padding:0 20px\">"
        f"<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p></body></html>"
    )


def perform_login(
    client: SoundCloudClient,
    redirect_uri: str,
    *,
    log: Log | None = None,
    cancelled: Callable[[], bool] | None = None,
    timeout: float = 300.0,
    open_browser: bool = True,
) -> dict:
    """Полный OAuth-поток: локальный callback-сервер, браузер, обмен code на токен."""
    if not client.client_id or not client.client_secret:
        raise AuthError("Укажите Client ID и Client Secret")

    redirect_uri = (redirect_uri or "").strip()
    parsed = urllib.parse.urlsplit(redirect_uri)
    if parsed.scheme != "http" or not parsed.hostname:
        raise SoundCloudError(
            "Redirect URI должен быть вида http://localhost:3000/callback — "
            "локальный HTTP-адрес, указанный в настройках приложения SoundCloud"
        )
    host = parsed.hostname
    port = parsed.port or 80
    callback_path = parsed.path or "/"

    state = secrets.token_urlsafe(16)
    verifier = secrets.token_urlsafe(48)
    challenge = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(challenge).decode("ascii").rstrip("=")

    auth_params = {
        "client_id": client.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    auth_url = f"{AUTH_BASE}/authorize?{urllib.parse.urlencode(auth_params)}"

    result_queue: "queue.Queue[tuple[str, str | None]]" = queue.Queue()

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def _send(self, status: int, body: str) -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802 - имя метода из http.server
            request = urllib.parse.urlsplit(self.path)
            if request.path != callback_path:
                self._send(404, _page("Не найдено", "Это не адрес возврата OAuth."))
                return

            params = urllib.parse.parse_qs(request.query)

            def one(name: str) -> str | None:
                values = params.get(name)
                return values[0] if values else None

            error = one("error")
            description = one("error_description")
            if error:
                message = f"SoundCloud вернул ошибку: {error}"
                if description:
                    message += f" ({description})"
                result_queue.put(("error", message))
                self._send(400, _page("Ошибка входа", message))
                return

            if one("state") != state:
                message = "Параметр state не совпадает. Попробуйте войти ещё раз."
                result_queue.put(("error", message))
                self._send(400, _page("Ошибка входа", message))
                return

            code = one("code")
            if not code:
                message = "В ответе SoundCloud нет параметра code."
                result_queue.put(("error", message))
                self._send(400, _page("Ошибка входа", message))
                return

            try:
                client.exchange_code(code, verifier, redirect_uri)
            except Exception as exc:  # noqa: BLE001 - показываем пользователю
                result_queue.put(("error", f"Не удалось получить токен: {exc}"))
                self._send(
                    500,
                    _page("Ошибка входа", "Не удалось обменять code на токен. Подробности в окне программы."),
                )
                return

            result_queue.put(("ok", None))
            self._send(200, _page("Готово", "Вход выполнен, токен сохранён. Эту вкладку можно закрыть."))

        def log_message(self, fmt: str, *args) -> None:  # noqa: A003
            pass

    try:
        server = http.server.HTTPServer((host, port), CallbackHandler)
    except OSError as exc:
        busy = getattr(exc, "winerror", None) == 10048 or exc.errno == errno.EADDRINUSE
        if busy:
            raise SoundCloudError(
                f"Порт {port} занят. Закройте программу, которая его использует, "
                "или поменяйте Redirect URI в настройках (и в приложении SoundCloud)."
            ) from exc
        raise SoundCloudError(f"Не удалось запустить локальный сервер на {host}:{port}: {exc}") from exc

    server.timeout = 0.5
    try:
        if log:
            log("Открываю браузер для входа в SoundCloud. Если страница не открылась, скопируйте ссылку:")
            log(auth_url)
        if open_browser:
            try:
                webbrowser.open(auth_url)
            except Exception:  # noqa: BLE001 - не критично, ссылка уже в журнале
                pass

        outcome: tuple[str, str | None] | None = None
        deadline = time.monotonic() + timeout
        while outcome is None:
            if cancelled and cancelled():
                raise Cancelled()
            server.handle_request()
            try:
                outcome = result_queue.get_nowait()
            except queue.Empty:
                pass
            if outcome is None and time.monotonic() > deadline:
                raise AuthError("Время ожидания входа истекло (5 минут). Попробуйте ещё раз.")
    finally:
        server.server_close()

    kind, message = outcome
    if kind == "error":
        raise AuthError(message or "Ошибка входа")
    if log:
        log("Вход выполнен, токен сохранён.")
    return client.tokens


# -------------------------------------------------------- whitelist и ключи


def normalize_keep(value: str) -> str:
    text = (value or "").strip().lower()
    if not text or text.startswith("#"):
        return ""
    text = text.lstrip("@")
    text = re.sub(r"^https?://(www\.)?soundcloud\.com/", "", text)
    text = re.split(r"[/?#]", text)[0]
    return text


def user_keys(user: dict) -> set[str]:
    keys: set[str] = set()
    for field in ("id", "urn", "permalink", "username"):
        value = user.get(field)
        if value is not None:
            keys.add(str(value).lower())
    return keys


def is_kept(user: dict, keep: set[str] | list[str]) -> bool:
    return bool(user_keys(user) & set(keep))


def keep_key(user: dict) -> str:
    return normalize_keep(str(user.get("permalink") or user.get("username") or user.get("id") or ""))


def add_keep(user: dict, keep: list[str]) -> None:
    key = keep_key(user)
    if key and key not in keep and not is_kept(user, keep):
        keep.append(key)


def remove_keep(user: dict, keep: list[str]) -> None:
    keys = user_keys(user)
    keep[:] = [entry for entry in keep if entry not in keys]


def parse_credentials(text: str) -> tuple[str, str]:
    """Вытаскивает client_id и client_secret из вывода sc-api-auth или JSON."""
    raw = (text or "").strip().lstrip("\ufeff")
    if not raw:
        return "", ""
    client_id = ""
    client_secret = ""
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if isinstance(data, dict):
        client_id = str(data.get("client_id") or data.get("clientId") or "").strip()
        client_secret = str(data.get("client_secret") or data.get("clientSecret") or "").strip()

    if not client_id:
        match = re.search(r"client_id\s*[=:]\s*[\"']?([^\s\"'&,}]+)", raw)
        if match:
            client_id = match.group(1)
    if not client_secret:
        match = re.search(r"client_secret\s*[=:]\s*[\"']?([^\s\"'&,}]+)", raw)
        if match:
            client_secret = match.group(1)
    return client_id, client_secret
