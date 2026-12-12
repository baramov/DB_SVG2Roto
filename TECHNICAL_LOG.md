# DB_SVG2Roto — технический журнал

Состояние на релиз **v1.0.0**. Документ для передачи в новый чат: что сделано, почему именно так,
какие факты о Nuke проверены экспериментально, где лежат грабли и что осталось.

---

## 1. Что это

Конвертер SVG → Roto для Foundry Nuke. Один файл, только стандартная библиотека Python,
без внешних зависимостей. Парсит SVG целиком сам (пути, трансформации, CSS, цвета, обводки)
и собирает дерево кривых через `nuke.rotopaint`.

Репозиторий: `https://github.com/baramov/DB_SVG2Roto`, тег `v1.0.0`.

```
DB_SVG2Roto/            дерево чистое, тег v1.0.0
├── DB_SVG2Roto/
│   ├── db_svg2roto.py      1940 строк, весь конвертер
│   └── menu.py               15 строк, регистрация в меню
├── tests/
│   ├── run_tests.py         149 строк, драйвер (обычный python3)
│   ├── nuke_checks.py       652 строки, проверки внутри Nuke
│   └── svg/                  25 фикстур
├── _source/
│   ├── svgtoroto.py         исходная версия «для вдохновения», в git
│   └── other/               4 реальных SVG для ручных проверок, вне git
├── README.md
└── TECHNICAL_LOG.md        этот файл
```

`_source/svgtoroto.py` — старая версия, из неё взяты: таблица 147 цветов и приём `{px …} idem`
для feather-кривой. Больше ничего: она падала на `<rect>` без `rx`, игнорировала
`defs`/`use`/`style`/`transform`, не парсила дуги и не разворачивала обводки.

---

## 2. Пайплайн

```
ET.parse
  → _parse_css_styles            правила из <style>
  → viewBox / fit_mode           масштаб в формат ноды
  → создание ноды (Roto / RotoPaint, опционально переиспользование выделения)
  → walk_element (рекурсивно)    собирает дерево ОПИСАНИЙ (dict), не ноды
      → _get_computed_style      каскад + наследование
      → _parse_transform         матрица
      → _shape_element_to_subpaths → _parse_svg_path_d / примитивы
      → _mat_apply               печём матрицу в точки
      → _sample_subpath_points   полигон для классификации и обводок
      → _classify_contours       дырки по fill-rule
      → shape_descriptor(...)    в список описаний
  → materialize                  создание нод в ОБРАТНОМ порядке рисования
  → _normalise_feather_curves    правка сериализации: feather = контур
  → curves_knob.changed()
```

Ключевая архитектурная деталь: **сначала описываем, потом создаём**. Причина в разделе 5.4.

---

## 3. Публичный API

```python
svg_to_nuke_roto(svg_path=None, node_class="Roto", fit_mode="none",
                 flip_y=True, expand_strokes=True, reuse_selection=True,
                 hole_mode="subtract")
    -> nuke.Node | None

svg_to_roto()          # точка входа для меню: диалог + сообщение о предупреждениях
get_warnings()         # список предупреждений последней конвертации
```

| Параметр | Дефолт | Смысл |
|---|---|---|
| `svg_path` | `None` | Файл. Если не задан — `nuke.getFilename`. |
| `node_class` | `"Roto"` | `"Roto"` или `"RotoPaint"`. Игнорируется при переиспользовании. |
| `fit_mode` | `"none"` | `none` = 1 юнит SVG = 1 пиксель; `contain`/`cover`/`stretch` — вписать в формат ноды. |
| `flip_y` | `True` | Зеркалит Y (SVG считает вниз). |
| `expand_strokes` | `True` | Обводки разворачиваются в заливку. |
| `reuse_selection` | `True` | Если выделена ровно одна Roto/RotoPaint — добавляет в неё. |
| `hole_mode` | `"subtract"` | `subtract` — дырка вычитается (отдельные шейпы); `contour` — дырка вписана в контур (сохраняет слои). |

