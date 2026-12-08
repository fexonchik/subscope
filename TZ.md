# Техническое задание: SubScope

**Полное название:** Сервис анализа и оптимизации регулярных подписок с пересчётом мультивалютных трат по API ЦБ РФ и расчётом плана экономии под заданный бюджет.

## 1. Цель проекта
Помочь пользователям контролировать расходы на регулярные цифровые подписки в разных валютах и с разными периодами списания (неделя, месяц, квартал, год). Сервис автоматически приводит все траты к единой целевой валюте по официальному курсу Банка России, показывает структуру расходов по категориям и подбирает оптимальный набор подписок к отключению или замене на более дешёвый тариф, чтобы уложиться в заданный месячный бюджет с минимальной потерей ценности.

## 2. Целевая аудитория и роли пользователей
- **Гость:** просмотр главной страницы с описанием возможностей и страницы актуальных курсов валют ЦБ РФ; регистрация и вход.
- **Авторизованный пользователь:** ведение собственного списка подписок (создание, редактирование, удаление, фильтрация), настройка параметров анализа и генерация персональных бюджетных отчётов, просмотр истории своих отчётов и графиков, ручное обновление курсов из API ЦБ РФ. Доступ к чужим подпискам и отчётам запрещён (HTTP 404).
- **Администратор:** управление справочником категорий, курсами валют, подписками и отчётами через панель Django Admin (`/admin/`).

## 3. Схема данных (модели)

```mermaid
erDiagram
    User ||--o{ Subscription : "owner (CASCADE)"
    User ||--o{ BudgetReport : "owner (CASCADE)"
    Category ||--o{ Subscription : "category (PROTECT)"
    BudgetReport }o--o{ Category : "excluded_categories / priority_categories (M2M)"
    BudgetReport ||--o{ Recommendation : "report (CASCADE)"
    Subscription ||--o{ Recommendation : "subscription (CASCADE)"
    CurrencyRate }o..o{ Subscription : "связь по char_code = currency"
```

1. **`Category` (Категория подписки)**
   - `name` (`CharField`, unique) — название категории.
   - `slug` (`SlugField`, unique) — идентификатор.
   - `color` (`CharField`, валидатор `#RRGGBB`) — цвет на графиках.
   - `description` (`TextField`) — описание.
2. **`CurrencyRate` (Курс валюты ЦБ РФ)**
   - `char_code` (`CharField(3)`) — буквенный код валюты (`USD`, `EUR`, `CNY` и т.д.).
   - `name` (`CharField`) — наименование валюты.
   - `nominal` (`PositiveIntegerField`, `MinValueValidator(1)`) — номинал.
   - `value` (`DecimalField`, `> 0`) — курс в рублях за номинал.
   - `rate_date` (`DateField`), `fetched_at` (`DateTimeField`).
   - Ограничение БД: `UniqueConstraint(fields=["char_code", "rate_date"])` — исключает дубликаты при повторном обновлении.
3. **`Subscription` (Подписка)**
   - `owner` (`ForeignKey(User, on_delete=CASCADE, related_name="subscriptions")`).
   - `category` (`ForeignKey(Category, on_delete=PROTECT, related_name="subscriptions")`).
   - `name`, `price` (`DecimalField`, `MinValueValidator(0.01)`), `currency` (`choices`), `billing_period` (`week`/`month`/`quarter`/`year`).
   - `importance` (`PositiveSmallIntegerField`, 1–5) — субъективная ценность сервиса.
   - `alternative_name`, `alternative_price` (необязательный более дешёвый тариф; `CheckConstraint`: `alternative_price < price`).
   - `is_active`, `started_at`, `created_at`.
4. **`BudgetReport` (Отчёт по бюджету)**
   - `owner` (`ForeignKey(User, on_delete=CASCADE, related_name="reports")`).
   - Параметры: `monthly_limit` (`>= 0`), `target_currency`, `horizon` (`month`/`year`), `excluded_categories` (`ManyToManyField(Category)`), `priority_categories` (`ManyToManyField(Category)`).
   - Итоги: `subscriptions_count`, `total_before`, `total_after`, `savings`, `overspend`, `limit_reachable`, `rates_date`, `rates_source` (`api`/`db`/`fallback`), `category_breakdown` (`JSONField`), `created_at`.
