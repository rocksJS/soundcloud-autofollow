"""Графический интерфейс SoundCloud Unfollow (tkinter), в стиле GitHub Video Vault."""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import core
from config import Config

DEFAULT_REDIRECT = "http://localhost:3000/callback"
DEFAULT_DELAY_MS = 1500


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SoundCloud Unfollow — отписка от подписок")
        self.geometry("980x740")
        self.minsize(860, 640)

        self.cfg = Config()
        keep = [core.normalize_keep(str(x)) for x in self.cfg.data.get("keep", [])]
        self.cfg.data["keep"] = sorted({x for x in keep if x})

        self.messages: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.busy = False
        self.me: dict | None = None
        self.users: list[dict] = []
        self.loaded = False
        self.records: dict[str, dict] = {}
        self._progress_indeterminate = False
        self._filling = False

        self._build_ui()
        self._load_config_into_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)

        if self.cfg.tokens and self.cfg.data.get("client_id") and self.cfg.client_secret:
            self.after(400, lambda: self._refresh_async(silent=True))

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        try:
            ttk.Style(self).theme_use("vista")
        except tk.TclError:
            pass

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=3)
        self.rowconfigure(2, weight=1)

        self._build_settings()
        self._build_notebook()
        self._build_log()
        self._build_status()

    def _build_settings(self) -> None:
        frame = ttk.LabelFrame(self, text="Подключение к SoundCloud")
        frame.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Client ID:").grid(row=0, column=0, sticky="w", padx=(10, 6), pady=6)
        self.client_id_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.client_id_var).grid(row=0, column=1, sticky="ew", pady=6)

        ttk.Label(frame, text="Redirect URI:").grid(row=0, column=2, sticky="e", padx=(12, 6))
        self.redirect_uri_var = tk.StringVar(value=DEFAULT_REDIRECT)
        ttk.Entry(frame, textvariable=self.redirect_uri_var, width=32).grid(
            row=0, column=3, sticky="ew", pady=6, padx=(0, 10)
        )

        ttk.Label(frame, text="Ключ (Client Secret):").grid(row=1, column=0, sticky="w", padx=(10, 6), pady=6)
        self.secret_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.secret_var, show="*").grid(row=1, column=1, sticky="ew", pady=6)

        self.remember_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(frame, text="Запомнить", variable=self.remember_var).grid(
            row=1, column=2, sticky="w", padx=(12, 6)
        )

        self.login_btn = ttk.Button(frame, text="Войти через SoundCloud", command=self._login_async)
        self.login_btn.grid(row=1, column=3, sticky="e", pady=6, padx=(0, 10))

        self.account_var = tk.StringVar(value="Аккаунт: вход не выполнен")
        ttk.Label(frame, textvariable=self.account_var).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 8)
        )

        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=2, columnspan=2, sticky="e", padx=(0, 10), pady=(0, 8))

        self.paste_btn = ttk.Button(buttons, text="Вставить ключ из буфера", command=self._paste_key)
        self.paste_btn.pack(side="left", padx=(0, 6))

        self.refresh_btn = ttk.Button(buttons, text="Обновить список", command=self._refresh_async)
        self.refresh_btn.pack(side="left")

    def _build_notebook(self) -> None:
        notebook = ttk.Notebook(self)
        notebook.grid(row=1, column=0, sticky="nsew", padx=10, pady=4)

        # --- подписки ------------------------------------------------------
        subs = ttk.Frame(notebook)
        notebook.add(subs, text="Подписки")
        subs.columnconfigure(0, weight=1)
        subs.rowconfigure(2, weight=1)

        toolbar = ttk.Frame(subs)
        toolbar.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))

        self.keep_btn = ttk.Button(
            toolbar, text="Не отписывать выбранных", command=lambda: self._set_selected_keep(True)
        )
        self.keep_btn.pack(side="left")

        self.unkeep_btn = ttk.Button(
            toolbar, text="Отписывать выбранных", command=lambda: self._set_selected_keep(False)
        )
        self.unkeep_btn.pack(side="left", padx=8)

        ttk.Label(
            toolbar,
            text="Двойной клик по строке переключает «не отписывать»",
            foreground="#555",
        ).pack(side="left", padx=10)

        self.summary_var = tk.StringVar(value="Подписок: —")
        ttk.Label(subs, textvariable=self.summary_var).grid(
            row=1, column=0, sticky="w", padx=10, pady=(0, 4)
        )

        columns = ("keep", "user", "permalink", "id")
        self.tree = ttk.Treeview(subs, columns=columns, show="headings", selectmode="extended")
        headings = {
            "keep": ("Не отписывать", 110),
            "user": ("Пользователь", 300),
            "permalink": ("Ссылка", 300),
            "id": ("ID", 100),
        }
        for column, (title, width) in headings.items():
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="center" if column in ("keep", "id") else "w")

        tree_scroll = ttk.Scrollbar(subs, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.grid(row=2, column=0, sticky="nsew", padx=(10, 0), pady=(0, 10))
        tree_scroll.grid(row=2, column=1, sticky="ns", padx=(0, 10), pady=(0, 10))
        self.tree.bind("<Double-1>", self._on_tree_double_click)

        # --- отписка -------------------------------------------------------
        unfollow = ttk.Frame(notebook)
        notebook.add(unfollow, text="Отписка")
        unfollow.columnconfigure(1, weight=1)

        ttk.Label(unfollow, text="Пауза между запросами, мс:").grid(
            row=0, column=0, sticky="w", padx=10, pady=(14, 4)
        )
        delay_row = ttk.Frame(unfollow)
        delay_row.grid(row=0, column=1, sticky="w", pady=(14, 4))
        self.delay_var = tk.StringVar(value=str(DEFAULT_DELAY_MS))
        self.delay_spin = ttk.Spinbox(
            delay_row, from_=0, to=60000, increment=100, width=8, textvariable=self.delay_var
        )
        self.delay_spin.pack(side="left")
        ttk.Label(
            delay_row, text="рекомендуется 1500–2500 (лимит API ~100 запросов/мин)", foreground="#555"
        ).pack(side="left", padx=6)

        ttk.Label(unfollow, text="Максимум за запуск (0 — все):").grid(
            row=1, column=0, sticky="w", padx=10, pady=4
        )
        self.max_var = tk.StringVar(value="0")
        self.max_spin = ttk.Spinbox(
            unfollow, from_=0, to=100000, increment=10, width=8, textvariable=self.max_var
        )
        self.max_spin.grid(row=1, column=1, sticky="w", pady=4)

        ttk.Label(unfollow, textvariable=self.summary_var).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=10, pady=(14, 4)
        )

        actions = ttk.Frame(unfollow)
        actions.grid(row=3, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 4))

        self.dry_btn = ttk.Button(actions, text="Пробный прогон", command=self._dry_run)
        self.dry_btn.pack(side="left")

        self.unfollow_btn = ttk.Button(actions, text="Отписаться от всех…", command=self._unfollow_async)
        self.unfollow_btn.pack(side="left", padx=8)

        hint = (
            "Используются официальные методы GET /me/followings и DELETE /me/followings/{user}.\n"
            "Сначала загружается весь список подписок, затем идут запросы с паузой; при 429 программа\n"
            "ждёт Retry-After и повторяет. Отметка «не отписывать» и лимит учитываются при отписке.\n"
            "Действие необратимо: вернуть подписку можно только вручную в SoundCloud."
        )
        ttk.Label(unfollow, text=hint, foreground="#555", justify="left").grid(
            row=4, column=0, columnspan=2, sticky="w", padx=10, pady=(12, 10)
        )

    def _build_log(self) -> None:
        frame = ttk.LabelFrame(self, text="Журнал")
        frame.grid(row=2, column=0, sticky="nsew", padx=10, pady=4)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        self.log_widget = tk.Text(frame, height=8, wrap="word", state="disabled")
        self.log_widget.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)

        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.log_widget.yview)
        self.log_widget.configure(yscrollcommand=scroll.set)
        scroll.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=8)

    def _build_status(self) -> None:
        frame = ttk.Frame(self)
        frame.grid(row=3, column=0, sticky="ew", padx=10, pady=(0, 10))
        frame.columnconfigure(0, weight=1)

        self.progress = ttk.Progressbar(frame, mode="determinate", maximum=100)
        self.progress.grid(row=0, column=0, sticky="ew")

        self.cancel_btn = ttk.Button(frame, text="Отмена", command=self._cancel, state="disabled")
        self.cancel_btn.grid(row=0, column=1, padx=(8, 0))

        self.status_var = tk.StringVar(value="Готово")
        ttk.Label(frame, textvariable=self.status_var).grid(row=1, column=0, sticky="w", pady=(4, 0))

    # ------------------------------------------------------------ настройки

    def _load_config_into_ui(self) -> None:
        self.client_id_var.set(str(self.cfg.data.get("client_id") or ""))
        self.redirect_uri_var.set(str(self.cfg.data.get("redirect_uri") or DEFAULT_REDIRECT))
        self.secret_var.set(self.cfg.client_secret)
        self.remember_var.set(bool(self.cfg.data.get("remember_secret", True)))
        self.delay_var.set(str(self.cfg.data.get("delay_ms", DEFAULT_DELAY_MS)))
        self.max_var.set(str(self.cfg.data.get("max_unfollow", 0)))
        self.max_var.trace_add("write", lambda *_: self._update_summary())
        self._update_summary()

    def _parse_delay(self) -> int:
        try:
            delay = int(str(self.delay_var.get()).strip())
        except ValueError as error:
            raise core.SoundCloudError("Пауза должна быть целым числом миллисекунд") from error
        if delay < 0:
            raise core.SoundCloudError("Пауза не может быть отрицательной")
        return delay

    def _parse_max(self) -> int:
        try:
            value = int(str(self.max_var.get()).strip() or "0")
        except ValueError as error:
            raise core.SoundCloudError("Максимум за запуск должен быть целым числом (0 — все)") from error
        if value < 0:
            raise core.SoundCloudError("Максимум за запуск не может быть отрицательным")
        return value

    def _save_settings(self) -> None:
        self.cfg.data["client_id"] = self.client_id_var.get().strip()
        self.cfg.data["redirect_uri"] = self.redirect_uri_var.get().strip() or DEFAULT_REDIRECT
        self.cfg.data["remember_secret"] = bool(self.remember_var.get())
        try:
            self.cfg.data["delay_ms"] = self._parse_delay()
        except core.SoundCloudError:
            self.cfg.data["delay_ms"] = DEFAULT_DELAY_MS
        try:
            self.cfg.data["max_unfollow"] = self._parse_max()
        except core.SoundCloudError:
            self.cfg.data["max_unfollow"] = 0
        keep = [core.normalize_keep(str(x)) for x in self.cfg.data.get("keep", [])]
        self.cfg.data["keep"] = sorted({x for x in keep if x})
        self.cfg.client_secret = self.secret_var.get().strip()
        try:
            self.cfg.save()
        except OSError as error:
            self._append_log(f"Не удалось сохранить настройки: {error}")

    def _make_client(self) -> core.SoundCloudClient:
        client_id = self.client_id_var.get().strip()
        client_secret = self.secret_var.get().strip()
        if not client_id:
            raise core.SoundCloudError("Укажите Client ID приложения SoundCloud")
        if not client_secret:
            raise core.SoundCloudError(
                "Укажите ключ (Client Secret). Его можно вставить кнопкой «Вставить ключ из буфера»"
            )

        def store_tokens(tokens: dict) -> None:
            self.cfg.tokens = tokens
            try:
                self.cfg.save()
            except OSError as error:
                self._log(f"Не удалось сохранить токены: {error}")

        return core.SoundCloudClient(
            client_id, client_secret, tokens=self.cfg.tokens, on_tokens=store_tokens
        )

    def _keep_set(self) -> set[str]:
        return set(self.cfg.data.get("keep", []))

    # -------------------------------------------------------------- ключ

    def _paste_key(self) -> None:
        try:
            raw = self.clipboard_get()
        except tk.TclError:
            messagebox.showwarning("Вставить ключ", "Буфер обмена пуст")
            return

        client_id, client_secret = core.parse_credentials(raw)
        if not client_id and not client_secret:
            messagebox.showwarning(
                "Вставить ключ",
                "В буфере обмена не найдены Client ID / Client Secret.\n\n"
                "Поддерживается вывод sc-api-auth (строки client_id=… и client_secret=…) "
                "или JSON с полями client_id и client_secret.",
            )
            return

        if client_id:
            self.client_id_var.set(client_id)
        if client_secret:
            self.secret_var.set(client_secret)
        self._append_log("Ключ приложения вставлен из буфера обмена.")
        self.status_var.set("Ключ вставлен — нажмите «Войти через SoundCloud»")

    # ------------------------------------------------------------- действия

    def _login_async(self) -> None:
        if self.busy:
            return
        try:
            client = self._make_client()
        except core.SoundCloudError as error:
            messagebox.showerror("Настройки", str(error))
            return
        self._save_settings()
        redirect_uri = self.redirect_uri_var.get().strip() or DEFAULT_REDIRECT

        def task():
            return core.perform_login(
                client, redirect_uri, log=self._log, cancelled=self._cancelled
            )

        self._run("login", task)

    def _refresh_async(self, silent: bool = False) -> None:
        if self.busy:
            return
        try:
            client = self._make_client()
        except core.SoundCloudError as error:
            if not silent:
                messagebox.showerror("Настройки", str(error))
            return
        self._save_settings()

        def task():
            me = client.me(log=self._log, cancelled=self._cancelled)
            users = client.followings(log=self._log, cancelled=self._cancelled)
            return me, users

        self._run("refresh" if not silent else "refresh-silent", task)

    def _dry_run(self) -> None:
        try:
            self._save_settings()
            delay = self._parse_delay()
            max_unfollow = self._parse_max()
        except core.SoundCloudError as error:
            messagebox.showerror("Настройки", str(error))
            return

        if not self.loaded:
            messagebox.showwarning("Пробный прогон", "Сначала нажмите «Обновить список»")
            return

        keep = self._keep_set()
        planned = [u for u in self.users if not core.is_kept(u, keep)]
        targets = planned[:max_unfollow] if max_unfollow > 0 else planned
        kept_count = len(self.users) - len(planned)

        self._append_log(
            f"Пробный прогон (ничего не удаляется): подписок {len(self.users)}, "
            f"в whitelist {kept_count}, к отписке {len(targets)}"
            + (f" (лимит за запуск {max_unfollow})" if max_unfollow > 0 and len(planned) > len(targets) else "")
        )
        if delay < 500 and targets:
            self._append_log("Внимание: пауза меньше 500 мс — высокий риск упереться в лимиты API (429).")
        for user in targets[:50]:
            name = user.get("username") or user.get("permalink") or "?"
            self._append_log(f"  - {name} (id {user.get('id', '?')}) @{user.get('permalink', '')}")
        if len(targets) > 50:
            self._append_log(f"  … и ещё {len(targets) - 50}")
        if not targets:
            self._append_log("Отписываться не от кого.")
        self.status_var.set(f"Пробный прогон: к отписке {len(targets)}, ничего не изменено")

    def _unfollow_async(self) -> None:
        if self.busy:
            return
        try:
            self._save_settings()
            delay = self._parse_delay()
            max_unfollow = self._parse_max()
            client = self._make_client()
        except core.SoundCloudError as error:
            messagebox.showerror("Настройки", str(error))
            return

        if not self.loaded:
            messagebox.showwarning("Отписка", "Сначала нажмите «Обновить список»")
            return

        keep = self._keep_set()
        planned = [u for u in self.users if not core.is_kept(u, keep)]
        targets = planned[:max_unfollow] if max_unfollow > 0 else planned
        if not targets:
            messagebox.showinfo("Отписка", "Отписываться не от кого")
            return

        question = (
            f"Отписаться от {len(targets)} пользователей?\n\n"
            f"Подписок всего: {len(self.users)}\n"
            f"Останутся (whitelist): {len(self.users) - len(planned)}\n"
            f"Пауза между запросами: {delay} мс\n\n"
            "Действие необратимо — подписки придётся возвращать вручную. Продолжить?"
        )
        if not messagebox.askyesno("Отписка", question, icon="warning"):
            return

        if delay < 500:
            self._append_log("Внимание: пауза меньше 500 мс — высокий риск упереться в лимиты API (429).")

        def task():
            total = len(targets)
            ok = 0
            skipped = 0
            failed: list[str] = []
            processed: set[str] = set()
            interrupted = False
            self._log(f"Начинаю отписку: {total} пользователей, пауза {delay} мс")
            self._progress("Отписка", 0, total)

            for index, user in enumerate(targets, 1):
                if self._cancelled():
                    interrupted = True
                    break
                key = str(user.get("id") or user.get("urn") or "")
                name = user.get("username") or user.get("permalink") or "?"
                try:
                    status, body = client.unfollow(user, log=self._log, cancelled=self._cancelled)
                except core.Cancelled:
                    interrupted = True
                    break
                except core.AuthError as error:
                    failed.append(name)
                    self._log(f"[{index}/{total}] {name}: {error}")
                    interrupted = True
                    break
                except core.SoundCloudError as error:
                    failed.append(name)
                    self._log(f"[{index}/{total}] {name}: ошибка — {error}")
                else:
                    if 200 <= status < 300:
                        ok += 1
                        processed.add(key)
                        self._log(f"[{index}/{total}] отписались от {name} @{user.get('permalink', '')}")
                    elif status in (404, 422):
                        skipped += 1
                        processed.add(key)
                        self._log(
                            f"[{index}/{total}] {name}: пропуск ({status}) — уже не подписан или нельзя отписаться"
                        )
                    else:
                        failed.append(name)
                        self._log(f"[{index}/{total}] {name}: ошибка {status} — {core._error_text(body)}")

                self._progress("Отписка", index, total)
                if index < total:
                    try:
                        core.interruptible_sleep(delay / 1000.0, self._cancelled)
                    except core.Cancelled:
                        interrupted = True
                        break

            return {
                "ok": ok,
                "skipped": skipped,
                "failed": failed,
                "processed": processed,
                "interrupted": interrupted,
                "total": total,
            }

        self._run("unfollow", task)

    # -------------------------------------------------------- фон и очередь

    def _run(self, action: str, func) -> None:
        if self.busy:
            return

        self._set_busy(True)
        self.cancel_event.clear()
        self._set_progress_mode(False)
        self.status_var.set("Работаю…")

        def target():
            try:
                result = func()
            except core.Cancelled:
                self.messages.put(("cancelled", action))
            except Exception as error:  # noqa: BLE001 - показываем пользователю
                self.messages.put(("error", action, error))
            else:
                self.messages.put(("done", action, result))

        self.worker = threading.Thread(target=target, daemon=True)
        self.worker.start()

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for widget in (
            self.login_btn,
            self.refresh_btn,
            self.paste_btn,
            self.keep_btn,
            self.unkeep_btn,
            self.dry_btn,
            self.unfollow_btn,
            self.delay_spin,
            self.max_spin,
        ):
            widget.configure(state=state)
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    def _cancel(self) -> None:
        if self.busy:
            self.cancel_event.set()
            self.status_var.set("Отмена… (завершится после текущего запроса)")

    def _log(self, text: str) -> None:
        self.messages.put(("log", text))

    def _progress(self, text: str, done: int, total: int) -> None:
        self.messages.put(("progress", text, done, total))

    def _cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def _set_progress_mode(self, indeterminate: bool) -> None:
        if indeterminate == self._progress_indeterminate:
            return
        self._progress_indeterminate = indeterminate
        self.progress.stop()
        if indeterminate:
            self.progress.configure(mode="indeterminate")
            self.progress.start(15)
        else:
            self.progress.configure(mode="determinate", value=0)

    def _poll(self) -> None:
        try:
            while True:
                self._handle(self.messages.get_nowait())
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _handle(self, message: tuple) -> None:
        kind = message[0]

        if kind == "log":
            self._append_log(message[1])
        elif kind == "progress":
            _, text, done, total = message
            self._set_progress_mode(False)
            if total:
                percent = min(100.0, done * 100.0 / total)
                self.progress.configure(value=percent)
                self.status_var.set(f"{text}: {done} / {total}")
            else:
                self.progress.configure(value=0)
                self.status_var.set(text)
        elif kind == "done":
            _, action, result = message
            self._set_busy(False)
            self._set_progress_mode(False)
            self._finish(action, result)
        elif kind == "error":
            _, action, error = message
            self._set_busy(False)
            self._set_progress_mode(False)
            self._finish_error(action, error)
        elif kind == "cancelled":
            _, action = message
            self._set_busy(False)
            self._set_progress_mode(False)
            self.status_var.set("Отменено")
            self._append_log("Операция отменена.")

    # -------------------------------------------------------------- финиши

    def _finish(self, action: str, result) -> None:
        if action == "login":
            self.progress.configure(value=0)
            self.status_var.set("Вход выполнен, загружаю подписки…")
            self._refresh_async(silent=True)

        elif action in ("refresh", "refresh-silent"):
            me, users = result
            self.me = me
            self.users = users
            self.loaded = True
            self._fill_tree()
            username = me.get("username") or me.get("permalink") or "?"
            self.account_var.set(f"Аккаунт: {username} (id {me.get('id', '?')}) · подписок: {len(users)}")
            self._append_log(f"Список подписок обновлён: {len(users)} пользователей")
            self.progress.configure(value=0)
            self.status_var.set("Готово")

        elif action == "unfollow":
            ok = int(result.get("ok", 0))
            skipped = int(result.get("skipped", 0))
            failed = list(result.get("failed", []))
            processed = set(result.get("processed", set()))
            interrupted = bool(result.get("interrupted"))
            total = int(result.get("total", 0))

            if processed:
                self.users = [
                    u for u in self.users if str(u.get("id") or u.get("urn") or "") not in processed
                ]
                self._fill_tree()
            if self.me:
                username = self.me.get("username") or self.me.get("permalink") or "?"
                self.account_var.set(
                    f"Аккаунт: {username} (id {self.me.get('id', '?')}) · подписок: {len(self.users)}"
                )

            self._append_log(
                f"Итог: отписано {ok}, пропущено {skipped}, с ошибками {len(failed)} из {total}"
            )
            if interrupted:
                self._append_log(
                    "Операция остановлена. Нажмите «Обновить список» и запустите отписку снова — "
                    "оставшиеся подписки продолжат отписываться."
                )
                self.status_var.set("Остановлено")
            else:
                self.progress.configure(value=100)
                self.status_var.set("Отписка завершена")

            if failed:
                messagebox.showwarning(
                    "Отписка завершена с ошибками",
                    f"Не удалось отписаться от {len(failed)} пользователей.\n"
                    "Подробности — в журнале. Попробуйте обновить список и повторить.",
                )

    def _finish_error(self, action: str, error: Exception) -> None:
        self._append_log(f"Ошибка: {error}")
        self.progress.configure(value=0)
        self.status_var.set("Ошибка")

        if action == "refresh-silent":
            return

        title = "Вход не выполнен" if action == "login" else "Ошибка"
        messagebox.showerror(title, str(error))

    # ------------------------------------------------------------- таблица

    def _row_values(self, user: dict) -> tuple:
        keep = self._keep_set()
        return (
            "✓" if core.is_kept(user, keep) else "",
            user.get("username") or user.get("permalink") or "?",
            f"@{user.get('permalink')}" if user.get("permalink") else "",
            user.get("id") or user.get("urn") or "?",
        )

    def _fill_tree(self) -> None:
        self._filling = True
        try:
            self.tree.delete(*self.tree.get_children())
            self.records.clear()
            keep = self._keep_set()
            ordered = sorted(
                self.users,
                key=lambda u: str(u.get("username") or u.get("permalink") or "").lower(),
            )
            for user in ordered:
                key = str(user.get("id") or user.get("urn") or "")
                if not key:
                    continue
                self.records[key] = user
                self.tree.insert(
                    "",
                    "end",
                    iid=key,
                    values=(
                        "✓" if core.is_kept(user, keep) else "",
                        user.get("username") or user.get("permalink") or "?",
                        f"@{user.get('permalink')}" if user.get("permalink") else "",
                        user.get("id") or user.get("urn") or "?",
                    ),
                )
        finally:
            self._filling = False
        self._update_summary()

    def _update_summary(self) -> None:
        if not self.loaded:
            self.summary_var.set("Подписок: —")
            return
        total = len(self.users)
        keep = self._keep_set()
        kept = sum(1 for u in self.users if core.is_kept(u, keep))
        planned = total - kept
        try:
            max_unfollow = self._parse_max()
        except core.SoundCloudError:
            max_unfollow = 0
        will_do = min(planned, max_unfollow) if max_unfollow > 0 else planned
        text = f"Подписок: {total} · в whitelist: {kept} · к отписке: {will_do}"
        if max_unfollow > 0 and planned > will_do:
            text += f" (лимит за запуск {max_unfollow}, всего без лимита {planned})"
        self.summary_var.set(text)

    def _set_selected_keep(self, keep_flag: bool) -> None:
        if self.busy or self._filling:
            return
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Whitelist", "Выберите пользователей в списке")
            return
        keep = self.cfg.data.setdefault("keep", [])
        changed = 0
        for iid in selection:
            user = self.records.get(iid)
            if not user:
                continue
            before = core.is_kept(user, keep)
            if keep_flag:
                core.add_keep(user, keep)
            else:
                core.remove_keep(user, keep)
            if core.is_kept(user, keep) != before:
                changed += 1
        self._save_settings()
        self._fill_tree()
        try:
            self.tree.selection_set(selection)
        except tk.TclError:
            pass
        if changed:
            action = "добавлено в исключения" if keep_flag else "убрано из исключений"
            self._append_log(f"Whitelist: {changed} польз. {action}")

    def _on_tree_double_click(self, event) -> None:
        if self.busy or self._filling:
            return
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        user = self.records.get(iid)
        if not user:
            return
        keep = self.cfg.data.setdefault("keep", [])
        if core.is_kept(user, keep):
            core.remove_keep(user, keep)
        else:
            core.add_keep(user, keep)
        self._save_settings()
        self.tree.item(iid, values=self._row_values(user))
        self._update_summary()

    # --------------------------------------------------------------- прочее

    def _on_close(self) -> None:
        if self.busy and not messagebox.askyesno(
            "Выход",
            "Операция ещё выполняется. Прервать и закрыть программу?",
            icon="warning",
        ):
            return
        self.cancel_event.set()
        self.destroy()

    def _append_log(self, text: str) -> None:
        self.log_widget.configure(state="normal")
        self.log_widget.insert("end", str(text).rstrip() + "\n")
        self.log_widget.see("end")
        self.log_widget.configure(state="disabled")


def main() -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001 - не критично
            pass

    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
