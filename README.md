# SoundCloud Autofollow

Автоматическая подписка на рекомендованных исполнителей SoundCloud через официальный API.

![Вкладка «Подписки» — рекомендации](docs/screenshot.png)

Скачать: [SoundCloud Autofollow](https://github.com/rocksJS/soundcloud-autofollow/releases/latest)

*Вкладка «Подписки»: рекомендации пользователей, на которых можно подписаться.*

![Вкладка «Отписка» — подписки и whitelist](docs/screenshot-unfollow.png)

*Вкладка «Отписка»: текущие подписки, whitelist, пауза и запуск отписки.*

*На скриншотах — демонстрационные данные: вымышленные Client ID, ключ и аккаунт `demo_artist`.*

Есть два варианта:

- **Графический интерфейс (tkinter)** в стиле GitHub Video Vault — основной: поля для Client ID и ключа (Client Secret), кнопка «Вставить ключ из буфера», две вкладки — «Подписки» (рекомендации для подписки) и «Отписка» (список подписок, whitelist, пробный прогон, журнал и прогресс). Для Windows есть готовый `sc-unfollow.exe`, не требующий установленного Python.
- **Консольный CLI на Node.js** — лёгкая альтернатива для терминала (только отписка).

## Требования

- Аккаунт SoundCloud с подпиской **Artist Pro** и зарегистрированное приложение
- Для готового **`sc-unfollow.exe`** (Windows): ничего дополнительно устанавливать не нужно — Python уже встроен
- Для запуска GUI из исходников: Python 3.10+ с tkinter (на Windows — стандартный Python с [python.org](https://www.python.org), галочка tcl/tk)
- Для CLI: Node.js 18+ (зависимостей нет)

## 1. Получить Client ID и Client Secret

На странице [Get an API key](https://developers.soundcloud.com/docs/api/register-app) описан рекомендуемый способ:

```bash
curl -fsSL https://raw.githubusercontent.com/soundcloud/api/master/scripts/sc-api-auth.mjs | node --input-type=module - --remote --name "SoundCloud Autofollow" --description "Auto-follow recommended artists" --website "https://example.com"
```

Откройте выданную ссылку `https://secure.soundcloud.com/activate/...`, подтвердите доступ и скопируйте **Client ID** и **Client Secret** из терминала (или сразу скопируйте весь вывод).

Альтернатива: создать приложение вручную на [soundcloud.com/you/apps](https://soundcloud.com/you/apps).

## 2. Запуск GUI (Windows)

### Вариант А — готовый exe (Python не нужен)

1. Скачайте `sc-unfollow.exe` со страницы [Releases](https://github.com/rocksJS/soundcloud-autofollow/releases/latest).
2. Запустите двойным кликом (Windows может показать предупреждение SmartScreen для неподписанного exe — «Подробнее» → «Выполнить в любом случае»).

### Вариант Б — из исходников

Двойной клик по **`run.bat`** — он запустит `dist\sc-unfollow.exe` или `sc-unfollow.exe`, если они лежат рядом, иначе `pyw`/`py app.py`. Нужен установленный Python 3.10+ с tkinter.

### Использование

1. Вставьте **Client ID** в поле «Client ID».
2. Скопируйте вывод `sc-api-auth` в буфер обмена и нажмите **«Вставить ключ из буфера»** — программа сама найдёт `client_id` и `client_secret` (поддерживаются строки `client_id=...` / `client_secret=...` и JSON) и заполнит оба поля. Либо впишите Client Secret вручную в поле «Ключ (Client Secret)».
3. Проверьте **Redirect URI** — по умолчанию `http://localhost:3000/callback`. Он должен **точно совпадать** с Redirect URI приложения в настройках на `soundcloud.com/you/apps` (включая порт и путь).
4. Нажмите **«Войти через SoundCloud»** — откроется браузер; после подтверждения токены сохранятся, и списки загрузятся автоматически.
5. Вкладка **«Подписки»** — кого можно автоматически зафолловить:
   - список рекомендаций SoundCloud (официальный метод `GET /users/{user_urn}/related` — связанные артисты; отдельного публичного эндпоинта для веб-ленты «Who to follow» в API нет), уже подписанные исключены;
   - выберите одного или нескольких пользователей и нажмите «Подписаться на выбранных» или «Подписаться на всех» — с подтверждением, паузой и обработкой лимитов;
   - после успешной подписки пользователи переходят в список подписок на вкладке «Отписка».
6. Вкладка **«Отписка»**:
   - список ваших подписок: двойной клик по строке или кнопки «Не отписывать выбранных» / «Отписывать выбранных» управляют whitelist;
   - «Пробный прогон» — показывает в журнале, кого затронет отписка, ничего не удаляя;
   - «Отписаться от всех…» — спрашивает подтверждение и запускает отписку;
   - пауза по умолчанию 1500 мс (общая для подписки и отписки), «Максимум за запуск» (0 — все) ограничивает число отписок за один раз;
   - отмена — кнопкой «Отмена» или закрытием окна; после остановки нажмите «Обновить списки» и запустите снова, чтобы продолжить с оставшихся.

Настройки, whitelist и токены хранятся в `%APPDATA%\SoundCloudUnfollow\config.json`. Client Secret и OAuth-токены на Windows шифруются через DPAPI (привязаны к учётной записи Windows). Галочка «Запомнить» отвечает за сохранение Client Secret и сессии: если её снять, после перезапуска ключ и токены придётся ввести/получить заново.

На других ОС запуск: `python app.py` (или `python3 app.py`) из папки `sc-unfollow`.

## 3. Консольный вариант (Node.js)

Файлы `auth.mjs`, `unfollow.mjs`, `lib.mjs`; меню для Windows — `run-cli.bat`.

Скопируйте `.env.example` в `.env` и заполните:

```env
SC_CLIENT_ID=ваш_client_id
SC_CLIENT_SECRET=ваш_client_secret
SC_REDIRECT_URI=http://localhost:3000/callback
```

```bash
node auth.mjs                       # войти (OAuth + PKCE)
node unfollow.mjs list              # список подписок
node unfollow.mjs unfollow          # пробный прогон, ничего не удаляет
node unfollow.mjs unfollow --apply  # отписаться (спросит yes)
```

Опции `unfollow`: `--apply`, `--yes`, `--keep a,b,c`, `--keep-file FILE`, `--delay MS`, `--max N`. Whitelist для CLI — файл `keep.txt` (по одному username/permalink/ID/URN/ссылке в строке). Токены CLI хранятся в `.tokens.json` (в `.gitignore`).

## Как это работает и насколько это безопасно

- Используются только официальные эндпоинты: `GET /me`, `GET /me/followings`, `PUT /me/followings/{user_urn}`, `DELETE /me/followings/{user_urn}`, `GET /users/{user_urn}/related`, OAuth 2.1 Authorization Code + PKCE.
- Сначала список подписок загружается целиком, потом идут удаления — пагинация не «съезжает».
- Запросы идут последовательно с паузой. Общий лимит SoundCloud — порядка 100 запросов/мин на приложение; при `429` программа ждёт `Retry-After` и повторяет запрос, при `5xx` — повторяет с нарастающей паузой.
- Access-токен живёт около часа и обновляется автоматически; `refresh_token` одноразовый, новая пара сразу сохраняется.
- `404`/`422` при удалении считаются пропуском («уже не подписан»), а не ошибкой.
- Действие необратимо: вернуть подписку можно только вручную в SoundCloud.

## Структура

```text
sc-unfollow/
├─ app.py             точка входа GUI
├─ gui.py             интерфейс tkinter (в стиле ghvault)
├─ core.py            OAuth 2.1 + PKCE, API-клиент, whitelist, разбор ключа
├─ config.py          настройки в %APPDATA%, шифрование секретов через DPAPI
├─ run.bat            запуск GUI на Windows: exe, иначе Python
├─ build.bat          сборка sc-unfollow.exe через PyInstaller
├─ docs/screenshot.png          скриншот вкладки «Подписки» (демо-данные)
├─ docs/screenshot-unfollow.png скриншот вкладки «Отписка» (демо-данные)
├─ auth.mjs           CLI: OAuth-вход
├─ unfollow.mjs       CLI: list / unfollow
├─ lib.mjs            CLI: токены, API-клиент с ретраями
├─ run-cli.bat        меню консольного варианта на Windows
├─ keep.txt           шаблон whitelist для CLI
├─ .env.example       шаблон настроек для CLI
├─ LICENSE            MIT
└─ package.json       npm-скрипты CLI (login, list, dry, unfollow)
```

## Сборка exe

```bat
build.bat
```

Или вручную:

```bat
py -m pip install pyinstaller
py -m PyInstaller --noconsole --onefile --name sc-unfollow app.py
```

Результат — `dist\sc-unfollow.exe` (один файл, Python внутри).

## Если что-то пошло не так

- **«Укажите Client ID / ключ»** — заполните поля или нажмите «Вставить ключ из буфера».
- **`redirect_uri mismatch`** — Redirect URI в поле и в настройках приложения должны совпадать посимвольно.
- **«Порт 3000 занят»** — закройте программу на этом порту или поменяйте Redirect URI (и в приложении SoundCloud).
- **Много `429`** — увеличьте паузу до 2500 мс.
- **«Не удалось обновить токен»** — нажмите «Войти через SoundCloud» заново.
- **Ошибка входа в браузере** — подробности в журнале программы; можно скопировать ссылку из журнала и открыть вручную.