5. **`Recommendation` (Рекомендация в отчёте)**
   - `report` (`ForeignKey(BudgetReport, on_delete=CASCADE, related_name="recommendations")`).
   - `subscription` (`ForeignKey(Subscription, on_delete=CASCADE, related_name="recommendations")`).
   - `action` (`cancel` / `replace`), `monthly_saving`, `lost_value`, `reason`.
   - Ограничение БД: `UniqueConstraint(fields=["report", "subscription"])`.

## 4. Ключевые сценарии (User Stories)
1. **Добавление мультивалютной подписки:** Пользователь заполняет форму `SubscriptionForm` (цена, валюта, период, важность, опциональная альтернатива) → серверная валидация проверяет положительность суммы и дешевизну альтернативы → подписка сохраняется в БД.
2. **Расчёт плана оптимизации бюджета:** Пользователь задаёт на дашборде лимит бюджета, целевую валюту, горизонт (месяц/год), исключаемые и приоритетные категории → `RateService` получает актуальные курсы (или fallback из БД) → `SubscriptionAnalyzer` нормализует цены и агрегирует категории через Django ORM → `BudgetOptimizer` подбирает действия (`replace`/`cancel`) → сохраняется `BudgetReport` и `Recommendation`, отображаются метрики, таблица рекомендаций и два графика Chart.js.
3. **Изменение параметров анализа:** Изменение лимита, валюты, горизонта или наборов категорий формирует новый отчёт с пересчитанными суммами, другим списком рекомендаций и обновлёнными графиками.
4. **Отказ внешнего API ЦБ РФ:** При таймауте, сетевой ошибке или невалидном XML `RateService` возвращает последние сохранённые курсы из `CurrencyRate` и выводит предупреждение пользователю без ошибки 500.

## 5. Внешние интеграции и аналитика
- **Внешнее API:** XML-фид ЦБ РФ `https://www.cbr.ru/scripts/XML_daily.asp` (таймаут из `CBR_TIMEOUT`, парсинг `xml.etree.ElementTree`, сохранение через `update_or_create`).
- **Аналитика и алгоритм:**
  - Нормализация периода: неделя × 52/12, месяц × 1, квартал ÷ 3, год ÷ 12.
  - Конвертация валют: через рубль по `value / nominal`.
  - ORM-агрегации: `Case/When` + `F()`-выражения, `values().annotate(Sum, Count)`.
  - Оптимизация: жадный выбор шага по критерию `экономия / потеря_ценности` (для `cancel` потеря = `importance`, для `replace` потеря = `0.3 × importance`) с последующим проходом-очисткой для удаления избыточных действий.
- **Визуализация:** интерактивные графики Chart.js (кольцевая диаграмма долей категорий и столбчатая диаграмма «Сейчас vs После оптимизации»).

## 6. Основной сценарий и MVP
- **Основная цепочка:** API ЦБ РФ + подписки пользователя → модели (`Category`, `CurrencyRate`, `Subscription`, `BudgetReport`, `Recommendation`) → `services/` (`cbr_client.py`, `converter.py`, `optimizer.py`, `report.py`) → динамический отчёт с рекомендациями и графиками.
- **Входит в MVP:** авторизация и изоляция данных, CRUD подписок с фильтрацией, клиент ЦБ с fallback, сервис анализа и оптимизации, графики Chart.js, админка, команды `seed_data` и `update_rates`, модульные тесты и CI.
- **Не входит в MVP:** автоматический импорт списаний из банковских API, email-уведомления о датах списания, экспорт отчёта в PDF.

## 7. Изменения в ходе реализации
- Добавлена пятая модель `Recommendation` для явного хранения каждой рекомендации в БД с ограничением уникальности в рамках отчёта.
- Добавлена команда `update_rates` для регулярного обновления курсов по расписанию (например, Scheduled tasks на PythonAnywhere).
- Выполнены бонусные доработки: регистрация/разграничение прав пользователей, интерактивные графики Chart.js, расширенный набор тестов, `flake8` и GitHub Actions CI.
