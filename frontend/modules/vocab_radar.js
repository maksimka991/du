/* ==========================================================================
   МОДУЛЬ 3: ГОЛОВНИЙ СЛОВНИК (688+ слів), «ФРАЗА З ЖИТТЯ» ТА «РАДАР ГРАБЛІВ»
   ========================================================================== */
window.DuApp = window.DuApp || {};

(function () {
  const vdb = {
    subtab: "dict",
    source: "all",
    pos: "all",
    status: "all",
    search: "",
    words: [],
    totalAll: 0,
    wordsReqId: 0,
    tatoebaReqId: 0,
    tatoebaWordId: null,
    tatoebaFocusWord: "",
  };

  const POS_LABELS = {
    noun: "Іменник",
    verb: "Дієслово",
    adj: "Прикметник",
    adv: "Прислівник",
    question: "Питальне",
    connector: "Сполучник",
    pronoun: "Займенник",
    phrase: "Сталий вираз",
  };

  const ORDER_LABELS = {
    pos_0: "🟢 Поз. 0",
    pos_1_inversion: "🟡 Інверсія",
    subordinate_end: "🔴 Дієслово в кінець",
    mittelfeld: "🔵 Mittelfeld",
  };

  const GENDER_ARTICLES = {
    m: "der",
    f: "die",
    n: "das",
    pl: "Pl.",
  };

  function formatWordForms(w) {
    const m = w.morphology || {};
    const chips = [];

    if (w.pos === "noun") {
      const art = m.article || GENDER_ARTICLES[w.gender] || "";
      if (art) chips.push(`<span class="vdb-form-chip">${esc(art)}</span>`);
      if (m.plural_only || w.gender === "pl") {
        chips.push(`<span class="vdb-form-sub">тільки множина</span>`);
      } else if (w.plural || m.plural_hint) {
        chips.push(`<span class="vdb-form-sub">Pl: ${esc(w.plural || m.plural_hint)}</span>`);
      }
      return chips.length ? chips.join(" ") : "—";
    }

    if (w.pos === "verb") {
      if (m.praesens_er || m.praeteritum || m.perfekt) {
        const parts = [m.praesens_er, m.praeteritum, m.perfekt].filter(Boolean);
        chips.push(`<span class="vdb-forms-line">${esc(parts.join(" · "))}</span>`);
      }
      if (m.preposition && m.case) {
        chips.push(`<span class="vdb-form-chip">🧲 ${esc(m.preposition)} + ${esc(m.case)}</span>`);
      } else if (m.case) {
        chips.push(`<span class="vdb-form-chip">+ ${esc(m.case)}</span>`);
      }
      if (m.is_reflexive) {
        chips.push(`<span class="vdb-form-sub">🔄 sich</span>`);
      }
      if (m.prefix_type === "trennbar") {
        chips.push(`<span class="vdb-form-sub">✂️ trennbar</span>`);
      } else if (m.prefix_type === "untrennbar") {
        chips.push(`<span class="vdb-form-sub">🔒 untrennbar</span>`);
      }
      return chips.length ? chips.join(" ") : "—";
    }

    if (w.pos === "connector") {
      const ord = ORDER_LABELS[m.word_order] || m.word_order || "";
      if (ord) chips.push(`<span class="vdb-form-chip">${esc(ord)}</span>`);
      if (m.meaning_group || m.group) {
        chips.push(`<span class="vdb-form-sub">${esc(m.meaning_group || m.group)}</span>`);
      }
      return chips.length ? chips.join(" ") : "—";
    }

    if (w.pos === "question") {
      if (m.group) chips.push(`<span class="vdb-form-chip">${esc(m.group)}</span>`);
      if (m.case_role) chips.push(`<span class="vdb-form-sub">${esc(m.case_role)}</span>`);
      return chips.length ? chips.join(" ") : "—";
    }

    if (w.pos === "pronoun") {
      if (m.pronoun_type) chips.push(`<span class="vdb-form-chip">${esc(m.pronoun_type)}</span>`);
      if (m.forms) chips.push(`<span class="vdb-forms-line">${esc(m.forms)}</span>`);
      return chips.length ? chips.join(" ") : "—";
    }

    return "—";
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function loadWords() {
    const reqId = ++vdb.wordsReqId;
    const params = new URLSearchParams();
    if (vdb.source !== "all") params.set("source_list", vdb.source);
    if (vdb.pos !== "all") params.set("pos", vdb.pos);
    if (vdb.status !== "all") params.set("status", vdb.status);
    if (vdb.search) params.set("search", vdb.search);

    try {
      const res = await fetch(`/api/words?${params.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (reqId !== vdb.wordsReqId) return;

      vdb.words = data.words || [];
      vdb.totalAll = data.total || 0;
      const totalEl = document.getElementById("vdb-total-count");
      if (totalEl) totalEl.textContent = vdb.totalAll;

      const srcCounts = data.source_counts || {};
      document.querySelectorAll("[data-src-count]").forEach((el) => {
        const key = el.dataset.srcCount;
        el.textContent = key === "all" ? vdb.totalAll : (srcCounts[key] || 0);
      });
      renderWordsTable();
    } catch (err) {
      if (reqId !== vdb.wordsReqId) return;
      const wrap = document.getElementById("vdb-table-wrap");
      if (wrap) {
        wrap.innerHTML = `<div class="vdb-empty-state">⚠️ Не вдалося завантажити словник (${esc(err.message)}).</div>`;
      }
    }
  }

  function renderWordsTable() {
    const wrap = document.getElementById("vdb-table-wrap");
    if (!wrap) return;
    if (!vdb.words.length) {
      const qHint = vdb.search ? ` за запитом «<strong>${esc(vdb.search)}</strong>»` : "";
      wrap.innerHTML = `
        <div class="vdb-empty-state">
          <div class="vdb-empty-icon">🔍</div>
          <div><strong>Нічого не знайдено${qHint}.</strong></div>
          <p class="panel-hint" style="margin-top:4px;">Спробуй змінити пошуковий запит або скинути фільтри.</p>
          <button type="button" class="btn-secondary btn-sm" id="vdb-reset-filters" style="margin-top:10px;">Скинути фільтри</button>
        </div>
      `;
      wrap.querySelector("#vdb-reset-filters")?.addEventListener("click", () => {
        vdb.source = "all";
        vdb.pos = "all";
        vdb.status = "all";
        vdb.search = "";
        const searchEl = document.getElementById("vdb-search");
        if (searchEl) searchEl.value = "";
        const stEl = document.getElementById("vdb-status-filter");
        if (stEl) stEl.value = "all";
        document.querySelectorAll("#vdb-source-tabs [data-source]").forEach((b) => {
          b.classList.toggle("active", b.dataset.source === "all");
        });
        document.querySelectorAll("#vdb-pos-tabs [data-pos]").forEach((b) => {
          b.classList.toggle("active", b.dataset.pos === "all");
        });
        document.getElementById("vdb-pos-tabs")?.classList.remove("hidden");
        loadWords();
      });
      return;
    }

    const rowsHtml = vdb.words
      .map(
        (w) => `
      <tr>
        <td>
          <button type="button" class="audio-chip vdb-speak" data-spoken="${esc(w.spoken_lemma)}" title="Озвучити чисту форму: ${esc(w.spoken_lemma)}">🔊</button>
          <strong>${esc(w.display_headword)}</strong>
        </td>
        <td class="vdb-forms-cell">${formatWordForms(w)}</td>
        <td>${esc(w.translation)}</td>
        <td><span class="grammar-tag-pill">${esc(POS_LABELS[w.pos] || w.pos)}</span></td>
        <td>
          <span class="level-pill" title="Скільки живих речень у базі вже містять це слово">${w.sentence_count} реч.</span>
          ${formatExerciseMasteryBadge(w)}
          <button type="button" class="btn-secondary vdb-tatoeba-btn" data-wid="${w.id}" data-headword="${esc(w.display_headword)}" title="Знайти популярні стандартні фрази (≤ B1) у Tatoeba">💬 Фрази</button>
        </td>
        <td>
          <select class="control-select vdb-status-sel" data-wid="${w.id}" data-prev="${esc(w.status)}">
            <option value="backlog" ${w.status === "backlog" ? "selected" : ""}>⏳ У черзі</option>
            <option value="learning" ${w.status === "learning" ? "selected" : ""}>🔥 Вчу</option>
            <option value="mastered" ${w.status === "mastered" ? "selected" : ""}>✅ Знаю</option>
            ${w.status_manual ? `<option value="auto">🔄 Авто</option>` : ""}
          </select>
        </td>
      </tr>`
      )
      .join("");

    const isFiltered = vdb.source !== "all" || vdb.pos !== "all" || vdb.status !== "all" || Boolean(vdb.search);
    const filterInfoHtml = isFiltered
      ? `<div class="vdb-filter-summary">Показано <strong>${vdb.words.length}</strong> із ${vdb.totalAll} слів</div>`
      : "";

    wrap.innerHTML = `
      ${filterInfoHtml}
      <table class="vdb-table">
        <thead>
          <tr>
            <th>Німецьке слово</th>
            <th>Форми / Частинки</th>
            <th>Переклад</th>
            <th>Частина мови</th>
            <th>Покриття</th>
            <th>Статус</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    `;

    wrap.querySelectorAll(".vdb-speak").forEach((btn) => {
      btn.addEventListener("click", () => {
        window.DuApp.playSingleTTS(btn.dataset.spoken, "de", false, true);
      });
    });

    wrap.querySelectorAll(".vdb-status-sel").forEach((sel) => {
      sel.addEventListener("change", async () => {
        const prev = sel.dataset.prev || "backlog";
        try {
          const resp = await fetch(`/api/words/${sel.dataset.wid}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: sel.value }),
          });
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          if (sel.value === "auto") {
            await loadWords();
          } else {
            sel.dataset.prev = sel.value;
          }
        } catch (_) {
          sel.value = prev;
        }
      });
    });

    wrap.querySelectorAll(".vdb-tatoeba-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        openTatoebaForWord(Number(btn.dataset.wid), btn.dataset.headword || "");
      });
    });

    wrap.querySelectorAll(".vdb-mastery-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (window.DuApp.jumpToTarget) {
          window.DuApp.jumpToTarget({
            kind: "workbench",
            exercise_key: btn.dataset.exKey,
            item_key: btn.dataset.itemKey,
          });
        }
      });
    });
  }

  function formatExerciseMasteryBadge(w) {
    const m = w.exercise_mastery;
    if (!m || !m.total_items) return "";
    if (m.stage === "mastered") {
      return `<span class="item-status-badge status-passed" title="Усі доступні вправи по цьому слову виконано правильно">✅ ${m.passed_items}/${m.total_items}</span>`;
    }
    if (m.stage === "zashkvar" && m.first_fail) {
      return `<button type="button" class="vdb-mastery-btn" data-ex-key="${esc(m.first_fail.exercise_key)}" data-item-key="${esc(m.first_fail.item_key)}" title="Клікни, щоб перездати зашквар у «${esc(m.first_fail.exercise_label)}»">🔴 ${m.failed_items} зашкв. (${m.passed_items}/${m.total_items})</button>`;
    }
    return `<span class="vdb-form-sub" title="Пройдено вправ по цьому слову">🔥 ${m.passed_items}/${m.total_items} впр.</span>`;
  }

  function switchVdbSubtab(tab) {
    document.querySelectorAll("[data-vdb-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.vdbTab === tab);
    });
    vdb.subtab = tab;
    document.getElementById("vdb-panel-dict").classList.toggle("hidden", tab !== "dict");
    document.getElementById("vdb-panel-tatoeba").classList.toggle("hidden", tab !== "tatoeba");
    document.getElementById("vdb-panel-live").classList.toggle("hidden", tab !== "live");
    document.getElementById("vdb-panel-radar").classList.toggle("hidden", tab !== "radar");
    if (tab === "dict") loadWords();
    if (tab === "tatoeba") loadTatoebaStatus();
    if (tab === "radar") loadRadar();
  }

  async function loadTatoebaStatus() {
    const badge = document.getElementById("tatoeba-status-badge");
    if (!badge) return;
    try {
      const res = await fetch("/api/tatoeba/status");
      const st = await res.json();
      if (st.ready) {
        badge.textContent = `✅ Офлайн-база готова: ${st.total_sentences.toLocaleString("uk-UA")} реч. (≤ B1: ${st.b1_or_lower.toLocaleString("uk-UA")} · з укр.: ${st.with_uk.toLocaleString("uk-UA")} · ${st.db_size_mb} МБ)`;
      } else {
        badge.textContent = "⚠️ База Tatoeba ще не збудована. Запусти: python scripts/import_tatoeba.py";
      }
    } catch {
      badge.textContent = "⚠️ Не вдалося перевірити статус Tatoeba.";
    }
  }

  async function openTatoebaForWord(wordId, headword) {
    vdb.tatoebaWordId = wordId;
    vdb.tatoebaFocusWord = headword;
    const inp = document.getElementById("tatoeba-search-input");
    if (inp) inp.value = headword;
    switchVdbSubtab("tatoeba");
    await runTatoebaSearch({ wordId, query: headword });
  }

  async function runTatoebaSearch({ wordId = null, query = "" } = {}) {
    const box = document.getElementById("tatoeba-results");
    if (!box) return;
    const reqId = ++vdb.tatoebaReqId;
    const lvl = document.getElementById("tatoeba-level-select")?.value || "B1";
    const ukOnly = document.getElementById("tatoeba-uk-only")?.checked ? "true" : "false";
    const q = (query || document.getElementById("tatoeba-search-input")?.value || "").trim();

    if (!wordId && !q) {
      box.innerHTML = `<p class="panel-hint">Введи німецьке слово для пошуку популярних стандартних фраз.</p>`;
      return;
    }

    box.innerHTML = `<p class="panel-hint">⏳ Шукаємо найпопулярніші фрази (≤ ${esc(lvl)})...</p>`;
    const params = new URLSearchParams({ max_level: lvl, limit: "15", uk_only: ukOnly });
    if (wordId) params.set("word_id", String(wordId));
    else params.set("q", q);

    try {
      const res = await fetch(`/api/tatoeba/search?${params.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (reqId !== vdb.tatoebaReqId) return;
      if (!data.ready) {
        box.innerHTML = `<p class="panel-hint">Офлайн-база Tatoeba ще не збудована. Запусти у терміналі <code>python scripts/import_tatoeba.py</code>.</p>`;
        return;
      }
      const items = data.results || [];
      if (!items.length) {
        box.innerHTML = `<p class="panel-hint">Фраз за запитом «<strong>${esc(data.display_label || q)}</strong>» з цими фільтрами не знайдено. Спробуй зняти «Лише з укр. перекладом» або підвищити рівень до B1.</p>`;
        return;
      }

      const formsHint =
        data.matched_terms && data.matched_terms.length > 1
          ? ` <span class="vdb-form-sub">(шукали форми: ${esc(data.matched_terms.join(", "))}${data.preposition ? " + " + esc(data.preposition) : ""})</span>`
          : "";

      box.innerHTML = `
        <div class="tatoeba-summary">Знайдено <strong>${items.length}</strong> топ-фраз із ${data.total_candidates} кандидатів для «<strong>${esc(data.display_label || q)}</strong>»${formsHint}</div>
        ${items
          .map(
            (item) => `
          <div class="tatoeba-card">
            <div class="tatoeba-card-main">
              <div class="tatoeba-de-row">
                <button type="button" class="audio-chip tat-speak" data-de="${esc(item.de)}" title="Озвучити фразу">🔊</button>
                <span class="tatoeba-de-text">${esc(item.de)}</span>
              </div>
              <div class="tatoeba-tr-row">
                ${
                  item.uk
                    ? `<span class="tatoeba-uk">${esc(item.uk)}</span>`
                    : item.en
                      ? `<span class="tatoeba-en">EN: ${esc(item.en)}</span>`
                      : `<span class="tatoeba-en">Без перекладу</span>`
                }
              </div>
              <div class="tatoeba-meta-row">
                <span class="level-pill">${esc(item.level)}</span>
                <span class="vdb-form-chip" title="Кількість перекладів на інші мови (показник вживаності)">🔥 ${item.popularity} перекл.</span>
                ${
                  item.overlap_words && item.overlap_words.length
                    ? `<span class="vdb-form-sub">🔗 Твої слова: ${esc(item.overlap_words.join(", "))}</span>`
                    : ""
                }
              </div>
            </div>
            <div class="tatoeba-card-actions">
              <button type="button" class="btn-secondary tat-save-btn" data-de="${esc(item.de)}" data-uk="${esc(item.uk || "")}" data-en="${esc(item.en || "")}" data-focus="${esc(data.display_label || q)}">
                ${item.uk ? "➕ У «Фрази з життя»" : "✏️ Додати з перекладом"}
              </button>
            </div>
          </div>`
          )
          .join("")}
      `;

      box.querySelectorAll(".tat-speak").forEach((btn) => {
        btn.addEventListener("click", () => {
          window.DuApp.playSingleTTS(btn.dataset.de, "de", false, false);
        });
      });

      box.querySelectorAll(".tat-save-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const de = btn.dataset.de;
          const uk = btn.dataset.uk;
          const focus = btn.dataset.focus;
          if (!uk) {
            document.getElementById("live-de-input").value = de;
            document.getElementById("live-uk-input").value = "";
            document.getElementById("live-focus-input").value = focus;
            document.getElementById("live-note-input").value = btn.dataset.en ? `Tatoeba (EN: ${btn.dataset.en})` : "Tatoeba";
            switchVdbSubtab("live");
            document.getElementById("live-uk-input").focus();
            return;
          }
          btn.disabled = true;
          btn.textContent = "⏳ Зберігаємо...";
          try {
            const resp = await fetch("/api/live-phrase", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ de, uk, focus_word: focus, note: "Tatoeba (популярна фраза ≤ B1)", generate_tts: true }),
            });
            if (!resp.ok) throw new Error("Помилка");
            btn.textContent = "✅ Збережено!";
            if (window.DuApp.reloadCards) window.DuApp.reloadCards();
          } catch {
            btn.disabled = false;
            btn.textContent = "❌ Спробувати ще";
          }
        });
      });
    } catch (err) {
      if (reqId !== vdb.tatoebaReqId) return;
      box.innerHTML = `<p class="panel-hint">❌ Помилка пошуку: ${esc(err.message)}</p>`;
    }
  }

  async function loadRadar() {
    const box = document.getElementById("radar-content");
    if (!box) return;
    let data;
    try {
      const res = await fetch("/api/radar");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
    } catch (err) {
      box.innerHTML = `<div class="status-box error">⚠️ Не вдалося завантажити радар (${esc(err.message)}).</div>`;
      return;
    }

    if (!data.total_attempts) {
      box.innerHTML = `<p class="panel-hint">Поки що немає записаних спроб у тренажерах. Пройди кілька завдань у вкладках «🏋️ Вправи» або «📚 Граматика», і тут автоматично з'явиться статистика твоїх слабких місць!</p>`;
      return;
    }

    const EX_LABELS = {
      cloze_grammar: "1 · Cloze: Граматика",
      cloze_audio: "2 · Аудіо-Cloze",
      cloze_collocation: "3 · Колокації",
      triple_context: "4 · Вгадай за 3 реченнями",
      order_full: "5 · Конструктор Satzklammer",
      order_clause: "6 · Хвіст після сполучника",
      vanishing: "7 · Розчинення речення",
      skeleton: "8 · Кістяк речення",
      audio_zoom: "9 · Аудіо-зум",
      mini_dialogue: "10 · Міні-діалог",
      context_remix: "11 · Перебудова (Remix)",
      minimal_pairs: "12 · Речення-близнюки",
      story_pack: "13 · Мікро-історії",
      synonyms_nuance: "14 · Синоніми та відтінки",
    };

    const formatExLabel = (t) => {
      if (EX_LABELS[t]) return EX_LABELS[t];
      if (String(t).startsWith("grammar:")) {
        const parts = String(t).split(":");
        return `📚 Граматика · ${parts[1] || ""} / ${parts[2] || ""}`;
      }
      return t;
    };

    const acc = Math.round(((data.total_attempts - data.total_errors) / data.total_attempts) * 100);
    const byExRows = (data.by_exercise || [])
      .map((ex) => {
        const attempts = Number(ex.attempts || 0);
        const correct = Number(ex.correct ?? (attempts - Number(ex.errors || 0)));
        const errors = Math.max(0, attempts - correct);
        const exAcc = attempts ? Math.round((correct / attempts) * 100) : 100;
        const label = ex.label || formatExLabel(ex.exercise_type);
        return `<li><b>${esc(label)}</b> — точність ${exAcc}% (спроб: ${attempts}, помилок: ${errors})</li>`;
      })
      .join("");
    box.innerHTML = `
      <div class="radar-summary-row">
        <div class="wb-skeleton-box">Усього відповідей: <strong>${data.total_attempts}</strong></div>
        <div class="wb-skeleton-box">Помилок: <strong>${data.total_errors}</strong></div>
        <div class="wb-skeleton-box">Точність: <strong>${acc}%</strong></div>
      </div>
      <div class="builder-columns" style="margin-top:14px;">
        <div>
          <h4>⚠️ Граматичні теми з помилками:</h4>
          <ul class="complexity-list" style="margin-top:8px;">
            ${
              data.weak_tags.length
                ? data.weak_tags.map((t) => `<li><b>${esc(t.grammar_tag)}</b> — помилок: ${t.errors} (із ${t.attempts})</li>`).join("")
                : "<li>Помилок за темами ще не зафіксовано 🎉</li>"
            }
          </ul>
        </div>
        <div>
          <h4>📌 Слова, які варто підтягнути:</h4>
          <ul class="complexity-list" style="margin-top:8px;">
            ${
              data.weak_words.length
                ? data.weak_words.map((w) => `<li><b>${esc(w.word_lemma)}</b> — помилок: ${w.errors} (із ${w.attempts})</li>`).join("")
                : "<li>Усі слова йдуть чисто!</li>"
            }
          </ul>
        </div>
      </div>
      ${
        byExRows
          ? `<div style="margin-top:16px;"><h4>📊 Точність за типами вправ:</h4><ul class="complexity-list" style="margin-top:8px;">${byExRows}</ul></div>`
          : ""
      }
    `;
  }

  function initVocabRadarEvents() {
    document.querySelectorAll("[data-vdb-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchVdbSubtab(btn.dataset.vdbTab);
      });
    });

    const tatBtn = document.getElementById("btn-tatoeba-search");
    const tatInp = document.getElementById("tatoeba-search-input");
    const tatLvl = document.getElementById("tatoeba-level-select");
    const tatUk = document.getElementById("tatoeba-uk-only");
    if (tatBtn) {
      tatBtn.addEventListener("click", () => {
        vdb.tatoebaWordId = null;
        runTatoebaSearch({ query: tatInp?.value || "" });
      });
    }
    if (tatInp) {
      tatInp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          vdb.tatoebaWordId = null;
          runTatoebaSearch({ query: tatInp.value });
        }
      });
    }
    [tatLvl, tatUk].forEach((el) => {
      if (el) {
        el.addEventListener("change", () => {
          runTatoebaSearch({ wordId: vdb.tatoebaWordId, query: tatInp?.value || "" });
        });
      }
    });

    document.querySelectorAll("#vdb-source-tabs [data-source]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#vdb-source-tabs [data-source]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        vdb.source = btn.dataset.source;
        vdb.pos = "all";
        document.querySelectorAll("#vdb-pos-tabs [data-pos]").forEach((b) => {
          b.classList.toggle("active", b.dataset.pos === "all");
        });
        // Показуємо рядок «Частина мови» лише для змішаних словників (Усі / Конспект)
        const showPosRow = vdb.source === "all" || vdb.source === "main_vocab";
        document.getElementById("vdb-pos-tabs")?.classList.toggle("hidden", !showPosRow);
        loadWords();
      });
    });

    document.querySelectorAll("#vdb-pos-tabs [data-pos]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#vdb-pos-tabs [data-pos]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        vdb.pos = btn.dataset.pos;
        loadWords();
      });
    });

    const stSel = document.getElementById("vdb-status-filter");
    if (stSel) {
      stSel.addEventListener("change", () => {
        vdb.status = stSel.value;
        loadWords();
      });
    }

    const searchInp = document.getElementById("vdb-search");
    let timer = null;
    if (searchInp) {
      searchInp.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(() => {
          vdb.search = searchInp.value.trim();
          loadWords();
        }, 220);
      });
    }

    const saveLiveBtn = document.getElementById("btn-save-live-phrase");
    if (saveLiveBtn) {
      saveLiveBtn.addEventListener("click", async () => {
        const de = document.getElementById("live-de-input").value.trim();
        const uk = document.getElementById("live-uk-input").value.trim();
        const focusWord = document.getElementById("live-focus-input").value.trim();
        const note = document.getElementById("live-note-input").value.trim();
        const status = document.getElementById("live-phrase-status");

        if (!de || !uk) {
          status.textContent = "Заповніть німецьке речення та український переклад.";
          status.className = "status-box error";
          status.classList.remove("hidden");
          return;
        }
        saveLiveBtn.disabled = true;
        const prevBtnText = saveLiveBtn.textContent;
        saveLiveBtn.textContent = "⏳ Зберігаємо...";
        status.textContent = "⏳ Зберігаємо фразу, шукаємо перехресні слова та генеруємо озвучку...";
        status.className = "status-box";
        status.classList.remove("hidden");

        try {
          const res = await fetch("/api/live-phrase", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ de, uk, focus_word: focusWord, note, generate_tts: true }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "Помилка збереження");
          if (data.result?.duplicate) {
            status.innerHTML = `ℹ️ Ця фраза вже є в категорії «⚡ Фрази з життя» — дублікат не створювали.`;
          } else {
            status.innerHTML = `✅ Збережено в категорію «⚡ Фрази з життя»! Знайдено й підсвічено слів із твого словника: <b>${data.result.matched_tokens}</b>.`;
          }
          document.getElementById("live-de-input").value = "";
          document.getElementById("live-uk-input").value = "";
          document.getElementById("live-focus-input").value = "";
          document.getElementById("live-note-input").value = "";
          if (window.DuApp.reloadCards) window.DuApp.reloadCards();
        } catch (err) {
          status.textContent = `❌ ${err.message}`;
          status.className = "status-box error";
        } finally {
          saveLiveBtn.disabled = false;
          saveLiveBtn.textContent = prevBtnText;
        }
      });
    }
  }

  window.DuApp.vocabRadar = {
    init: initVocabRadarEvents,
    load: loadWords,
  };
})();
