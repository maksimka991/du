# Архітектура бази даних: Варіант Б (4-шарова SQLite) + текстові/JSON файли

Цей документ фіксує цільову архітектуру зберігання даних для додатку **Deutsch im Kontext** з урахуванням 11 контекстних вправ ([EXERCISES_ROADMAP.md](EXERCISES_ROADMAP.md)) та 10 граматичних розділів ([GRAMMAR_MODULES_PLAN.md](GRAMMAR_MODULES_PLAN.md)).

---

## 1. Загальний принцип: Прозорі файли + 4-шаровий движок SQLite

Ми поєднуємо зручність читабельних файлів (для користувача, Git та LLM) із потужністю реляційної бази SQLite:

1. **Джерело контенту у папці `data/` (під Git):**
   * `data/vocab/` — вихідні списки слів користувача у простому текстовому форматі:
     * `user_vocabulary_full.txt` (основний словник за датами уроків)
     * `strong_verbs.txt` (власний список сильних/неправильних дієслів)
     * `preposition_verbs.txt` (власний список дієслів із прийменниками та керуванням)
   * `data/packs/` — згенеровані LLM JSON-пакети з реченнями, розбором токенів, міні-діалогами, перебудовами (`Context Remix`), парами-близнюками та мікро-історіями.
2. **Робоча локальна база у `.du-data/du_learning.db` (ігнорується Git):**
   * Збирає всі слова, зв'язки та вправи в єдину реляційну модель без дублювання.
   * Зберігає історію повторень, прогрес по словах і граматичних темах, а також кеш MP3-озвучки (`.du-data/audio/`) так, що повторний імпорт файлів **ніколи не затирає прогрес**.

---

## 2. Поділ за частинами мови (`words` + типізована морфологія)

