/* ==========================================================================
   МОДУЛЬ 3: ГОЛОВНИЙ СЛОВНИК (368+ слів), «ФРАЗА З ЖИТТЯ» ТА «РАДАР ГРАБЛІВ»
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
        chips.push(`<span class="vdb-form-sub">🪞 sich</span>`);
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
    const params = new URLSearchParams();
    if (vdb.source !== "all") params.set("source_list", vdb.source);
    if (vdb.pos !== "all") params.set("pos", vdb.pos);
    if (vdb.status !== "all") params.set("status", vdb.status);
    if (vdb.search) params.set("search", vdb.search);

    const res = await fetch(`/api/words?${params.toString()}`);
    const data = await res.json();
    vdb.words = data.words || [];
    const totalEl = document.getElementById("vdb-total-count");
    if (totalEl) totalEl.textContent = data.total || 0;

    const srcCounts = data.source_counts || {};
    document.querySelectorAll("[data-src-count]").forEach((el) => {
      const key = el.dataset.srcCount;
      el.textContent = key === "all" ? (data.total || 0) : (srcCounts[key] || 0);
    });
    renderWordsTable();
  }

  function renderWordsTable() {
    const wrap = document.getElementById("vdb-table-wrap");
    if (!wrap) return;
    if (!vdb.words.length) {
      wrap.innerHTML = `<p class="panel-hint" style="padding:14px;">За цим фільтром слів не знайдено.</p>`;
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
        </td>
        <td>
          <select class="control-select vdb-status-sel" data-wid="${w.id}">
            <option value="backlog" ${w.status === "backlog" ? "selected" : ""}>⏳ У черзі</option>
            <option value="learning" ${w.status === "learning" ? "selected" : ""}>🔥 Вчу</option>
            <option value="mastered" ${w.status === "mastered" ? "selected" : ""}>✅ Знаю</option>
          </select>
        </td>
      </tr>`
      )
      .join("");

    wrap.innerHTML = `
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
        await fetch(`/api/words/${sel.dataset.wid}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: sel.value }),
        });
      });
    });
  }

  async function loadRadar() {
    const box = document.getElementById("radar-content");
    if (!box) return;
    const res = await fetch("/api/radar");
    const data = await res.json();

    if (!data.total_attempts) {
      box.innerHTML = `<p class="panel-hint">Поки що немає записаних спроб у тренажерах. Пройди кілька завдань у вкладках «🏋️ Вправи» або «📚 Граматика», і тут автоматично з'явиться статистика твоїх слабких місць!</p>`;
      return;
    }

    const acc = Math.round(((data.total_attempts - data.total_errors) / data.total_attempts) * 100);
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
    `;
  }

  function initVocabRadarEvents() {
    document.querySelectorAll("[data-vdb-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-vdb-tab]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        vdb.subtab = btn.dataset.vdbTab;
        document.getElementById("vdb-panel-dict").classList.toggle("hidden", vdb.subtab !== "dict");
        document.getElementById("vdb-panel-live").classList.toggle("hidden", vdb.subtab !== "live");
        document.getElementById("vdb-panel-radar").classList.toggle("hidden", vdb.subtab !== "radar");
        if (vdb.subtab === "dict") loadWords();
        if (vdb.subtab === "radar") loadRadar();
      });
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
          status.innerHTML = `✅ Збережено в категорію «⚡ Фрази з життя»! Знайдено й підсвічено слів із твого словника: <b>${data.result.matched_tokens}</b>.`;
          document.getElementById("live-de-input").value = "";
          document.getElementById("live-uk-input").value = "";
          if (window.DuApp.reloadCards) window.DuApp.reloadCards();
        } catch (err) {
          status.textContent = `❌ ${err.message}`;
          status.className = "status-box error";
        }
      });
    }
  }

  window.DuApp.vocabRadar = {
    init: initVocabRadarEvents,
    load: loadWords,
  };
})();
