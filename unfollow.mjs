import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline/promises';
import { ROOT, api, fetchFollowings } from './lib.mjs';

const HELP = `
SoundCloud Unfollow — отписка от всех подписок через официальный API.

Использование:
  node auth.mjs                       войти в аккаунт (OAuth + PKCE)
  node unfollow.mjs list [опции]      показать, на кого вы подписаны
  node unfollow.mjs unfollow [опции]  пробный прогон (ничего не удаляет)

Опции unfollow:
  --apply             реально отписываться (без флага — только показать список)
  --yes               не спрашивать подтверждение (только вместе с --apply)
  --keep a,b,c        кого оставить: username, permalink, ID, URN или ссылка
  --keep-file FILE    файл со списком исключений (по умолчанию keep.txt, если есть)
  --delay MS          пауза между запросами, мс (по умолчанию 1500)
  --max N             отписаться максимум от N пользователей за запуск
  -h, --help          эта справка

Примеры:
  node unfollow.mjs list
  node unfollow.mjs unfollow
  node unfollow.mjs unfollow --apply
  node unfollow.mjs unfollow --apply --yes --keep some_artist --delay 2000
`.trim();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function parseArgs(argv) {
  const command = argv[0] && !argv[0].startsWith('-') ? argv[0] : 'help';
  const flags = { _: [] };
  for (let i = command === 'help' ? 0 : 1; i < argv.length; i++) {
    const arg = argv[i];
    if (!arg.startsWith('-')) {
      flags._.push(arg);
      continue;
    }
    const [key, inline] = arg.replace(/^--?/, '').split('=', 2);
    const takeValue = () => {
      if (inline !== undefined) return inline;
      const next = argv[i + 1];
      if (next === undefined || next.startsWith('-')) throw new Error(`для --${key} нужно значение`);
      i++;
      return next;
    };
    switch (key) {
      case 'apply':
        flags.apply = true;
        break;
      case 'yes':
      case 'y':
        flags.yes = true;
        break;
      case 'keep':
        (flags.keep ??= []).push(...takeValue().split(','));
        break;
      case 'keep-file':
        flags.keepFile = takeValue();
        break;
      case 'delay':
        flags.delay = Number(takeValue());
        break;
      case 'max':
        flags.max = Number(takeValue());
        break;
      case 'help':
      case 'h':
        flags.help = true;
        break;
      default:
        throw new Error(`неизвестная опция: ${arg}`);
    }
  }
  return { command, flags };
}