Возвращает созданную/использованную ноду, `None` если диалог отменён.
Новая нода получает `label = "SVG: <имя файла>"`.

### Предупреждения (`_warn`, дедуплицируются по тексту)

Парсер: нет начального moveto, данные после closepath, битые параметры дуги, неизвестная
команда, парсер не продвинулся, битые данные пути.
Стили: `url(...)` (градиенты/паттерны), `currentColor`, невалидный/неизвестный цвет.
Структура: `text`/`tspan`/`image`/`foreignObject`/`symbol` не конвертируются, `clip-path`/`mask`,
`filter`, `stroke-dasharray`, дырка не внутри контура, дырка без родителя.
Параметры: неизвестный `hole_mode`/`node_class`/`fit_mode` (с откатом на дефолт).

---

## 4. Меню и развёртывание

`menu.py`:

```python
sys.dont_write_bytecode = True          # до импорта модуля
import nuke
toolbar = nuke.menu("Nuke")
db_tools_menu = toolbar.addMenu("DB Tools")
db_svg2roto_menu = db_tools_menu.addMenu("DB SVG 2 Roto")
import db_svg2roto
db_svg2roto_menu.addCommand('SVG 2 Roto', 'db_svg2roto.svg_to_roto()', shortcutContext=2)
```

Установка: папку целиком в plugin path, плюс `nuke.pluginAddPath('./DB_SVG2Roto')` в `init.py`.
Рабочее окружение автора: `~/.nuke/WorkTools/Scripts/DB_SVG2Roto/`, путь регистрируется в
`~/.nuke/WorkTools/Scripts/init.py` (рядом с `DB_Backdrop`).

**После любой правки в репозитории копии надо обновлять** — это копии, не симлинки.
Модуль кешируется в сессии: без перезапуска Nuke изменения не подхватятся.

Undo отдельно открывать не нужно: `Menu.addCommand` сам оборачивает команду в undo-группу.

---

## 5. Проверенные факты о Nuke (самое ценное)

Всё ниже измерено на Nuke 17.0v4 и перепроверено на 15.2v9. Не переучивать по памяти —
эти вещи в документации либо не описаны, либо описаны неверно.

### 5.1 Порядок детей слоя

Композитинг идёт **от последнего ребёнка к первому**. Значит `children[0]` — самый верхний,
а «порядок рисования» (SVG) = перевёрнутый список детей. Ошибка здесь приводит к тому, что
первый элемент документа накрывает все остальные (у нас так белая подложка скрывала всю графику).

### 5.2 Roto НЕ изолирует слои

Дерево сплющивается в один поток композитинга. Шейп с `bm=12` («minus») вычитается из **всего**,
что скомпоновано до него, включая другие слои и другие элементы. Отсюда:
- дырка прорезает подложку, а не «показывает» её;
- кольцо обводки выедает заливку под собой.

### 5.3 `Layer.insert()` роняет Nuke

После `layer.insert(0, shape)` создание следующего `rp.Shape(...)` даёт **SIGSEGV**.
Не «медленно» или «неправильно», а падение без трейсбека. Проверено несколько раз.
Поэтому: строим описания в Python, затем добавляем **только через `append`** в обратном порядке.

### 5.4 `Shape.setFlag()` не влияет на рендер

`setFlag(rp.FlagType.eOpenFlag/eOpenSpline, True)` пишет флаги *элемента*, а рендер читает
флаги *кривой* (битовая маска в сериализации). Открытый сплайн получается только правкой
сериализации (бит `1<<20`), и тогда он рисуется **хайрлайном в 1 px** — `osw`, `osf`,
`openspline_width` на Alpha не влияют (проверено и в Roto, и в RotoPaint).
Вывод: открытых шейпов не делаем, обводки разворачиваем в заливку.

### 5.5 Атрибуты

