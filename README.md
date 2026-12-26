# NetDoctor

Локальная диагностика для абонента и кабинет поддержки провайдера. Рабочая ветка разработки.

[Проверка кода и публикации](CONTRIBUTING.md)

[Модель данных и правил](docs/domain.md) · `cargo test --locked` воспроизводит E8 и случай молчащего шлюза. Лицензия на распространение не предоставлена.

## Первый запуск

Нужны Rust 1.100.1, Node 24 или 26, Python 3.12 и [системные зависимости Tauri](https://v2.tauri.app/start/prerequisites/). Из корня выполните `npm ci`, `npm run icons`, `npm run build` и `cargo run --locked -p netdoctor-desktop`. Нажмите «Пример E8» и «Открыть отчёт». Для проверки того же сценария из терминала выполните `cargo run --locked --bin netdoctor -- replay`. Ожидается гипотеза wireless, действие move_near. Графический клиент и CLI используют разные каталоги. Подробности в [инструкции абонента](docs/user/subscriber.md).