function normalizeKeep(value) {
  let v = value.trim().toLowerCase();
  if (!v || v.startsWith('#')) return '';
  v = v.replace(/^@/, '');
  v = v.replace(/^https?:\/\/(www\.)?soundcloud\.com\//, '');
  v = v.replace(/[/?#].*$/, '');
  return v;
}

function loadKeepSet(flags) {
  const entries = [...(flags.keep ?? [])];
  const file = flags.keepFile ?? (fs.existsSync(path.join(ROOT, 'keep.txt')) ? 'keep.txt' : null);
  if (file) {
    const full = path.resolve(process.cwd(), file);
    if (!fs.existsSync(full)) throw new Error(`файл исключений не найден: ${full}`);
    for (const line of fs.readFileSync(full, 'utf8').replace(/^\uFEFF/, '').split(/\r?\n/)) {
      const cleaned = normalizeKeep(line);
      if (cleaned) entries.push(cleaned);
    }
  }
  return new Set(entries.map(normalizeKeep).filter(Boolean));
}

function isKept(user, keepSet) {
  if (keepSet.size === 0) return false;
  const candidates = [user.id, user.urn, user.permalink, user.username]
    .filter((x) => x !== undefined && x !== null)
    .map((x) => String(x).toLowerCase());
  return candidates.some((c) => keepSet.has(c));
}

function label(user) {
  return `${user.username ?? user.permalink ?? '?'} (id ${user.id ?? '?'})`;
}

function parseDelay(flags) {
  const delay = flags.delay ?? 1500;
  if (!Number.isFinite(delay) || delay < 0) throw new Error('--delay должен быть неотрицательным числом');
  if (delay < 500) {
    console.warn('Внимание: задержка меньше 500 мс — высокий риск упереться в лимиты API (429).');
  }
  return delay;
}

function parseMax(flags) {
  if (flags.max === undefined) return Infinity;
  if (!Number.isFinite(flags.max) || flags.max < 1) throw new Error('--max должен быть положительным числом');
  return Math.floor(flags.max);
}

async function cmdList(flags) {
  const keepSet = loadKeepSet(flags);
  const me = await whoAmI();
  const users = await fetchFollowings();
  console.log(`\nАккаунт: ${me.username ?? me.permalink ?? '?'} (id ${me.id ?? '?'})`);
  console.log(`Всего подписок: ${users.length}`);
  for (const u of users) {
    console.log(`${isKept(u, keepSet) ? '[keep]' : '      '} ${label(u)}  @${u.permalink ?? ''}`);
  }
  console.log(`\nВ whitelist: ${users.filter((u) => isKept(u, keepSet)).length}`);
}

async function whoAmI() {
  const res = await api('/me');
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`не удалось получить данные аккаунта (${res.status}): ${text}`);
  }
  return res.json();
}

async function confirm(question) {
  const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
  try {
    const answer = await rl.question(question);
    return answer.trim().toLowerCase() === 'yes' || answer.trim().toLowerCase() === 'да';
  } finally {
    rl.close();
  }
}

async function cmdUnfollow(flags) {
  if (!flags.apply && flags.yes) {
    console.log('Флаг --yes без --apply игнорируется: это пробный прогон, ничего не удаляется.\n');
  }

  const delay = parseDelay(flags);
  const max = parseMax(flags);
  const keepSet = loadKeepSet(flags);
  const me = await whoAmI();
  const all = await fetchFollowings();

  const kept = all.filter((u) => isKept(u, keepSet));
  const unfollowed = [];
  const planned = all.filter((u) => !isKept(u, keepSet));
  const targets = Number.isFinite(max) ? planned.slice(0, max) : planned;

  console.log(`\nАккаунт: ${me.username ?? me.permalink ?? '?'} (id ${me.id ?? '?'})`);
  console.log(`Подписок всего:        ${all.length}`);
  console.log(`Оставляем (whitelist): ${kept.length}`);
  console.log(`Будет отписано:        ${targets.length}`);
  if (targets.length < planned.length) {
    console.log(`Не попали в запуск (--max ${flags.max}): ${planned.length - targets.length}`);
  }
  if (keepSet.size) console.log(`Записей в whitelist:   ${keepSet.size}`);

  if (targets.length === 0) {
    console.log('\nОтписываться не от кого.');
    return;
  }

  if (!flags.apply) {
    console.log('\nПробный прогон — ничего не удалено. Список на отписку:\n');
    for (const u of targets) console.log(`  - ${label(u)}  @${u.permalink ?? ''}`);
    console.log('\nЧтобы выполнить по-настоящему, запустите с флагом --apply:');
    console.log('  node unfollow.mjs unfollow --apply\n');
    return;
  }

  if (!flags.yes) {
    console.log('');
    const ok = await confirm(
      `Отписаться от ${targets.length} пользователей? Это действие нельзя отменить одной кнопкой. Введите yes: `
    );
    if (!ok) {
      console.log('Отменено, ничего не изменено.');
      return;
    }
  }

  let stopped = false;
  process.on('SIGINT', () => {
    if (stopped) process.exit(130);
    stopped = true;
    console.log('\nОстанавливаюсь после текущего запроса (повторное Ctrl+C — выйти сразу)...');
  });

  let okCount = 0;
  let skipCount = 0;
  let failCount = 0;

  for (let i = 0; i < targets.length; i++) {
    if (stopped) break;
    const user = targets[i];
    const id = encodeURIComponent(user.urn ?? user.id);
    process.stdout.write(`[${i + 1}/${targets.length}] отписка от ${label(user)} ... `);

    let res;
    try {
      res = await api(`/me/followings/${id}`, {
        method: 'DELETE',
        onWait: (waitMs, status) => {
          process.stdout.write(`\n  ${status} — ждём ${Math.round(waitMs / 1000)} с и повторяем ... `);
        },
      });
    } catch (err) {
      console.log(`ошибка сети: ${err.message}`);
      failCount++;
      continue;
    }

    if (res.ok) {
      console.log('ok');
      okCount++;
      unfollowed.push(user);
    } else if (res.status === 404 || res.status === 422) {
      console.log(`пропуск (${res.status}) — уже не подписан или нельзя отписаться`);
      skipCount++;
    } else {
      const text = await res.text().catch(() => '');
      console.log(`ошибка ${res.status}: ${text.slice(0, 200)}`);
      failCount++;
    }

    if (i < targets.length - 1 && !stopped && delay > 0) await sleep(delay);
  }

  console.log('\nИтог:');
  console.log(`  отписано:    ${okCount}`);
  console.log(`  пропущено:   ${skipCount}`);
  console.log(`  с ошибками:  ${failCount}`);
  if (stopped && okCount + skipCount + failCount < targets.length) {
    console.log('\nОперация прервана. Запустите команду ещё раз — список подписок будет получен заново,');
    console.log('и оставшиеся подписки продолжат отписываться.');
  }
  if (failCount > 0) process.exitCode = 2;
}

async function main() {
  let parsed;
  try {
    parsed = parseArgs(process.argv.slice(2));
  } catch (err) {
    console.error(`Ошибка: ${err.message}\n`);
    console.error(HELP);
    process.exit(1);
  }
  const { command, flags } = parsed;

  if (flags.help || command === 'help') {
    console.log(HELP);
    return;
  }

  if (command === 'list') {
    await cmdList(flags);
  } else if (command === 'unfollow') {
    await cmdUnfollow(flags);
  } else {
    console.error(`Неизвестная команда: ${command}\n`);
    console.error(HELP);
    process.exit(1);
  }
}

main().catch((err) => {
  console.error(`\nОшибка: ${err.message}\n`);
  process.exit(1);
});