Имена — строковые константы `AnimAttributes`: `opc`, `bm`, `inv`, `vis`, `r`, `g`, `b`, `a`,
`fo`, `fx`, `fy`, `ff`, `ft`, `osw`, `osf`, …
`attrs.set(name, value)` принимает **любую строку без валидации** — опечатка молча создаёт
мусорный атрибут (так в исходном коде жил несуществующий `cls`). `attrs.getValue(time, name)`.

Атрибута «замкнутость» не существует: шейпы в Nuke всегда замкнуты.

`bm=12` — «minus» (из перечисления `blending_mode` ноды: over 0, max 1, multiply 2, min 4,
screen 5, plus 7, overlay 8, soft-light 9, hard-light 10, from 11, minus 12, difference 13,
exclusion 14).

### 5.6 Feather: `featherCenter` — смещение, но сериализация пустая

`ShapeControlPoint.featherCenter` — **смещение** от точки (0,0 = feather совпадает с контуром).
Но сам Python API **всегда** пишет в сериализации вторую кривую с пустыми точками `{p {} {} …}`,
и Nuke, не найдя позиций feather, уводит его кривую в **начало координат** — получается веер
линий по всему кадру.

Собственный формат сохранения Nuke пишет иначе:

```
{curvegroup NAME 512 bezier
  {{cc
    {f 8192}
    {px x41880000
     {ltan_x ltan_y}
     {center_x center_y}
     {rtan_x rtan_y}}}  idem}      ← idem = feather-кривая идентична контуру
```

`idem` переживает round-trip через `fromScript`, а просто **удалить** вторую кривую нельзя —
шейп перестаёт рендериться вообще (альфа 0). Поэтому конвертер после сборки дерева переписывает
сериализацию `toScript(False)` в эту форму и возвращает через `fromScript`.

Реализация: `_rewrite_curves` (обходит `{curvegroup}` и переписывает кривые), `_brace_end`
(поиск парной скобки), `_normalise_feather_curves` (взять `toScript` → переписать → `fromScript`).
Проверка в стенде: каждый шейп обязан содержать `{px` и `idem`, иначе тест падает.

`fo` (feather on) на мат не влияет; проблема была именно в сериализации.

### 5.7 Разбор пути

Флаг дуги — **один символ**. Минифицированная запись `a40 20 0 01160 0` — это
`rx=40 ry=20 rot=0 large=0 sweep=1 x=160 y=0`. Токенизация «сначала все числа» ломается.
Парсер сделан сканером по требованию (`_PathScanner`), тип аргумента знает вызывающий.
Плюс защита от зацикливания: если команда не съела ни одного токена — стоп.

### 5.8 Измерения

- `node.sample(c, x, y)` — значение пикселя, в который попадает (x, y); целые координаты
  на углу пикселя, для центра прибавлять 0.5.
- Проверять геометрию удобно через контрольные точки (`shape[i].center.getPosition(0)`), а
  визуальный результат — ASCII-картой из `sample()` по сетке. Это быстрее и надёжнее, чем
  смотреть глазами.
- Независимый эталон: `qlmanage -t -s 512 -o outdir file.svg` даёт PNG, который Nuke читает
  Read-нодой. Учитывать, что qlmanage применяет цветовой профиль (красный `#E3000B` он
  показывает как 0.77 вместо 0.89).

### 5.9 Терминальный режим Nuke (`nuke -t -q script.py`)

- Работает headless, exit-code пробрасывается, `sys.argv` доходит.
- **Одиночный числовой аргумент съедается** как frame range → передавать `--case=name`.
- `sys.path[0]` — это plugin-директория, **не** папка скрипта.
- `nuke.menu()` падает с `not in GUI mode` — регистрацию меню headless не проверить.
  Поэтому `menu.py` валидируется статически (парсим `addCommand` и проверяем, что функция есть).
- `nuke.ProgressTask` работает; `nuke.Undo.disabled()` = True.

### 5.10 Прочее

