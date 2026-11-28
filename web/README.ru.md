Русская версия. English: [README.md](README.md).

# ПьесаОзвучка / LocalPlayTTS — веб-интерфейс

Локальный SPA (React + Vite + TypeScript). По умолчанию работает с mock API
тех же форм, что и ТЗ §5; при появлении бэкенда укажите `VITE_API_URL`.

Порты: dev **4100**, preview **4174**. Не занимают 4173, 8787, 5090, 3181–3183.
Бэкенд по умолчанию слушает **4120**.

## Запуск (Windows и Linux)

В каталоге `web`:

```bat
npm install
npm run dev
```

Откройте http://127.0.0.1:4100

Сборка и просмотр production-бандла:

```bat
npm run build
npm run preview
```

Тесты (разметка и диалог подтверждения xAI):

```bat
npm test
```

Скрины (нужен Google Chrome и собранный `dist`):

```bat
npm run build
npm run shots
python scripts/compare-shots.py
```

Сравнения макет/сборка пишутся в `../shots/compare_<экран>.png`.

## Подключение к бэкенду

По умолчанию UI использует встроенный mock (`VITE_USE_MOCK` не задан и
`VITE_API_URL` пуст). Чтобы ходить в FastAPI:

```bat
set VITE_API_URL=http://127.0.0.1:4120
set VITE_USE_MOCK=false
npm run dev
```

На Linux/macOS: `VITE_API_URL=http://127.0.0.1:4120 VITE_USE_MOCK=false npm run dev`.

Когда появится `../docs/openapi.json`, выполните `npm run gen:api`.
Типы клиента уже совпадают с полями §5 (snake_case).

## xAI

Никаких реальных запросов к xAI из интерфейса. Ключ хранится локально и
после сохранения никогда не показывается целиком — только маска.
