# Подкачка MoE-экспертов (CG-NSREP v5) во встроенном llama.cpp

Встроенный `llama-server` собирается из llama.cpp, закреплённого на коммите
[`115deee`](https://github.com/ggml-org/llama.cpp/commit/115deee8ecfbbacb1ab8a6137b62aac1f2f0724d).
Поверх накладывается патч [`patches/llama.cpp/0001-cg-nsrep-v5-expert-paging.patch`](../patches/llama.cpp/0001-cg-nsrep-v5-expert-paging.patch).
Его применяет `scripts/build-image/build-llama.sh`. В `/etc/aios/llama-version` образа записано `115deee+cg-nsrep-v5`.

Патч нужен для случая, когда модель больше RAM и веса читаются через mmap (page cache), как у Qwen3-Next-80B-A3B на ПК
с 16–32 ГБ. Он добавляет в llama-server:

- `--expert-paging-mib N` — бюджет учёта резидентных экспертов в МиБ. `0` — патч выключен, поведение как у
  исходного llama.cpp. Веса не копируются: используются `madvise(MADV_WILLNEED)` по смещениям в файле и
  упорядоченный по файлу проход экспертов на prefill.
- `--expert-prefetch off|shadow|cooc|blend|multisig` — предсказатель следующих экспертов. Лучший замер был с `off`.
- `--expert-prefetch-topk`, `--expert-prefetch-tau`, `--expert-io-threads`, `--[no-]expert-prefill-sweep` — тонкая настройка.

## Что включает aiosd

Если выбранная модель — MoE, aiosd добавляет `--expert-prefetch off --expert-paging-mib N`. MoE определяется по
`<arch>.expert_count` в метаданных GGUF, а если их не прочитать — по имени файла (`A3B`, `MoE`, `8x7B`).
Бюджет N — до 6144 МиБ, но не больше 30 % RAM и половины свободной памяти, кратно 256. Например, 20 ГБ → 6144,
4 ГБ → 1024. Если получается меньше 256 МиБ, флаги не добавляются (`aios.embedded.expert_paging_args`).

Для плотных моделей (Qwen3-1.7B, Qwen3-8B) флаги не добавляются.

Флаги также не добавляются, если:

- в `engine.builtin.extra_args` уже есть `--expert-*`;
- задано `engine.builtin.expert_paging: false`;
- бинарник собран без патча (aiosd проверяет `llama-server --help`).

## Замер (05.12.2026)

ПК i7-7700K, WSL с 20 ГБ RAM, Qwen3-Next-80B-A3B-Instruct Q4_K_M (~48 ГБ, модель больше RAM), ctx 8192, 4 потока:

| | генерация, ток/с | prompt, ток/с | TTFT, с |
|---|---|---|---|
| llama.cpp 115deee без патча | 2.67 | 9.8 | 69.1 |
| + CG-NSREP v5 (`--expert-prefetch off --expert-paging-mib 6144`) | **3.54** | **16.3** | **41.7** |

Вывод при жадной генерации побайтно совпадает с исходным llama.cpp. Совпадение проверено также на маленькой
MoE (granite-3.0-1b-a400m, 32 эксперта) в разных режимах и при 2/4 потоках. Когда модель целиком в RAM, патч
ничего не ускоряет: на granite генерация на 15–20 % медленнее из-за накладных расходов, поэтому для маленьких MoE
выигрыша нет.

Патч, протокол и бенчмарк: [arena-eval, ветка `arena/07b18d91-arena-eval`, коммит `66d7e32`](https://github.com/luchanorip-cell/arena-eval/tree/66d7e32/queue/2026-12-04-001-qwen3-next-weak-hw-v5)
(файл `work/patches/0001-llama.cpp-115deee-cg-nsrep-v5.patch`, sha256 `6b8d08a3…a6`). Это приватный репозиторий.
Вариант v6 с чекпоинтами не используется: он нарушает побайтное совпадение вывода.