- `evaluate(0|1, frame)` у шейпа возвращает `CubicCurve` только с `getPoint`; сравнивать
  основную и feather-кривую по одинаковому `t` бессмысленно (разная параметризация).
- `toScript(False)` → `fromScript` для наших деревьев без потерь: точки, цвет, `opc`, альфа
  проверены. Но `{cc}` с пустыми точками при этом сохраняется — см. 5.6.
- `Layer` и `Shape` создаются от `curves`-кноба, наполняются до вставки в дерево, это нормально.

---

## 6. Решения и их цена

| Решение | Почему | Цена |
|---|---|---|
| Шейпы всегда замкнуты | открытых в Nuke нет (§5.4) | нельзя получить centerline |
| Обводки → заливка контуром | см. §5.4 | много точек, полилиния вместо кривой |
| Плотность обводки от длины (шаг 8 px, 4…64) | фикс. 12 точек на кривую: грубо на больших, избыточно на малых | — |
| Прямые сегменты с нулевыми ручками | настоящие тангенты 1/3–2/3 давали ручки на каждом угле | — |
| `transform` печётся в точки | точная геометрия, простая математика | у шейпа нет редактируемого Transform |
| `fit_mode="none"` по умолчанию | 1:1 — предсказуемо для композа | для иконок нужен `contain` |
| `hole_mode="subtract"` по умолчанию | чистые отдельные шейпы, нет разрезов | дырка прорезает нижние элементы: слоистые логотипы рассыпаются |
| `contour` как опция | сохраняет слоистость (это SVG-семантика) | видимый разрез в контуре шейпа |
| Описания → `append` в обратном порядке | §5.3 | — |
| Нормализация feather через сериализацию | §5.6 | зависит от текстового формата .nk |

### Дырки: как считается

`_classify_contours(poligons, fill_rule)`:
- глубина = сколько других контуров содержит первую точку;
- направление = знак `_signed_area`;
- `evenodd`: залит, если глубина чётная;
- `nonzero`: залит, если сумма направлений (своё + содержащих) ≠ 0;
- дырка = не залит.

Порядок вывода в `subtract` — по возрастанию глубины (внешний контур раньше), потому что
композитинг идёт от последнего ребёнка к первому.

Разрез в `contour` прокладывается из **ближайшей точки на контуре** (сегмент расщепляется
по де Кастельо), чтобы не пересечь другие дырки; если всё равно пересекает — откат на пару
вершин. Самый длинный разрез на LEGO: 73 px → 14 px.

---

## 7. Тестовый стенд

```bash
python3 tests/run_tests.py                 # всё, Nuke ищется автоматически
python3 tests/run_tests.py --case=hole_evenodd --dump
python3 tests/run_tests.py --nuke=/Applications/Nuke15.2v9/Nuke15.2v9.app/Contents/MacOS/Nuke15.2
python3 tests/run_tests.py --timeout=90 --verbose
```

Драйвер запускает **каждую фикстуру отдельным процессом** Nuke с таймаутом — зависание парсера
ловится как `[HANG]`, а не блокирует прогон. Код возврата: 0 / 1 (fail) / 2 (setup error).

Одна фикстура = один SVG = один кейс в `CASES` внутри `nuke_checks.py`. Кейс задаёт:
`format` (формат рут-ноды), `options` (аргументы конвертера), `output`, `shape_count`,
`shapes` (по имени или индексу: `points`, `tangents`, `zero_tangents`, `max_points`,
`attributes`), `samples` (альфа), `colors` (RGB), `warnings` (подстроки), `node_class`.

Глобальные проверки на каждом кейсе: feather-кривая = контур, команды из `menu.py` существуют.

