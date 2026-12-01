# Astana Evening Events

Ежедневная афиша Астаны в Telegram.

Каждый день утром (~09:17 по времени Астаны, UTC+5) GitHub Actions присылает структурированный выпуск с блоками:

- прогноз погоды на утро, день, вечер и ночь (Open-Meteo);
- театр (с датой, временем, площадкой, жанром и прямой ссылкой);
- кино (с жанром, годом/страной, рейтингом и ссылкой на расписание в Астане);
- конференции и IT-события (через публичный JSON API Astana Hub);
- выставки, концерты и городские события.

Скрипт использует только стандартную библиотеку Python, логирует статистику по каждому источнику, автоматически разбивает длинные сообщения под лимит Telegram и не придумывает описания.

## Источники

- Театральная афиша: [Teatr.kz](https://teatr.kz/ru/astana) и [Astana.kz](https://astana.kz/ru/events/);
- кино: [Kinoafisha](https://kz.kinoafisha.info/astana/movies/) и [Astana.kz](https://astana.kz/ru/events/);
- конференции и IT: публичный API [Astana Hub](https://astanahub.com/ru/event/);
- выставки, концерты и другие события: [Astana.kz](https://astana.kz/ru/events/) и [Sxodim.com](https://sxodim.com/astana/afisha);
- погода: [Open-Meteo](https://open-meteo.com/).

## Настройка Telegram

В репозитории откройте **Settings → Secrets and variables → Actions → New repository secret** и добавьте:

- `TELEGRAM_BOT_TOKEN` — токен Telegram-бота;
- `TELEGRAM_CHAT_ID` — идентификатор личного чата или канала.

## Проверка и тесты

Локально:

```bash
python3 -m unittest discover -s tests -v
DRY_RUN=1 python3 city_events.py
```

В GitHub Actions откройте **Actions → Astana daily events guide → Run workflow** (сначала с `dry_run = true`, затем без него для отправки в Telegram).
