# Перенос «F#CK ALL — Супер-дисциплина» на новый Mac (MacBook Air 2025 / Apple Silicon ARM64)

Эта инструкция описывает полный перенос проекта со старого MacBook (Intel x86_64, macOS Monterey 12) на новый Mac (**MacBook Air 2025, Apple Silicon ARM64, macOS Sequoia / новее**): запуск **веб-версии**, **macOS `.app`**, **TUI** и настройку глобальной команды **`fckall`** из любой папки терминала.

---

## 1. На старом Mac: создайте согласованный бэкап базы данных

**Важно:** не копируйте работающий файл `data.db` обычным `cp`, если существуют файлы `data.db-wal` / `data.db-shm`. Используйте встроенный **SQLite Online Backup API**:

- В TUI: откройте `Импорт / экспорт` (`F4` → `2`) и нажмите `b` («Бэкап SQLite .db»).
- Или в веб-версии: скачайте `/backup.db`.
- Или из терминала в папке проекта:
  ```bash
  .venv/bin/python -c "from fckall.core import models; print(models.backup_database('~/Desktop/fckall-backup.db'))"
  ```

Проверьте целостность резервной копии:
```bash
sqlite3 ~/Desktop/fckall-backup.db "PRAGMA integrity_check;"
# Ожидаемый вывод: ok
```

---

## 2. На новом MacBook Air 2025: клонируйте проект и перенесите базу

1. Установите Xcode Command Line Tools (нужны для `git`, `python3` и сборки `.app` через `swiftc`):
   ```bash
   xcode-select --install
   ```
   При необходимости поставьте свежий Python 3.12+ через [Homebrew](https://brew.sh/) (`brew install python@3.12`) или с [python.org](https://www.python.org/downloads/macos/).
2. Склонируйте репозиторий с GitHub (например, в `~/Projects/fckall`):
   ```bash
   mkdir -p ~/Projects
   cd ~/Projects
   git clone <URL_ВАШЕГО_РЕПОЗИТОРИЯ> fckall
   cd fckall
   ```
3. Положите проверенный бэкап базы в корень проекта под именем `data.db` и закройте доступ для других пользователей:
   ```bash
   cp ~/Desktop/fckall-backup.db ~/Projects/fckall/data.db
   chmod 600 ~/Projects/fckall/data.db
   ```

---

## 3. Создайте чистое виртуальное окружение под Apple Silicon (ARM64)

Никогда не переносите `.venv` со старого Intel Mac — создайте его заново под архитектуру `arm64`:

```bash
cd ~/Projects/fckall
python3 -m venv .venv
.venv/bin/pip install --upgrade pip setuptools wheel
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install --no-build-isolation --no-deps -e .
```

Убедитесь, что используется нативный `arm64` и все тесты проходят:
```bash
.venv/bin/python -c "import platform; print(platform.machine(), platform.python_version())"
.venv/bin/python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 4. Запуск всех трёх версий на новом Mac

### А. Терминальное приложение (TUI)
```bash
./fckall-tui
```

### Б. Веб-версия
```bash
.venv/bin/fckall-web --open-browser
# или двойной клик по run.command
```

### В. Нативное приложение macOS `.app` (нативный `arm64`)
Скрипт `desktop/build_app.sh` автоматически определяет `arm64` через `uname -m`, компилирует нативный бинарник, прописывает актуальный `SDProjectPath` в `Info.plist` и устанавливает `F#CK ALL.app` в `/Applications`:

```bash
cd ~/Projects/fckall
./desktop/build_app.sh --install
```

*(Если вы когда-либо переместите папку проекта, либо пересоберите `.app` командой выше, либо обновите `SDProjectPath` вручную:)*
```bash
/usr/libexec/PlistBuddy -c "Set :SDProjectPath /НОВЫЙ/ПУТЬ/К/ПРОЕКТУ" "/Applications/F#CK ALL.app/Contents/Info.plist"
```

Проверка, что TUI видит базу `.app`:
```bash
./fckall-tui --app-db --no-splash
```

---

## 5. Как запускать терминальную версию командой `fckall` из любой папки

После установки пакета в `.venv` (шаг 3) внутри проекта уже есть готовый скрипт `./fckall-tui` (и бинарник `.venv/bin/fckall`), который сам находит корень репозитория и его `.venv`, независимо от текущей рабочей директории.

Выберите любой из двух способов (способ 1 — самый чистый и работает во всех оболочках `zsh`/`bash`, а также в скриптах):

### Способ 1 (рекомендуемый): симлинк в `~/.local/bin/fckall`

1. Создайте папку `~/.local/bin` и поставьте символическую ссылку на `./fckall-tui`:
   ```bash
   mkdir -p ~/.local/bin
   ln -sf ~/Projects/fckall/fckall-tui ~/.local/bin/fckall
   ```
   *(Укажите ваш фактический путь к проекту, например `/Users/aleksandr/vibe/fckall-tui` на текущем Mac.)*

2. Убедитесь, что `~/.local/bin` добавлен в `PATH` в файле `~/.zshrc` (на macOS стандартная оболочка — `zsh`):
   ```bash
   echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
   source ~/.zshrc
   ```

3. Проверьте из любой папки:
   ```bash
   cd ~
   which fckall
   fckall --help
   fckall
   ```

*(Точно так же можно сделать команду на вашем текущем MacBook на Monterey: `mkdir -p ~/.local/bin && ln -sf /Users/aleksandr/vibe/fckall-tui ~/.local/bin/fckall`.)*

### Способ 2 (альтернатива): alias в `~/.zshrc`

```bash
echo 'alias fckall="$HOME/Projects/fckall/fckall-tui"' >> ~/.zshrc
source ~/.zshrc
```

После этого команда `fckall` (а также `fckall --no-splash`, `fckall --app-db`, `fckall --no-color`, `fckall --ascii`) будет работать из любой папки вашего Mac.