| Фикстура | Что проверяет |
|---|---|
| basic_shapes | rect + circle, точные точки, нулевые тангенты, альфа |
| hole_evenodd / hole_nonzero / hole_nested3 | классификация дырок по правилу заливки, вложенность 3 уровня |
| hole_overflow | дырка не внутри контура → предупреждение, не падение |
| curve_cubic / curve_quad / curve_smooth_quad | C+S, Q, Q+T: точки и тангенты точно |
| arcs | дуги: масштабирование радиусов, abs/rel |
| arcflags_min | минифицированные флаги дуг (регрессия на IndexError) |
| malformed_trailing | данные после closepath (регрессия на зависание) |
| transform_use_css | `g`/`transform`/`use`/`defs`/`style`/`class` + кольцо обводки |
| wide_viewbox / viewport_mismatch | `fit_mode="none"`, отсутствие вертикального сжатия |
| aspect_align | `preserveAspectRatio` + `contain` |
| colors | 147 имён, проценты в `rgb()`, `hsl()` |
| css_cascade | приоритет: атрибут < тег < класс < id |
| display_visibility | `display:none` на поддерево, `visibility` с переопределением |
| zorder | порядок наложения элементов по цвету |
| backdrop / backdrop_contour | два режима дырок: прорезка vs просвечивание |
| stroke_ring | замкнутая обводка → кольцо |
| strokes | линия, round cap, join, ограничение числа точек |
| rotopaint_node | `node_class="RotoPaint"` |
| stress | градиент, clipPath, text, dash, `use` на группу: уцелевшая геометрия + предупреждения |

Стенд на момент релиза: **25/25 на Nuke 17.0v4 и 15.2v9**.

---

## 8. Что парсится и что нет

**Парсится:** `<path>` (`M L H V C S Q T A Z`, абсолютные и относительные, неявные повторы,
склеенные числа, дуги), `<rect>` (в т.ч. скруглённые), `<circle>`, `<ellipse>`, `<line>`,
`<polyline>`, `<polygon>`; вложенные `<g>` → слои; `transform` (translate/scale/rotate/skew/
matrix); `<use>` (`href` и `xlink:href`, в т.ч. на группы в `<defs>`); `<style>` (тег/класс/id,
inline `style`, presentation-атрибуты, наследование, `opacity`/`fill-opacity`/`stroke-opacity`,
`display`, `visibility`); цвета: 147 имён + `#rgb/#rgba/#rrggbb/#rrggbbaa` + `rgb()/rgba()/
hsl()/hsla()` с процентами; `fill-rule`; обводки с `stroke-width`, `stroke-linecap`.

**Не парсится (предупреждение, геометрия сохраняется):** `clipPath`, `mask`, `filter`,
градиенты/паттерны, `text`, `image`, `foreignObject`, `symbol`, `stroke-dasharray`.
`stroke-linejoin` аппроксимируется: miter limit соблюдается, round/bevel становятся плоскими.

**Ограничения по природе Nuke:** открытых шейпов нет; у шейпа нет редактируемого Transform;
обводка — только контуром; дырка в `subtract` прорезает всё ниже, в `contour` оставляет разрез.

---

## 9. История коммитов (что каждый решал)

```
f8e2efa docs: describe the subtract hole default and the contour alternative
5e265f2 fix(roto): make the feather curve follow the outline, default holes to subtract
2146b55 feat(roto): route hole cuts so they stay inside the filled band
78b1998 fix(roto): switch feather off, it was pointing at the frame corner
e6c8274 feat(roto): make the hole strategy a switch
97845ab fix(roto): leave the shape feather at the Nuke default
c6d9842 fix(roto): keep document paint order and cut holes with banded contours
c98d0eb test: stop the harness from leaving __pycache__ behind
91c9c20 docs: add README
0d264ff feat: warn about unsupported SVG features instead of dropping them
f1e774a feat(stroke): adaptive outline sampling and closed stroke rings
6b303ec feat: add menu entry point, node options and progress
129081f feat(svg): correct CSS cascade, full colour table and inheritance
cf05290 fix(roto): correct holes, closed shapes and straight edge handles
e145e7e fix(parser): robust path scanner and command state machine
b36cb1d docs: translate comments and docstrings to English
b0422d9 test: add nuke -t fixture harness
c671805 fix: remove command hotkey          } до этой сессии
e4b583c feat: add menu.py                   }
f0eb5c8 feat: add base code                 }
a4ab808 chore: init repository              }
```

