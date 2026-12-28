# Установка и независимое обновление приложения

Целевые конфигурации кандидата — macOS 13+ на Apple Silicon и Windows 11 x64 с Microsoft Edge WebView2 Runtime. Утверждение конкретных устройств требует натурных испытаний. Локальная подпись ad hoc в macOS, тестовый манифест и подпись доверенного издателя ОС выполняют разные проверки. Первая подтверждает целостность локальной сборки. Вторая связывает перечень байтов с отдельным ключом выпуска. Для распространения нужны также подпись издателя, проверка платформой и приёмка. В публичный Git попадают только источники.

## Границы доверия

Оператор поставки создаёт отдельную пару Ed25519 для приложения в изолированной среде. Пример использует временное хранилище разработчика. В рабочей среде используйте отдельное хранилище секретов с аудитом выдачи. Разработчик клиента получает только открытые части двух ключей по независимому каналу. Никогда не загружайте ключ доверия из проверяемого архива. Различайте ключ приложения и ключ модели. Ротация корня доверия требует заранее доставить доверенную сборку с новым открытым ключом.

```sh
python -m pip install -r release/requirements.txt
python -m release.package --init --key .local/publisher.key
export ND_RELEASE_PUBLIC_KEY="$(cat .local/publisher.hex)"
export ND_MODEL_PUBLIC_KEY="$(cat .local/model/public.hex)"
export ND_MODEL_BUNDLE="$PWD/.local/model"
export CARGO_ENCODED_RUSTFLAGS="$(python -m release.paths --flags)"
npm ci
npm run icons
npm run build
cargo build --locked --release --bins --example evaluate
```