**Рішення:** усі слова живуть в **одній головній таблиці `words`** (щоб кожен зв'язок із реченнями, історіями, вправами та повтореннями завжди посилався на єдиний `word_id` без складних `JOIN`-ів між 5 таблицями), але кожне слово має:
* обов'язковий тип **`pos`**: `noun` | `verb` | `adj` | `adv` | `connector` | `question` | `phrase`;
* швидкі фільтрові прапорці/атрибути (напр. `gender`, `verb_class`, `prefix_type`, `is_reflexive`, `connector_order`);
* строго типізований блок **`morphology_json`** (валідується через Pydantic-схеми для кожної частини мови):

| Частина мови (`pos`) | Що зберігається в `morphology_json` | Для яких вправ / розділів потрібно |
| :--- | :--- | :--- |
| **`noun`** (іменник) | `article` (`der/die/das`), `plural` (`die Anwälte`), `plural_only` (`true` для `die Niederlande`), `declension` (`n_declension`), `genitive_sg` | Артиклі й відмінки, `Wechselpräpositionen`, пастка жіночого `der` у Dativ, попапи |
| **`verb`** (дієслово) | `verb_class` (`strong / weak / mixed / modal`), `praesens_du` (`du g[i]bst`), `praesens_er` (`er g[i]bt`), `praeteritum` (`gab`), `perfekt_aux` (`haben / sein`), `partizip2` (`gegeben`), `prefix_type` (`trennbar / untrennbar / none`), `is_reflexive` (`akk / dat / false`), `rektion` (`[{prep, case, q_person, q_thing, da_form}]`), `constructions` | Сильні дієслова (4 форми), Модальні, Прийменникове керування, Префікси, Зворотні дієслова |
| **`adj`** (прикметник) | `comparative` (`höher`, `besser`), `superlative` (`am höchsten`), `antonym` (`hell ↔ dunkel`, `sauber ↔ schmutzig`), `synonym_note` (`günstig vs billig`) | Закінчення прикметників перед іменником, речення-близнюки, ступені порівняння |
| **`connector`** (зв'язка) | `word_order` (`pos_0 / pos_1_inversion / subordinate_end`), `meaning_group` (`reason / consequence / contrast / time / purpose`), `synonyms` (`weil ↔ denn ↔ deshalb`) | Розділ «Слова-зв'язки» («Світлофор порядку слів», перефразування, перевертання речення) |
| **`question`** (питальне слово) | `case_role` (`Nom / Akk / Dat`), `question_group` (`location / person / time / choice`), `contrast_peers` (`Wo / Wohin / Woher`) | Розділ «Питальні слова» (Reverse Q&A, трійки-пастки, непрямі питання) |
| **`phrase`** (стала фраза / колокація) | `collocation_noun`, `collocation_verb`, `case_required`, `usage_note` (`einen Fehler machen`, `Pech haben`, `am Telefon sprechen`) | Колокації в `Smart Cloze`, міні-діалоги |

---

## 3. Чотири шари бази даних SQLite

### Шар 1 — Єдиний головний словник та модулі
* **`words`** — кожне слово існує **рівно один раз** (навіть якщо для нього ще не згенеровано речень).
  * `id`, `lemma` (`UNIQUE` нормалізована форма, напр. `der Schlüssel`, `geben`, `warten`), `display_headword`, `translation`, `pos`, `status` (`backlog | learning | mastered`), `lesson_date` (напр. `2026-10-21`), `source_list` (`main_vocab | strong_verbs | preposition_verbs`), `morphology_json`, `is_favorite`, `created_at`.
* **`grammar_modules`** — довідник 10 граматичних розділів (`slug`, `title`, `description`, `sort_order`).
* **`word_modules`** — зв'язок багато-до-багатьох (`word_id`, `module_id`, `subtopic_tag`).
  * *Приклад:* одне слово `geben` одночасно належить до `strong_verbs` (підтема `e → i`) і до `rektion` (`Dativ + Akkusativ`), без дублювання картки.

### Шар 2 — Живі контексти та сюжети
* **`packs`** — метадані імпортованих JSON-пакетів (`id`, `pack_title`, `pack_type`, `description`, `imported_at`).
* **`sentences`** — усі живі навчальні речення.
  * `id`, `pack_id`, `primary_word_id` (`REFERENCES words(id)`), `module_id` (опціонально — якщо речення створене для граматичного розділу), `level` (`просте | середнє | складніше`), `de`, `uk`, `source`, `grammar_tags_json`, `complexity_notes_json`, `tokens_json`, `sort_order`.
* **`sentence_words`** — **перехресний індекс** (`sentence_id`, `word_id`, `role` = `primary | cross_vocab`).
  * Показує всі слова зі словника користувача, які реально зустрічаються в реченні.
  * Дозволяє автоматично підраховувати **частоту покриття** кожного слова в реченнях і підказувати LLM, які слова давно не використовувалися в перехресних реченнях.
* **`stories`** та **`story_words`** — «Мікро-історії тижня» (1 сюжет на 5–7 речень ↔ 8–10 цільових слів).

### Шар 3 — Банк спеціалізованих вправ та єдиний кеш аудіо
* **`exercise_items`** — універсальна таблиця для вправ Фази 2 та граматичних розділів, які потребують еталонів від LLM:
  * `id`, `pack_id`, `item_type` (`dialogue | transform | contrast_pair | collocation | reverse_qa | connector_glue`), `module_id` (опціонально), `word_id` (опціонально), `sentence_id` (опціонально), `level`, `payload_json`, `created_at`.
  * *Вправи Фази 1* (`Smart Cloze`, `Вгадай за 3 контекстами`, `Конструктор Satzklammer`, `Розчинення`, `Кістяк`, `Аудіо-зум`, `Мікро-Пімслер`) генеруються динамічно прямо з `sentences` + `words` без дублювання в цій таблиці.
* **`audio_cache`** — єдиний кеш синтезованих MP3 (`text_hash` PK, `text`, `lang`, `voice`, `rate`, `file_path`, `created_at`).
  * Обслуговує **все**: речення (`1.0x`, `0.8x`, `UKR`), репліки діалогів, мікро-історії, формули 4 форм сильних дієслів та аудіо-підказки слів у «Мікро-Пімслері».

### Шар 4 — Розумний прогрес і статистика
* **`review_state`** — інтервальне повторення (`target_type` = `word | exercise | module_item`, `target_id`, `due_at`, `interval_minutes`, `recall_streak`, `audio_streak`, `text_streak`).
* **`review_history`** — повний журнал усіх тренувань (`id`, `target_type`, `target_id`, `exercise_type`, `module_id`, `rating`, `reviewed_at`, `due_at`).
  * Дозволяє будувати чесну статистику окремо по словах і окремо по кожній граматичній темі (наприклад: *«Питальні слова: 45%»*, *«Модальні: 85%»*).

---

## 4. План безболісної міграції з `v0.2.0`
При переході на нову схему міграційний скрипт автоматично:
1. Переносить наявні 15 `cards` → у `words` (із коректним `pos` та `morphology_json`).
2. Переносить наявні 45 `sentences` → із прив'язкою `primary_word_id` та автоматичним заповненням `sentence_words` із `tokens_json`.
3. Імпортує всі слова з `data/user_vocabulary_full.txt` у `words` зі статусом `backlog` (ті, що вже мають речення, отримують статус `learning`).
4. Переносить наявну історію `review_state` і `review_history` без втрати жодного повторення.
5. Індексує вже згенеровані 135 MP3-файлів у `audio_cache`, щоб нічого не довелося перегенеровувати заново.