Обратите внимание: коммиты `78b1998` и `5e265f2` частично противоречат друг другу.
Итоговое и правильное — `5e265f2` (feather правится сериализацией, `fo` не при чём).
Если история когда-нибудь будет переписываться, `78b1998` и `97845ab` можно схлопнуть.

---

## 10. Грабли репозитория

- Комментарии и докстринги — **только на английском**. Русский в `db_svg2roto.py` вычищен.
- Бэкапы не делаются, контроль через git. Исключение: правка `~/.nuke/**` — там копия в
  `_backup/`.
- Промежуточные скрипты — в `_temporary/` (в `.gitignore`), `_*` игнорируется целиком.
- `tests/nuke_checks.py` ставит `sys.dont_write_bytecode = True` до импорта конвертера —
  иначе в `DB_SVG2Roto/` появляется `__pycache__`.
- Фикстуры для реальных проблемных файлов кладутся в `_source/other/` (вне git), но в
  `tests/svg/` нужен минимальный воспроизводящий пример.

---

## 11. Что осталось / возможные шаги

1. **`contour` и разрез.** Разрез в контуре виден в Viewer (в рендере его нет: альфа и цвет
   вдоль него ровные). Если это станет блокером — единственный путь — не текстовый формат, а
   полноценная булева геометрия (пересечение контуров), то есть отдельный модуль полигонов.
2. **Обводки как безье.** Сейчас контур обводки — полилиния с нулевыми ручками. Можно
   аппроксимировать смещённые кривые кубиками: точек станет в разы меньше, вид — глаже.
3. **`stroke-linejoin`.** Round/bevel сейчас плоские. Нужны вставки дуг/фасок в
   `_offset_polyline`.
4. **Градиенты.** Сейчас `url(#…)` → чёрный + предупреждение. Можно раскладывать на 2–3
   полосы-заливки по доминирующим стопам (для рото-мата это обычно не важно).
5. **`viewBox` с `preserveAspectRatio="slice"`** — маппинг есть только для `meet`.
6. **Производительность.** `_classify_contours` — O(n²) по числу контуров, `_sample_subpath_points`
   даёт до 64 точек на сегмент. На очень сложных файлах стоит замерить и, если нужно,
   ограничить выборку для классификации.
7. **Прогресс-бар** обновляется по элементам; для файлов на тысячи путей есть смысл добавить
   отмену (`ProgressTask.isCancelled`) с удалением ноды.

---

## 12. Как быстро проверить гипотезу в этом проекте

Шаблон для разового исследования (не коммитить):

```python
import sys
sys.dont_write_bytecode = True          # иначе появится __pycache__
import nuke
sys.path.insert(0, "/Volumes/DBWorks/CGDev/Nuke/Scripts/DB_SVG2Roto/DB_SVG2Roto")
import db_svg2roto as m

nuke.root()["format"].setValue(nuke.addFormat("200 200 1.0 t200"))
m.svg_to_nuke_roto(svg_path="...", fit_mode="none")
node = [n for n in nuke.allNodes() if n.Class() in ("Roto", "RotoPaint")][0]
node["output"].setValue("rgba")          # иначе только альфа
node["curves"].changed()
print(node.sample("a", 100.5, 100.5))
print(m.get_warnings())
```

Запуск: `Nuke17.0 -t -q script.py`. Печатать с `flush=True` — иначе при падении Nuke вывод
теряется. Для структурного дампа: `node["curves"].rootLayer` и рекурсивный обход, у шейпов —
`shape.name`, `len(shape)`, `shape[i].center.getPosition(0)`, `getAttributes().getValue(0, …)`.