Пример предполагает чистое окружение компилятора без отдельного `CARGO_TARGET_DIR`. В переменной `ND_MODEL_BUNDLE` нужен каталог уже подготовленной [модели](../ml/catalog.md). Если использовали `../nd-model`, замените пути к `.local/model` на этот каталог в примерах для обеих ОС. Команда `release.paths --flags` выдаёт [параметры Cargo](https://doc.rust-lang.org/cargo/reference/environment-variables.html) с [заменой локальных путей](https://doc.rust-lang.org/rustc/remap-source-paths.html) исходников, реестра, домашней папки, инструментов и каталога компиляции. Не публикуйте содержимое переменной. Упаковщик отклоняет обнаруженные пути этой машины в UTF-8 и UTF-16LE. Это не заменяет проверку архива, символов, строк и метаданных после подписи. Каталог модели создайте заранее по [инструкции обучения](../ml/catalog.md). Для сборки только с правилами пропустите обе переменные модели. Не задавайте переменную пустой строкой. На macOS для лабораторной проверки используйте следующие команды. Временный каталог `.local` должен быть доступен только владельцу.

```sh
npm run tauri -- build --bundles app
APP=target/release/bundle/macos/NetDoctor.app
codesign --force --deep --sign - --timestamp=none "$APP"
codesign --verify --strict --deep "$APP"
"$APP/Contents/MacOS/netdoctor-desktop" --self-check
python -m release.package --key .local/publisher.key --source "$APP" --target macos-aarch64 --revision 1 --dest .local/mac1
python -m tests.updates --source "$APP" --tool target/release/nd-update --key .local/publisher.key
python -m release.macos --app "$APP" --tools target/release --dest .local/NetDoctor.dmg
python -m release.catalog --root .local/installers --key .local/publisher.key --publisher "NetDoctor · локальный стенд" --file macos-aarch64 .local/NetDoctor.dmg
python -m release.catalog --root .local/installers --verify .local/publisher.hex
```

Пользователь открывает проверенный DMG, переносит NetDoctor.app в Applications и запускает приложение. Каталог Tools содержит консольный клиент и утилиты. Не обходите системные предупреждения. Для обычной установки вне среды сборки нужен Developer ID и нотариализация. Перед удалением откройте «Приватность», запросите удаление переданных копий, дождитесь результата. Завершите приложение через Cmd+Q. Если нужно удалить локальную историю, выполните `/Applications/NetDoctor.app/Contents/MacOS/netdoctor-desktop --erase-local-data --confirm-netdoctor`. Затем переместите приложение в корзину. Фоновый агент живёт внутри процесса, автозапуска и системного сервиса нет.

## Windows

Для нативной сборки используйте Rust MSVC, Build Tools с C++, Windows SDK, Node.js, Python 3.12 и NSIS 3.13 в PATH. Пример PowerShell предполагает подготовленные зависимости и каталог `.local/model`. Ключ генератора создаётся однократно.

```powershell
python -m release.package --init --key .local/publisher.key
$env:ND_RELEASE_PUBLIC_KEY = (Get-Content .local/publisher.hex -Raw).Trim()
$env:ND_MODEL_PUBLIC_KEY = (Get-Content .local/model/public.hex -Raw).Trim()
$env:ND_MODEL_BUNDLE = (Resolve-Path .local/model).Path
$env:CARGO_ENCODED_RUSTFLAGS = python -m release.paths --flags
npm ci
npm run icons
npm run build
cargo build --locked --release --bins --example evaluate
npm run tauri -- build --no-bundle
python -m release.paths target/release/nd-update.exe target/release/nd-model.exe
python -m release.package --key .local/publisher.key --source target/release/netdoctor-desktop.exe --target windows-x86_64 --revision 1 --dest .local/win1
python -m tests.updates --source target/release/netdoctor-desktop.exe --tool target/release/nd-update.exe --key .local/publisher.key
makensis /INPUTCHARSET UTF8 "/DOUTPUT=$PWD\.local\NetDoctor-Setup.exe" "/DBUNDLE=$PWD\.local\win1" "/DTOOLS=$PWD\target\release" "/DICON=$PWD\src-tauri\icons\icon.ico" /DMODE=test release/windows.nsi
python -m release.catalog --root .local/installers --key .local/publisher.key --publisher "NetDoctor · локальный стенд" --file windows-x86_64 .local/NetDoctor-Setup.exe
python -m release.catalog --root .local/installers --verify .local/publisher.hex
```

Установщик проверяет [WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution), распаковывает комплект для текущего пользователя, вызывает проверку подписи и автономный E8, создаёт ярлык в меню «Пуск». Удаление выполняется через «Установленные приложения». Закройте все экземпляры и завершите отзыв переданных копий заранее. Подтвердите удаление локальной истории, если она больше не нужна. Запись ключа удаляется через диспетчер учётных данных. При выборе сохранения профиля история остаётся до повторной установки или отдельного удаления.

Для дополнительной проверки на Mac применима [цель Rust с LLVM](https://doc.rust-lang.org/rustc/platform-support/windows-gnullvm.html) с [LLVM-MinGW](https://github.com/mstorsjo/llvm-mingw/releases/tag/20261215). Укажите `x86_64-w64-mingw32-clang` в `CARGO_TARGET_X86_64_PC_WINDOWS_GNULLVM_LINKER` и `CC_x86_64_pc_windows_gnullvm`. Для полученного комплекта ресурсов выполните `npm ci`, `npm run icons` и `npm run build`. После `rustup target add x86_64-pc-windows-gnullvm` используйте `cargo build --locked --release --target x86_64-pc-windows-gnullvm --workspace --bins --features tauri/custom-protocol`. Упаковщику передавайте каталог `target/x86_64-pc-windows-gnullvm/release`. Загрузчик WebView2 должен быть рядом с исполняемым файлом при динамической компоновке. Кросс-сборка не подтверждает запуск на Windows. См. [установку Windows в Tauri](https://v2.tauri.app/distribute/windows-installer/) и [команды NSIS](https://nsis.sourceforge.io/Docs/Chapter4.html).

## Подпись выпуска Windows на площадке издателя

Канал `test` не вызывает службу подписи. Канал `stable` собирайте на отдельном Windows-хосте после проверки исходной версии. Тестовые ключи каталога и приложения на учётную запись издателя не переносятся. Перед `cargo build` закрепите доверенные открытые ключи этой поставки. Не используйте в рабочем выпуске локальную пару из примера выше.

Нужны сертификат подписи кода с разрешённым доступом к его ключу в хранилище `My` текущей учётной записи, Windows SDK и служба меток времени RFC 3161. На этом хосте заранее согласуйте три открытых параметра. Закрытый ключ остаётся у издателя.

| Переменная процесса | Значение |
| --- | --- |
| `ND_SIGNTOOL` | Полный путь к проверенному `signtool.exe` из SDK |
| `ND_WINDOWS_CERT` | Сверенный по отдельному каналу отпечаток сертификата. 40 шестнадцатеричных знаков без пробелов. Он служит для выбора записи в хранилище |
| `ND_TIMESTAMP` | Одобренный открытый адрес HTTPS службы времени без параметров и данных доступа |

Из корня проекта после `npm run tauri -- build --no-bundle` выполните команды ниже для **новой** ревизии. В примере это 4. Для каждой следующей поставки увеличивайте номер и используйте новые пути. `.local/private/updates.key` — выделенный ключ манифеста приложения. Его открытая часть уже должна быть закреплена при сборке. `.local/ThirdPartyNotices.txt` подготовьте по фактическим зависимостям. В PowerShell проверяйте код возврата после каждой внешней команды.

```powershell
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
& $python -I -B release/windows_sign.py sign target/release/netdoctor-desktop.exe target/release/nd-update.exe target/release/nd-model.exe
if ($LASTEXITCODE -ne 0) { throw "Ошибка подписи исполняемых файлов" }
& $python -m release.package --key .local/private/updates.key --source target/release/netdoctor-desktop.exe --target windows-x86_64 --revision 4 --channel stable --dest .local/windows-r4
if ($LASTEXITCODE -ne 0) { throw "Остановите выпуск пакета" }
makensis /INPUTCHARSET UTF8 "/DOUTPUT=$PWD\.local\NetDoctor-Setup-r4.exe" "/DBUNDLE=$PWD\.local\windows-r4" "/DTOOLS=$PWD\target\release" "/DICON=$PWD\src-tauri\icons\icon.ico" "/DNOTICES=$PWD\.local\ThirdPartyNotices.txt" "/DSIGN_PYTHON=$python" /DMODE=install release/windows.nsi
if ($LASTEXITCODE -ne 0) { throw "Сборка остановлена. Не публикуйте выходной файл" }
& $python -I -B release/windows_sign.py verify .local/NetDoctor-Setup-r4.exe
if ($LASTEXITCODE -ne 0) { throw "Ошибка проверки установщика" }
```

[Утилита подписи](../../release/windows_sign.py) подписывает временную копию каждого EXE алгоритмом SHA-256 и запрашивает метку времени с SHA-256. После [проверки SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool) и [сверки сертификата в PowerShell](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.security/get-authenticodesignature) она заменяет один исходный файл. При отказе на втором файле первый уже мог быть подписан. Для повтора возьмите новую копию проверенной сборки. Параметр `/sha1` относится только к поиску сертификата. Проверку загрузчика WebView2 выполняют отдельно с подписью его поставщика.

[Сценарий NSIS](../../release/windows.nsi) сначала сверяет подписи приложения и двух утилит. Затем вызывает [подпись деинсталлятора и установщика](https://nsis.sourceforge.io/Docs/Chapter5.html) при их создании. Запускайте компилятор со штатным переходом в каталог сценария. Ошибка любой проверки прекращает сборку. Не передавайте файлы из каталога неудачной попытки. На чистой Windows установите проверенный файл, повторите `verify` для установленного `Uninstall.exe`, проверьте автономный запуск, обновление, откат и удаление. Только после этого [подпишите опись](catalog.md) для фактического имени файла.

Автоматические [проверки](../../tests/test_windows_sign.py) имитируют ответы инструментов и прерывания. Проверка Windows в CI требует отказа при отсутствии параметров издателя и испытывает установку канала `test`. Реальная подпись, доступ к службе времени и проверка доверия в сети заказчика остаются задачей конкретного выпуска.

## Выпуск и отказ

Параметр `--revision` монотонно растёт для каждого бинарного выпуска. `--percent` задаёт долю от 0 до 100 для фиксированной локальной группы 0…99, выбранной при первой установке. Ревизия, канал, версия приложения, поколение профиля, архитектура и SHA-256 всех файлов входят в подписанный `application.v1`. Один номер нельзя переиспользовать с другим содержимым. Для расширения группы выпустите следующую ревизию после проверки метрик. По умолчанию канал test. Для стабильной поставки нужны `--channel stable` на этапе упаковки и создания каталога, `MODE=install` в NSIS, проверенные OS-подписи приложения, загрузчика и установщика. На Mac до каталога подпишите и нотариализуйте образ. На Windows подпишите также утилиты и деинсталлятор. Храните уведомления об использованных зависимостях с комплектом. Итоговый каталог на каждой ОС можно подписать отдельно. После проверки на соответствующих машинах используйте [объединение каталогов](catalog.md) для общего утверждения и публикации на одном сайте.

Для управляемых локальных поставок запускайте только совместимый `nd-update` с закреплённым открытым ключом. В примере `.local/mac1` и `.local/mac2` — независимо подготовленные каталоги. Windows использует соответствующий exe и каталог `%LOCALAPPDATA%\Programs\NetDoctor\versions`. Прямая копия из DMG не переключается, для управляемого обновления используйте именно запуск через `run`.

```sh
TOOL=target/release/nd-update
STORE=.local/versions
"$TOOL" verify "$STORE" .local/mac1
"$TOOL" test "$STORE" .local/mac1
"$TOOL" check "$STORE"
"$TOOL" run "$STORE"
"$TOOL" test "$STORE" .local/mac2
"$TOOL" status "$STORE"
"$TOOL" rollback "$STORE"
"$TOOL" revoke "$STORE" 2
```

Закройте приложение между запусками. `install` разрешает только стабильный канал. `test` явно включает тестовую группу. После проверки временной копии клиент запускает самопроверку в одноразовом профиле. Указатель меняется атомарно только после её успеха. Прерывание до смены указателя сохраняет рабочую копию. Сначала повторите установку с тем же манифестом. При повреждении или отзыве активной версии каждый запуск проверяет предыдущую. Если испорчены обе, установите более новую совместимую версию. При откате сохраняется максимальный номер. Отзыв локален, удалённое исполнение команд оператором отсутствует. Утилита `remove` требует явного `keep-history` или `erase-history` после имени хранилища. Остаются файлы блокировок и отметки отзыва. Удаление локального ключа лишает возможности отозвать облачные копии с этого профиля. Удаление локальных данных не стирает квитанции у партнёра.

## Прогон на двух ОС

Установите зависимости в отдельной среде командой `python -m pip install -r ml/requirements.txt -r control/requirements.txt`. Выполните `npm ci`, `npm run icons`, `npm run build` и `python -m tests.native` из корня на каждой ОС. Временный издатель и временная модель предназначены только для этого теста. Для поставки заново соберите клиент с нужными открытыми ключами.

Проверка охватывает обучение, установку трёх тестовых ревизий одного приложения, обрыв, порчу, повтор, откат, отзыв и удаление в отдельном каталоге. Затем она сравнивает предсказания, прогоняет переключатели и аудит. В отдельном исполняемом примере `webview` открывается невидимое окно с тем же интерфейсом и мостом команд. Сценарий нажимает «Пример E8», сверяет показанные числа и рекомендацию, повторно читает отчёт, проверяет отказ передачи и очищает временную историю. Команды наблюдения из примера отсутствуют в поставляемом клиенте. Разрешения ОС, подпись издателя и штатный деинсталлятор на чистой машине требуют отдельного испытания.

Для расширенного прогона установите `ND_QUALIFY=1` перед вызовом. В CI он включён при ручном запуске и в ветках `qualification/`. Нужны свободные локальные порты 8711, 8712, 18711, 18712 и более часа непрерывной работы. Результат с платформой, версией и исходным коммитом попадает в сводку задания. См. [границы измерения](monitoring.md).

## Испытание дистрибутива и передачи в CI

При `ND_INSTALLERS=1` расширяется команда `python -m tests.native`. На macOS она создаёт и проверяет образ, сверяет подписанный каталог, подключает его только для чтения, копирует приложение в отдельный каталог, проверяет подпись и отключает образ. Два самостоятельных процесса проходят E8 перед удалением временной копии. Этот тест можно повторить локально. Копирование в системный Applications и проверка пользователем Gatekeeper остаются отдельными шагами.

На Windows установка с `/S` разрешена в тесте только на новой одноразовой машине GitHub. Нужны NSIS 3.13 и WebView2 Runtime. Если уже есть программа, ярлык, запись установки или профиль, тест останавливается. Два установщика с разными номерами устанавливают одну тестовую программу в профиль исполнителя. После каждого проверяются реестр, файлы и автономный E8. Затем идёт откат и запуск штатного удаления с сохранением истории по умолчанию. Тест ждёт исчезновения каталога, ярлыка и регистрации. Выбор уничтожения локальных данных требует отдельной проверки на выделенном профиле.

Для локальной проверки ND-08 после сборки `release` выполните `python -m pip install -r server/requirements.txt` и `python -m tests.native_transfer`. Нужны Google Chrome, готовый веб-интерфейс из `npm run build`, Node, свободный порт 8710 и бинарные файлы PostgreSQL. На Windows переменная `PGBIN` указывает на каталог с initdb.exe, pg_ctl.exe и createdb.exe. На Windows PostgreSQL [отбрасывает права группы администраторов](https://raw.githubusercontent.com/postgres/postgres/REL_17_STABLE/src/common/restricted_token.c). До записи временного пароля сценарий получает идентификатор [текущего пользователя](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/whoami) и через [icacls](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls) предоставляет этому же пользователю явный доступ внутри свежего каталога nd-transfer. Кластер использует SCRAM. Общие права на временный каталог ОС не меняются. На macOS нужен pg_config в PATH. Не запускайте другие стенды одновременно. Тест создаёт базу с отдельным доступом по IPv4 loopback, проверяет каталог данных до назначения ролей и удаляет кластер после сверки квитанции. В CI его запускает `ND_TRANSFER=1`. Метка `release` здесь означает оптимизированную сборку консольного клиента. Сервер, роли, HTTP и очередь настоящие. Данные и система обращений тестовые. Условия публикации приложения остаются прежними.

При подготовке к распространению добавьте в образ `--notices <путь>` для `release.macos` и в команду makensis параметр `/DNOTICES=<путь>` до имени сценария. Убедитесь, что файл ThirdPartyNotices.txt соответствует фактическому составу зависимостей.
