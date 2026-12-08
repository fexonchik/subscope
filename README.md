# SubScope — анализ и оптимизация подписок

Веб-сервис на Django для учёта регулярных подписок в разных валютах, пересчёта трат по официальному курсу ЦБ РФ и расчёта плана экономии под заданный месячный бюджет.

**Демо на хостинге:** `https://your-login.pythonanywhere.com` *(замените на актуальную ссылку после деплоя)*

## Основные возможности
- Учёт подписок в разных валютах (`RUB`, `USD`, `EUR`, `CNY`, `KZT`, `TRY`, `GBP`) и периодах списания (неделя, месяц, квартал, год) с оценкой важности и указанием более дешёвого альтернативного тарифа.
- Автоматическая загрузка официальных курсов ЦБ РФ (`XML_daily.asp`) без дубликатов (`update_or_create`) и с безопасным fallback на последние сохранённые курсы в БД при недоступности API.
- Динамический анализ и оптимизация под заданный лимит бюджета, целевую валюту, горизонт (месяц/год), исключаемые и приоритетные категории.
- Интерактивные графики Chart.js: структура трат по категориям и сравнение «Сейчас vs После оптимизации».
- Личные кабинеты пользователей с полной изоляцией данных и настроенная админ-панель Django.

## Стек технологий
- **Backend:** Python 3.12, Django 5.2 LTS, Django ORM
- **Интеграция:** `requests`, `xml.etree.ElementTree` (API ЦБ РФ)
- **Конфигурация:** `python-dotenv`
- **Frontend:** Django Templates, Bootstrap 5.3, Bootstrap Icons, Chart.js 4.4
- **Качество кода и CI:** `unittest`, `flake8`, GitHub Actions

## Локальный запуск

1. Клонируйте репозиторий и перейдите в папку проекта:
   ```bash
   git clone https://github.com/your-username/subscope.git
   cd subscope
   ```
2. Создайте и активируйте виртуальное окружение:
   ```bash
   python -m venv venv
   # Linux / macOS:
   source venv/bin/activate
   # Windows PowerShell:
   .\venv\Scripts\Activate.ps1
   ```
3. Установите зависимости:
   ```bash
   pip install -r requirements.txt
   ```
4. Настройте переменные окружения: скопируйте `.env.example` в `.env` и заполните значения:
   ```bash
   cp .env.example .env
   ```
   Сгенерировать `SECRET_KEY` можно командой:
   ```bash
   python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
   ```
   Основные переменные из `.env.example`:
   - `SECRET_KEY` — секретный ключ Django (обязательная переменная).
   - `DEBUG` — `True` для локальной разработки, `False` для production.
   - `ALLOWED_HOSTS` — список разрешённых доменов через запятую.
   - `CSRF_TRUSTED_ORIGINS` — доверенные HTTPS-источники для production.
   - `DEMO_PASSWORD` — пароль пользователя `demo`, создаваемого командой `seed_data`.
   - `CBR_TIMEOUT` — таймаут запроса к API ЦБ РФ в секундах (по умолчанию `5`).
5. Примените миграции и загрузите демонстрационные данные (6 категорий, курсы валют, 15 подписок и пользователя `demo`):
   ```bash
   python manage.py migrate
   python manage.py seed_data
   ```
6. Запустите сервер разработки:
   ```bash
   python manage.py runserver
   ```
   Откройте `http://127.0.0.1:8000/`. Для входа используйте логин `demo` и пароль из `DEMO_PASSWORD` в `.env` (или зарегистрируйте нового пользователя).

## Полезные команды
- Обновление курсов ЦБ РФ вручную: `python manage.py update_rates`
- Сбор статики для production: `python manage.py collectstatic`
- Проверка миграций: `python manage.py makemigrations --check --dry-run`
- Запуск тестов: `python manage.py test -v 2`
- Проверка стиля кода: `flake8 .` *(требует `pip install -r requirements-dev.txt`)*

## Скриншоты интерфейса
*(Добавьте скриншоты после запуска / деплоя в папку `docs/screenshots/` и обновите ссылки)*
- Дашборд и параметры анализа: `![Дашборд](docs/screenshots/dashboard.png)`
- Отчёт с рекомендациями и графиками: `![Отчёт](docs/screenshots/report.png)`
- Список подписок с фильтрацией: `![Подписки](docs/screenshots/subscriptions.png)`
