// Стан додатку
const state = {
  cards: [],
  categories: [],
  uiTheme: localStorage.getItem("du_ui_theme") || "v2", // "v1" | "v2" | "v3"
  focusedCardIndex: 0,
  activeTab: "review",
  selectedPackType: "all",
  selectedCategory: "all",
  searchQuery: "",
  showSatzklammer: localStorage.getItem("du_show_satzklammer") !== "0",
  showTags: localStorage.getItem("du_show_tags") !== "0",
  expandAllNotes: false,
  badgeReqId: 0,

  // Стан фонового аудіо-плеєра
  playlist: [],
  currentTrackIndex: 0,
  isPlayingPodcast: false,
  podcastAbortController: null,
  currentAudio: null,
  currentAudioResolve: null,
  audioRequest: 0,
};

// Шаблони для швидкого вибору граматичних підтем у конструкторі
const GRAMMAR_PRESETS = {
  preset_strong_e_i: {
    mode: "grammar_topic",
    category: "Сильні дієслова · Чергування e → i / ie",
    words:
      "geben (du gibst), helfen (du hilfst), sprechen (du sprichst), sehen (du siehst), nehmen (du nimmst), lesen (du liest), vergessen (du vergisst). Фокус: зміна кореневої голосної у 2-й і 3-й особі однини Präsens та форма Partizip II у Perfekt.",
  },
  preset_strong_a_ae: {
    mode: "grammar_topic",
    category: "Сильні дієслова · Чергування a → ä",
    words:
      "fahren (du fährst, ist gefahren), schlafen (du schläfst), tragen (du trägst), waschen (du wäschst), einladen (du lädst ein). Фокус: умляут у Präsens (du/er) та різниця допоміжних дієслів haben vs sein у Perfekt.",
  },
  preset_modals: {
    mode: "grammar_topic",
    category: "Модальні дієслова · Рамка та Präteritum",
    words:
      "können, müssen, wollen, dürfen, sollen, mögen/möchten. Фокус: 1) відсутність закінчення в 1 і 3 ос. однини (ich/er kann, muss), 2) модальна рамка речення (Satzklammer), 3) форма Präteritum (konnte, musste, wollte).",
  },
  preset_dativ_verbs: {
    mode: "grammar_topic",
    category: "Дієслова з керуванням · + Dativ",
    words:
      "helfen (допомагати), danken (дякувати), gehören (належати), gefallen (подобатися), antworten (відповідати), passen (пасувати), vertrauen (довіряти). Фокус: вживання іменників і займенників (mir, dir, ihm, dem Mann, der Frau) у Dativ.",
  },
  preset_rektion: {
    mode: "grammar_topic",
    category: "Дієслова з прийменниками (Rektion)",
    words:
      "warten auf + Akk (чекати на), denken an + Akk (думати про), sich freuen auf + Akk (радіти майбутньому) vs sich freuen über + Akk (радіти теперішньому), träumen von + Dat (мріяти про), bitten um + Akk (просити про). Показати також питання W-Frage (Worauf? / Auf wen?).",
  },
  preset_wechsel: {
    mode: "grammar_topic",
    category: "Wechselpräpositionen · Wo? (Dat) vs Wohin? (Akk)",
    words:
      "Пари дієслів та прийменники in, auf, an, unter, über, vor, hinter, neben, zwischen: liegen/legen, stehen/stellen, sitzen/setzen, hängen. Показати контраст: де? (Wo? + Dativ) проти куди? (Wohin? + Akkusativ).",
  },
};

// Елементи DOM
const cardsGrid = document.getElementById("cards-grid");
const categorySelect = document.getElementById("category-select");
const searchInput = document.getElementById("search-input");
const wordPopup = document.getElementById("word-popup");
let popupHideTimeout = null;

// Ініціалізація
window.DuApp = window.DuApp || {};

document.addEventListener("DOMContentLoaded", async () => {
  applyUITheme(state.uiTheme);
  bindUIEvents();
  window.DuApp.workbench?.init();
  window.DuApp.vocabRadar?.init();
  window.DuApp.pipExport?.init();
  await loadCards();
  activateTab("review");
  refreshReviewBadge();
  await loadToday();
});

function applyUITheme(theme) {
  state.uiTheme = theme;
  localStorage.setItem("du_ui_theme", theme);
  document.body.setAttribute("data-ui-theme", theme);

  document.querySelectorAll(".ui-switch-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.theme === theme);
  });

  syncFocusModeVisibility();
}

function bindUIEvents() {
  // Перемикач 3 варіантів інтерфейсу
  document.querySelectorAll(".ui-switch-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyUITheme(btn.dataset.theme);
    });
  });

  // Кнопки навігації по словах у Варіанті 2 («Дружелюбний фокус»)
  document.getElementById("btn-focus-prev").addEventListener("click", () => {
    if (!state.cards.length) return;
    state.focusedCardIndex =
      (state.focusedCardIndex - 1 + state.cards.length) % state.cards.length;
    syncFocusModeVisibility();
  });

  document.getElementById("btn-focus-next").addEventListener("click", () => {
    if (!state.cards.length) return;
    state.focusedCardIndex = (state.focusedCardIndex + 1) % state.cards.length;
    syncFocusModeVisibility();
  });

  // Вкладки режимів
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      activateTab(tab);

      if (tab === "review") {
        stopPodcastPlayback();
        document.getElementById("today-title")?.focus();
        const hasActiveSession =
          today.session && today.queue.length && today.index < today.queue.length && !today.reloadOnReturn;
        if (!hasActiveSession) loadToday();
      } else if (tab === "workbench") {
        window.DuApp.workbench?.load();
      } else if (tab === "grammar_labs") {
        window.DuApp.grammarLabs?.load();
      } else if (tab === "vocab_db") {
        window.DuApp.vocabRadar?.load();
      } else if (tab === "all") {
        loadCards();
      }
    });
  });
  bindReviewEvents();

  // Фільтр типу (Усі / Словник / Підтеми), категорії та пошук
  const packTypeSelect = document.getElementById("pack-type-select");
  if (packTypeSelect) {
    packTypeSelect.addEventListener("change", () => {
      state.selectedPackType = packTypeSelect.value;
      state.selectedCategory = "all";
      categorySelect.value = "all";
      state.focusedCardIndex = 0;
      loadCards();
    });
  }

  categorySelect.addEventListener("change", () => {
    state.selectedCategory = categorySelect.value;
    state.focusedCardIndex = 0;
    loadCards();
  });

  let searchTimer = null;
  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.searchQuery = searchInput.value.trim();
      state.focusedCardIndex = 0;
      loadCards();
    }, 220);
  });

  // Тогли відображення та швидкий запуск рандому по 3 речення
  const quickRandomBtn = document.getElementById("btn-quick-random3");
  if (quickRandomBtn) {
    quickRandomBtn.addEventListener("click", () => {
      const patternSel = document.getElementById("audio-pattern-select");
      patternSel.value = "random_word_3";
      rebuildPlaylist(true);
      state.currentTrackIndex = 0;
      restartPodcastLoopFromCurrent();
    });
  }

  document.getElementById("audio-pattern-select").addEventListener("change", (e) => {
    const isRandom = e.target.value === "random_word_3";
    rebuildPlaylist(isRandom);
    state.currentTrackIndex = 0;
    if (state.isPlayingPodcast) {
      restartPodcastLoopFromCurrent();
    }
  });

  const skEl = document.getElementById("toggle-satzklammer");
  if (skEl) {
    skEl.checked = state.showSatzklammer;
    skEl.addEventListener("change", (e) => {
      state.showSatzklammer = e.target.checked;
      localStorage.setItem("du_show_satzklammer", e.target.checked ? "1" : "0");
    });
  }

  const tgEl = document.getElementById("toggle-tags");
  if (tgEl) {
    tgEl.checked = state.showTags;
    document.body.classList.toggle("hide-grammar-tags", !state.showTags);
    tgEl.addEventListener("change", (e) => {
      state.showTags = e.target.checked;
      localStorage.setItem("du_show_tags", e.target.checked ? "1" : "0");
      document.body.classList.toggle("hide-grammar-tags", !e.target.checked);
    });
  }

  document.getElementById("btn-expand-all").addEventListener("click", () => {
    state.expandAllNotes = !state.expandAllNotes;
    document.querySelectorAll(".complexity-details").forEach((el) => {
      el.open = state.expandAllNotes;
    });
    document.getElementById("btn-expand-all").textContent = state.expandAllNotes
      ? "▼ Згорнути пояснення"
      : "► Усі пояснення";
  });

  // Попап слова — не ховати, поки курсор на самому попапі
  wordPopup.addEventListener("mouseenter", () => {
    clearTimeout(popupHideTimeout);
  });
  wordPopup.addEventListener("mouseleave", () => {
    scheduleHidePopup();
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".word-token") && !e.target.closest("#word-popup")) {
      hidePopupImmediate();
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      hidePopupImmediate();
    }
  });
  window.addEventListener("resize", () => hidePopupImmediate());
  window.addEventListener("scroll", () => {
    if (!wordPopup.classList.contains("hidden")) hidePopupImmediate();
  }, { passive: true });

  // Плеєр та згортання дока
  document.getElementById("btn-play-pause").addEventListener("click", togglePodcastPlayback);
  document.getElementById("btn-pill-play")?.addEventListener("click", togglePodcastPlayback);
  document.getElementById("btn-prev").addEventListener("click", () => skipPodcastTrack(-1));
  document.getElementById("btn-next").addEventListener("click", () => skipPodcastTrack(1));
  document.getElementById("btn-dock-collapse")?.addEventListener("click", () => setDockCollapsed(true));
  document.getElementById("btn-dock-expand")?.addEventListener("click", () => setDockCollapsed(false));
  initDockCollapsedState();

  // Гарячі клавіші (Пробіл / Стрілки — лише на вкладці Картки, щоб не заважати у вправах)
  document.addEventListener("keydown", (e) => {
    if (state.activeTab !== "all" || e.target.closest?.("button, input, textarea, select, summary, .word-token")) return;
    if (e.code === "Space") {
      e.preventDefault();
      togglePodcastPlayback();
    } else if (e.code === "ArrowRight") {
      skipPodcastTrack(1);
    } else if (e.code === "ArrowLeft") {
      skipPodcastTrack(-1);
    }
  });

  // AI Конструктор
  document.querySelectorAll('input[name="gen-mode"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      document
        .getElementById("rc-wordlist")
        .classList.toggle("active", radio.value === "word_list" && radio.checked);
      document
        .getElementById("rc-grammar")
        .classList.toggle("active", radio.value === "grammar_topic" && radio.checked);
    });
  });

  document.getElementById("preset-select").addEventListener("change", (e) => {
    const preset = GRAMMAR_PRESETS[e.target.value];
    if (!preset) return;
    const radio = document.querySelector(`input[name="gen-mode"][value="${preset.mode}"]`);
    if (radio) {
      radio.checked = true;
      radio.dispatchEvent(new Event("change"));
    }
    document.getElementById("builder-category").value = preset.category;
    document.getElementById("builder-words").value = preset.words;
  });

  document.getElementById("btn-generate-prompt").addEventListener("click", handleGeneratePrompt);
  document.getElementById("btn-copy-prompt").addEventListener("click", handleCopyPrompt);
  document.getElementById("btn-import-json").addEventListener("click", () => handleImportJson(true));
  document.getElementById("btn-confirm-import").addEventListener("click", () => handleImportJson(false));
  document.getElementById("json-import-input").addEventListener("input", () => {
    document.getElementById("btn-confirm-import").classList.add("hidden");
    document.getElementById("import-status").classList.add("hidden");
  });
  document.getElementById("btn-regenerate-all-tts").addEventListener("click", handleRegenerateAllTTS);
}

// Завантаження карток з бекенду
async function loadCards() {
  state.cardsRequestId = (state.cardsRequestId || 0) + 1;
  const reqId = state.cardsRequestId;

  const params = new URLSearchParams();
  if (state.selectedPackType === "word_list" || state.selectedPackType === "grammar_topic") {
    params.set("pack_type", state.selectedPackType);
  }
  if (state.selectedCategory && state.selectedCategory !== "all") {
    params.set("category", state.selectedCategory);
  }
  if (state.searchQuery) {
    params.set("search", state.searchQuery);
  }

  try {
    const res = await fetch(`/api/cards?${params.toString()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (reqId !== state.cardsRequestId) return;

    state.cards = data.cards || [];
    state.categories = data.categories || [];
    document.getElementById("count-all").textContent = data.total_cards || 0;
    window.DuApp.workbench?.syncCategories(state.categories);

    if (state.focusedCardIndex >= state.cards.length) {
      state.focusedCardIndex = 0;
    }

    renderCategoryOptions();
    renderCards();
    renderFocusSidebar();
    syncFocusModeVisibility();
    rebuildPlaylist();
  } catch (err) {
    if (reqId !== state.cardsRequestId) return;
    cardsGrid.innerHTML = `
      <div class="builder-header-card" style="grid-column: 1 / -1;">
        <h3>⚠️ Не вдалося завантажити картки</h3>
        <p>${escapeHtml(err.message || "Перевір з'єднання з локальним сервером.")}</p>
      </div>`;
  }
}

function renderCategoryOptions() {
  const current = state.selectedCategory;
  categorySelect.innerHTML = `<option value="all">Усі категорії (${state.categories.length})</option>`;
  state.categories.forEach((cat) => {
    const opt = document.createElement("option");
    opt.value = cat;
    opt.textContent = cat;
    if (cat === current) opt.selected = true;
    categorySelect.appendChild(opt);
  });
}

// Боковий список слів та прогрес-точки для Варіанта 2 («Дружелюбний фокус»)
function renderFocusSidebar() {
  const listEl = document.getElementById("focus-word-list");
  const dotsEl = document.getElementById("focus-dots");
  listEl.innerHTML = "";
  dotsEl.innerHTML = "";

  state.cards.forEach((card, idx) => {
    const item = document.createElement("div");
    item.className = "focus-word-item";
    item.dataset.idx = idx;
    item.innerHTML = `
      <div class="focus-word-item-main">
        <span class="focus-word-de">${escapeHtml(card.headword)}</span>
        <span class="focus-word-uk">${escapeHtml(card.translation)}</span>
      </div>
      <span class="focus-word-type-dot" title="${escapeAttr(card.category)}"></span>
    `;
    item.addEventListener("click", () => {
      state.focusedCardIndex = idx;
      syncFocusModeVisibility();
    });
    listEl.appendChild(item);

    const dot = document.createElement("span");
    dot.className = "focus-dot";
    dot.title = `${card.headword} — ${card.translation}`;
    dot.addEventListener("click", () => {
      state.focusedCardIndex = idx;
      syncFocusModeVisibility();
    });
    dotsEl.appendChild(dot);
  });
}

function syncFocusModeVisibility() {
  const total = state.cards.length;
  const counterBadge = document.getElementById("focus-counter-badge");
  if (counterBadge) {
    counterBadge.textContent = total ? `${state.focusedCardIndex + 1} / ${total}` : "0 / 0";
  }

  document.querySelectorAll(".focus-word-item").forEach((el, idx) => {
    const active = idx === state.focusedCardIndex;
    el.classList.toggle("active", active);
    if (active && state.uiTheme === "v2" && state.activeTab === "all") {
      try {
        el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      } catch (_) {}
    }
  });

  document.querySelectorAll(".focus-dot").forEach((el, idx) => {
    el.classList.toggle("active", idx === state.focusedCardIndex);
  });

  document.querySelectorAll(".word-card").forEach((cardEl, idx) => {
    if (state.uiTheme === "v2") {
      cardEl.classList.toggle("hidden-in-focus", idx !== state.focusedCardIndex);
    } else {
      cardEl.classList.remove("hidden-in-focus");
    }
  });
}

// Відмальовка карток слів та речень
function renderCards() {
  cardsGrid.innerHTML = "";
  if (!state.cards.length) {
    cardsGrid.innerHTML = `
      <div class="builder-header-card" style="grid-column: 1 / -1;">
        <h3>Карток за цим фільтром не знайдено</h3>
        <p>Спробуйте змінити категорію або перейдіть у вкладку «➕ AI &amp; MP3», щоб створити нові матеріали.</p>
      </div>`;
    return;
  }

  state.cards.forEach((card) => {
    const cardEl = document.createElement("article");
    cardEl.className = "word-card";
    cardEl.dataset.cardId = card.id;

    const packBadge =
      card.pack_type === "grammar_topic"
        ? `<span class="pack-type-badge">⚡ Підтема</span>`
        : `<span class="pack-type-badge">🗂 Словник</span>`;

    const headerHtml = `
      <div class="word-card-header">
        <div>
          <div class="card-category-crumb">
            <span>${escapeHtml(card.category)}</span>
            ${packBadge}
          </div>
          <h2 class="card-headword-title">${escapeHtml(card.headword)} — ${escapeHtml(card.translation)}</h2>
          ${
            card.forms_summary
              ? `<div class="card-forms-summary">${escapeHtml(card.forms_summary)}</div>`
              : ""
          }
        </div>
        <div class="card-header-actions">
          <button class="icon-btn btn-speak-headword" data-word="${escapeAttr(card.headword)}" title="Прослухати вимову слова">
            🔊 Слово
          </button>
          <button class="icon-btn btn-play-card-loop" data-card-id="${card.id}" title="Запустити фоновий аудіо-режим починаючи з цієї картки">
            ▶ Слухати
          </button>
        </div>
      </div>
    `;

    const sentencesContainer = document.createElement("div");
    sentencesContainer.className = "card-sentences-list";

    (card.sentences || []).forEach((sent) => {
      const sentEl = createSentenceBlock(card, sent);
      sentencesContainer.appendChild(sentEl);
    });

    cardEl.innerHTML = headerHtml;
    cardEl.appendChild(sentencesContainer);

    cardEl.querySelector(".btn-speak-headword").addEventListener("click", () => {
      playSingleTTS(card.spoken_lemma || card.headword, "de", false, true);
    });

    cardEl.querySelector(".btn-play-card-loop").addEventListener("click", () => {
      startPodcastFromCard(card.id);
    });

    cardsGrid.appendChild(cardEl);
  });
}

function createSentenceBlock(card, sent) {
  const block = document.createElement("div");
  block.className = "sentence-block";
  block.id = `sentence-block-${sent.id}`;
  block.dataset.sentenceId = sent.id;
  block.dataset.level = sent.level || "просте";

  const tagsHtml = (sent.grammar_tags || [])
    .map((t) => `<span class="grammar-tag-pill">${escapeHtml(t)}</span>`)
    .join("");

  const notesListHtml = (sent.complexity_notes || [])
    .map((n) => `<li>${escapeHtml(n)}</li>`)
    .join("");

  block.innerHTML = `
    <div class="sentence-top-row">
      <div class="sentence-badges">
        <span class="level-pill">${escapeHtml(sent.level)}</span>
        ${tagsHtml}
      </div>
      <div class="sentence-audio-btns">
        <button class="audio-chip btn-sent-normal" title="Прослухати у нормальному темпі (1.0x)">
          ▶ DE
        </button>
        <button class="audio-chip btn-sent-slow" title="Прослухати повільно і чітко (0.8x)">
          🐢 0.8x
        </button>
        <button class="audio-chip btn-sent-uk" title="Прослухати український переклад">
          🇺🇦 UKR
        </button>
      </div>
    </div>
    <div class="sentence-de"></div>
    <div class="sentence-uk">${escapeHtml(sent.uk)}</div>
    <details class="complexity-details" ${state.expandAllNotes ? "open" : ""}>
      <summary class="complexity-summary">
        <span class="complexity-arrow">▶</span>
        <span>Чому така складність і що помітити</span>
      </summary>
      <div class="complexity-body">
        <ul class="complexity-list">${notesListHtml}</ul>
      </div>
    </details>
    <div class="sentence-source">${escapeHtml(sent.source || "Створено для навчання")}</div>
  `;

  const deContainer = block.querySelector(".sentence-de");
  renderInteractiveSentence(deContainer, sent.de, sent.tokens || []);

  block.querySelector(".btn-sent-normal").addEventListener("click", () => {
    playSentenceAudio(sent, "de_normal");
  });
  block.querySelector(".btn-sent-slow").addEventListener("click", () => {
    playSentenceAudio(sent, "de_slow");
  });
  block.querySelector(".btn-sent-uk").addEventListener("click", () => {
    playSentenceAudio(sent, "uk");
  });

  return block;
}

/**
 * Розбиває німецьке речення на слова і підключає інтерактивні токени з пунктирним підкресленням,
 * рамкою речення (Satzklammer) та спливаючим попапом.
 */
function renderInteractiveSentence(container, deText, tokens) {
  const parts = deText.split(/([A-Za-zÄÖÜäöüß]+(?:-[A-Za-zÄÖÜäöüß]+)*)/g);
  const usedTokenIndices = new Set();
  const occurrenceCounter = {};

  parts.forEach((part) => {
    if (!part) return;
    const isWord = /^[A-Za-zÄÖÜäöüß]+(?:-[A-Za-zÄÖÜäöüß]+)*$/.test(part);
    if (!isWord) {
      container.appendChild(document.createTextNode(part));
      return;
    }

    occurrenceCounter[part] = (occurrenceCounter[part] || 0) + 1;
    const currentOcc = occurrenceCounter[part];

    const tokenIdx = tokens.findIndex(
      (t, idx) =>
        !usedTokenIndices.has(idx) &&
        t.word === part &&
        (!t.occurrence || t.occurrence === currentOcc)
    );

    if (tokenIdx === -1) {
      container.appendChild(document.createTextNode(part));
      return;
    }

    usedTokenIndices.add(tokenIdx);
    const tokenData = tokens[tokenIdx];
    const groupKey = tokenData.frame_id || tokenData.phrase_id || "";

    const span = document.createElement("span");
    span.className = `word-token pos-${tokenData.pos || "verb"}`;
    span.textContent = part;
    span.tabIndex = 0;
    span.setAttribute("role", "button");
    if (groupKey) {
      span.dataset.frameId = groupKey;
    }

    span.addEventListener("mouseenter", () => {
      clearTimeout(popupHideTimeout);
      highlightSatzklammer(container, groupKey, span, true);
      showWordPopup(span, tokenData);
    });

    span.addEventListener("mouseleave", () => {
      highlightSatzklammer(container, groupKey, span, false);
      scheduleHidePopup();
    });

    span.addEventListener("click", (e) => {
      e.stopPropagation();
      clearTimeout(popupHideTimeout);
      showWordPopup(span, tokenData);
    });
    span.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        span.click();
      } else if (event.key === "Escape") {
        hidePopupImmediate();
      }
    });

    container.appendChild(span);
  });
}

function highlightSatzklammer(sentenceContainer, frameId, hoveredEl, isActive) {
  if (!state.showSatzklammer || !frameId) return;
  sentenceContainer.querySelectorAll(".word-token").forEach((el) => {
    if (el !== hoveredEl && el.dataset.frameId === frameId) {
      el.classList.toggle("frame-partner-active", isActive);
    }
  });
}

function formatVowelShift(str) {
  if (!str) return "";
  const escaped = escapeHtml(str);
  return escaped.replace(/\[([^\]]+)\]/g, '<span class="vowel-shift">$1</span>');
}

function showWordPopup(targetEl, tokenData) {
  document.querySelectorAll(".word-token.active-token").forEach((el) => {
    el.classList.remove("active-token");
  });
  targetEl.classList.add("active-token");

  const p = tokenData.popup || {};
  let innerHtml = "";

  if (p.type === "verb") {
    const constructionsHtml =
      p.constructions && p.constructions.length
        ? `
          <div class="popup-divider"></div>
          <div class="popup-section-title">Конструкції та значення</div>
          <ul class="popup-constructions">
            ${p.constructions
              .map(
                (c) => `
              <li>
                <div class="constr-pattern">${escapeHtml(c.pattern)}</div>
                <div class="constr-meaning">${escapeHtml(c.meaning)}</div>
              </li>`
              )
              .join("")}
          </ul>
          <div style="font-size:11.5px; opacity:0.75; margin-top:6px;">
            Основні вживання для цієї проби; перелік не вичерпний.
          </div>
        `
        : "";

    const footerSummaryHtml = p.footer_summary
      ? `<div class="popup-divider"></div><div class="popup-note">${escapeHtml(p.footer_summary)}</div>`
      : "";

    innerHtml = `
      <div class="popup-grid">
        <div class="popup-row">
          <span class="popup-label">Інфінітив</span>
          <span class="popup-val">${escapeHtml(p.infinitive || tokenData.word)}</span>
        </div>
        <div class="popup-row">
          <span class="popup-label">Präsens · ти</span>
          <span class="popup-val">${formatVowelShift(p.praesens || "")}</span>
        </div>
        <div class="popup-row">
          <span class="popup-label">Präteritum · ти</span>
          <span class="popup-val">${escapeHtml(p.praeteritum || "")}</span>
        </div>
        <div class="popup-row">
          <span class="popup-label">Perfekt · er/sie/es</span>
          <span class="popup-val">${escapeHtml(p.perfekt || "")}</span>
        </div>
      </div>
      ${p.note ? `<div class="popup-divider"></div><div class="popup-note">${escapeHtml(p.note)}</div>` : ""}
      ${constructionsHtml}
      ${footerSummaryHtml}
      ${
        tokenData.context_role
          ? `<div class="popup-context-box">📍 <strong>У цьому реченні:</strong> ${escapeHtml(tokenData.context_role)}</div>`
          : ""
      }
      <div class="popup-footer-bar">
        <span style="font-size:11.5px; opacity:0.75;">Дієслово</span>
        <button class="popup-speak-btn" data-speak="${escapeAttr(p.infinitive || tokenData.word)}">
          🔊 Прослухати
        </button>
      </div>
    `;
  } else if (p.type === "noun") {
    innerHtml = `
      <div class="popup-grid">
        <div class="popup-row">
          <span class="popup-label">Однина · Nominativ</span>
          <span class="popup-val">${escapeHtml(p.singular_nom || tokenData.word)}</span>
        </div>
        <div class="popup-row">
          <span class="popup-label">Множина · Nominativ</span>
          <span class="popup-val">${escapeHtml(p.plural_nom || "—")}</span>
        </div>
      </div>
      ${
        tokenData.context_role
          ? `<div class="popup-context-box">📍 <strong>У цьому реченні:</strong> ${escapeHtml(tokenData.context_role)}</div>`
          : ""
      }
      <div class="popup-footer-bar">
        <span style="font-size:11.5px; opacity:0.75;">Іменник</span>
        <button class="popup-speak-btn" data-speak="${escapeAttr(p.singular_nom || tokenData.word)}">
          🔊 Прослухати
        </button>
      </div>
    `;
  } else {
    innerHtml = `
      <div class="popup-section-title">${escapeHtml(p.title || tokenData.word)}</div>
      <div class="popup-note">${escapeHtml(p.explanation || "")}</div>
      ${
        tokenData.context_role
          ? `<div class="popup-context-box">📍 <strong>Роль:</strong> ${escapeHtml(tokenData.context_role)}</div>`
          : ""
      }
      <div class="popup-footer-bar">
        <span style="font-size:11.5px; opacity:0.75;">Синтаксис / Керування</span>
        <button class="popup-speak-btn" data-speak="${escapeAttr(tokenData.word)}">
          🔊 Прослухати
        </button>
      </div>
    `;
  }

  wordPopup.innerHTML = innerHtml;
  wordPopup.classList.remove("hidden");
  wordPopup.setAttribute("aria-hidden", "false");

  const speakBtn = wordPopup.querySelector(".popup-speak-btn");
  if (speakBtn) {
    speakBtn.addEventListener("click", () => {
      playSingleTTS(speakBtn.dataset.speak, "de", false);
    });
  }

  positionPopup(targetEl);
}

function positionPopup(targetEl) {
  const rect = targetEl.getBoundingClientRect();
  const popupRect = wordPopup.getBoundingClientRect();
  const margin = 10;

  let top = rect.bottom + margin;
  if (top + popupRect.height > window.innerHeight - 90 && rect.top - popupRect.height - margin > 12) {
    top = rect.top - popupRect.height - margin;
  }

  let left = rect.left;
  if (left + popupRect.width > window.innerWidth - 16) {
    left = window.innerWidth - popupRect.width - 16;
  }
  if (left < 12) left = 12;

  wordPopup.style.top = `${Math.max(12, top)}px`;
  wordPopup.style.left = `${left}px`;
}

function scheduleHidePopup() {
  clearTimeout(popupHideTimeout);
  popupHideTimeout = setTimeout(() => {
    hidePopupImmediate();
  }, 220);
}

function hidePopupImmediate() {
  wordPopup.classList.add("hidden");
  wordPopup.setAttribute("aria-hidden", "true");
  document.querySelectorAll(".word-token.active-token").forEach((el) => {
    el.classList.remove("active-token");
  });
}

// ==================== АУДІО ТА ФОНОВИЙ РЕЖИМ ПОДКАСТУ ====================

function getGlobalAudioElement() {
  let el = document.getElementById("global-audio-player");
  if (!el) {
    el = document.createElement("audio");
    el.id = "global-audio-player";
    el.preload = "auto";
    document.body.appendChild(el);
  }
  return el;
}

function stopCurrentAudio() {
  state.audioRequest++;
  const audio = getGlobalAudioElement();
  audio.onended = null;
  audio.onerror = null;
  try {
    audio.pause();
  } catch (_) {}

  if (state.currentAudioResolve) {
    const r = state.currentAudioResolve;
    state.currentAudioResolve = null;
    r();
  }

  if ("speechSynthesis" in window) {
    try {
      window.speechSynthesis.cancel();
    } catch (_) {}
  }
}

async function playAudioUrl(url, fallbackText = "", fallbackLang = "de-DE", slow = false) {
  stopCurrentAudio();
  const request = state.audioRequest;
  if (url) {
    return new Promise((resolve) => {
      state.currentAudioResolve = resolve;
      const audio = getGlobalAudioElement();
      state.currentAudio = audio;
      let fallingBack = false;

      const finish = () => {
        if (request !== state.audioRequest) return;
        if (state.currentAudioResolve === resolve) {
          state.currentAudioResolve = null;
        }
        audio.onended = null;
        audio.onerror = null;
        resolve();
      };

      const fallback = () => {
        if (request !== state.audioRequest || fallingBack) return;
        fallingBack = true;
        audio.onended = null;
        audio.onerror = null;
        fallbackBrowserTTS(fallbackText, fallbackLang, slow).then(finish);
      };
      audio.onended = finish;
      audio.onerror = fallback;

      audio.src = url;
      audio.playbackRate = 1.0;
      const playPromise = audio.play();
      if (playPromise !== undefined) {
        playPromise.catch((err) => {
          console.warn("Audio play fallback:", err);
          fallback();
        });
      }
    });
  }
  return fallbackBrowserTTS(fallbackText, fallbackLang, slow);
}

function fallbackBrowserTTS(text, lang = "de-DE", slow = false) {
  return new Promise((resolve) => {
    if (!("speechSynthesis" in window) || !text) {
      resolve();
      return;
    }
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = lang;
    utter.rate = slow ? 0.78 : 1.0;
    utter.onend = () => resolve();
    utter.onerror = () => resolve();
    window.speechSynthesis.speak(utter);
  });
}

async function playSingleTTS(text, lang = "de", slow = false, cleanLemma = false, fromPodcast = false) {
  if (!fromPodcast && state.isPlayingPodcast) {
    stopPodcastPlayback();
  } else {
    stopCurrentAudio();
  }
  const request = state.audioRequest;
  try {
    const res = await fetch("/api/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, lang, slow, clean_lemma: cleanLemma }),
    });
    const data = await res.json();
    if (request !== state.audioRequest) return;
    if (data.ok && data.url) {
      await playAudioUrl(data.url, text, lang === "de" ? "de-DE" : "uk-UA", slow);
      return;
    }
  } catch (_) {}
  if (request === state.audioRequest) {
    await fallbackBrowserTTS(text, lang === "de" ? "de-DE" : "uk-UA", slow);
  }
}

async function playSentenceAudio(sent, kind = "de_normal", fromPodcast = false) {
  if (!fromPodcast && state.isPlayingPodcast) {
    stopPodcastPlayback();
  }
  if (kind === "de_normal") {
    if (sent.audio_de_normal) {
      await playAudioUrl(sent.audio_de_normal, sent.de, "de-DE", false);
    } else {
      await playSingleTTS(sent.de, "de", false, false, fromPodcast);
    }
  } else if (kind === "de_slow") {
    if (sent.audio_de_slow) {
      await playAudioUrl(sent.audio_de_slow, sent.de, "de-DE", true);
    } else {
      await playSingleTTS(sent.de, "de", true, false, fromPodcast);
    }
  } else if (kind === "uk") {
    if (sent.audio_uk) {
      await playAudioUrl(sent.audio_uk, sent.uk, "uk-UA", false);
    } else {
      await playSingleTTS(sent.uk, "uk", false, false, fromPodcast);
    }
  }
}

function rebuildPlaylist(forceShuffle = null) {
  const pattern = document.getElementById("audio-pattern-select")?.value || "random_word_3";
  const shouldShuffle = forceShuffle !== null ? forceShuffle : pattern === "random_word_3";

  // Створюємо масив пар (card, originalIndex)
  const indexedCards = state.cards.map((card, idx) => ({ card, originalIdx: idx }));

  if (shouldShuffle && indexedCards.length > 1) {
    // Перемішуємо САМІ СЛОВА (картки) за алгоритмом Фішера-Єйтса,
    // але всі 3 речення одного слова залишаються разом підряд!
    for (let i = indexedCards.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [indexedCards[i], indexedCards[j]] = [indexedCards[j], indexedCards[i]];
    }
  }

  const list = [];
  indexedCards.forEach(({ card, originalIdx }, wordOrderIdx) => {
    const sents = card.sentences || [];
    sents.forEach((sent, sIdx) => {
      list.push({
        cardId: card.id,
        cardIndex: originalIdx,
        wordOrderNumber: wordOrderIdx + 1,
        totalWords: indexedCards.length,
        sentInCardNumber: sIdx + 1,
        totalSentsInCard: sents.length,
        headword: card.headword,
        spokenLemma: card.spoken_lemma || card.headword,
        translation: card.translation,
        category: card.category,
        sentence: sent,
      });
    });
  });

  state.playlist = list;
  if (state.currentTrackIndex >= list.length) {
    state.currentTrackIndex = 0;
  }

  if (!state.isPlayingPodcast && list.length > 0) {
    document.getElementById("player-phase-badge").textContent =
      `Готово: ${indexedCards.length} слів (${list.length} речень)`;
  }
}

function startPodcastFromCard(cardId) {
  let idx = state.playlist.findIndex((item) => item.cardId === cardId);
  if (idx === -1) {
    rebuildPlaylist(false);
    idx = state.playlist.findIndex((item) => item.cardId === cardId);
  }
  if (idx !== -1) {
    state.currentTrackIndex = idx;
  }
  restartPodcastLoopFromCurrent();
}

function togglePodcastPlayback() {
  if (!state.playlist.length && state.cards.length) {
    rebuildPlaylist();
  }
  if (!state.playlist.length) return;

  if (state.isPlayingPodcast) {
    stopPodcastPlayback();
  } else {
    const pattern = document.getElementById("audio-pattern-select")?.value || "random_word_3";
    if (pattern === "random_word_3" && state.currentTrackIndex === 0) {
      rebuildPlaylist(true);
    }
    startPodcastPlayback();
  }
}

function stopPodcastPlayback() {
  state.isPlayingPodcast = false;
  if (state.podcastAbortController) {
    state.podcastAbortController.abort();
    state.podcastAbortController = null;
  }
  stopCurrentAudio();
  document.getElementById("btn-play-pause").textContent = "▶";
  const pillPlay = document.getElementById("btn-pill-play");
  if (pillPlay) pillPlay.textContent = "▶";
  document.getElementById("player-phase-badge").textContent = "На паузі";
  document.querySelectorAll(".sentence-block.playing-active").forEach((el) => {
    el.classList.remove("playing-active");
  });
}

function skipPodcastTrack(delta) {
  if (!state.playlist.length) return;
  state.currentTrackIndex =
    (state.currentTrackIndex + delta + state.playlist.length) % state.playlist.length;
  if (state.isPlayingPodcast) {
    restartPodcastLoopFromCurrent();
  } else {
    updateDockDisplay(state.playlist[state.currentTrackIndex], "Вибрано речення");
  }
}

function restartPodcastLoopFromCurrent() {
  state.isPlayingPodcast = false;
  if (state.podcastAbortController) {
    state.podcastAbortController.abort();
    state.podcastAbortController = null;
  }
  stopCurrentAudio();
  startPodcastPlayback();
}

function waitAbortable(ms, signal) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(t);
        reject(new Error("aborted"));
      },
      { once: true }
    );
  });
}

function updateDockDisplay(trackItem, phaseText) {
  if (
    typeof trackItem.cardIndex === "number" &&
    trackItem.cardIndex !== state.focusedCardIndex
  ) {
    state.focusedCardIndex = trackItem.cardIndex;
    syncFocusModeVisibility();
  }

  document.getElementById("player-phase-badge").textContent = phaseText;
  document.getElementById("player-card-tag").textContent = `${trackItem.headword} — ${trackItem.translation} (${trackItem.sentence.level})`;
  document.getElementById("player-de-text").textContent = trackItem.sentence.de;
  document.getElementById("player-uk-text").textContent = trackItem.sentence.uk;

  document.querySelectorAll(".sentence-block.playing-active").forEach((el) => {
    el.classList.remove("playing-active");
  });
  const blockEl = document.getElementById(`sentence-block-${trackItem.sentence.id}`);
  if (blockEl) {
    blockEl.classList.add("playing-active");
  }

  try {
    if ("mediaSession" in navigator && typeof MediaMetadata !== "undefined") {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: trackItem.sentence.de,
        artist: `${trackItem.headword} — ${trackItem.translation}`,
        album: trackItem.sentence.uk,
      });
      navigator.mediaSession.setActionHandler("play", () => startPodcastPlayback());
      navigator.mediaSession.setActionHandler("pause", () => stopPodcastPlayback());
      navigator.mediaSession.setActionHandler("previoustrack", () => skipPodcastTrack(-1));
      navigator.mediaSession.setActionHandler("nexttrack", () => skipPodcastTrack(1));
    }
  } catch (_) {}
  window.DuApp.pipExport?.sync();
}

async function startPodcastPlayback() {
  state.isPlayingPodcast = true;
  document.getElementById("btn-play-pause").textContent = "⏸";
  const pillPlay = document.getElementById("btn-pill-play");
  if (pillPlay) pillPlay.textContent = "⏸";

  const controller = new AbortController();
  state.podcastAbortController = controller;
  const { signal } = controller;

  try {
    while (state.isPlayingPodcast && !signal.aborted) {
      const item = state.playlist[state.currentTrackIndex];
      if (!item) break;

      const pattern = document.getElementById("audio-pattern-select").value;
      const pauseSec = parseFloat(document.getElementById("pause-seconds-select").value || "1.5");
      const pauseMs = Math.round(pauseSec * 1000);

      if (pattern === "random_word_3") {
        const sentNum = item.sentInCardNumber || 1;
        const sentTotal = item.totalSentsInCard || 3;
        const wordNum = item.wordOrderNumber || 1;
        const wordTotal = item.totalWords || state.cards.length;

        updateDockDisplay(
          item,
          `🎲 Слово ${wordNum}/${wordTotal} · Речення ${sentNum}/${sentTotal} (${item.sentence.level})`
        );
        await playSentenceAudio(item.sentence, "de_normal", true);
        if (signal.aborted) break;

        // Коротка пауза між 3 реченнями одного слова, і трохи відчутніша перед новим словом
        if (sentNum < sentTotal) {
          updateDockDisplay(item, `⏳ Пауза між реченнями (${pauseSec} с)...`);
          await waitAbortable(pauseMs, signal);
        } else {
          updateDockDisplay(item, `🔀 Наступне випадкове слово через ${pauseSec} с...`);
          await waitAbortable(pauseMs + 600, signal);
        }
      } else if (pattern === "micro_pimsleur") {
        updateDockDisplay(item, "🇺🇦 1/4 · Слухаємо переклад");
        await playSentenceAudio(item.sentence, "uk", true);
        if (signal.aborted) break;

        const recallSecs = Math.max(2, Math.round(pauseSec));
        for (let s = recallSecs; s > 0; s--) {
          updateDockDisplay(item, `⏳ 2/4 · Спробуй скласти німецькою (${s} с)...`);
          await waitAbortable(1000, signal);
        }

        const cueWord = item.spokenLemma || item.headword;
        updateDockDisplay(item, `🔑 3/4 · Підказка слова: ${cueWord}`);
        await playSingleTTS(cueWord, "de", false, true, true);
        if (signal.aborted) break;
        await waitAbortable(Math.max(1500, pauseMs), signal);

        updateDockDisplay(item, "🇩🇪 4/4 · Перевірка: повне речення (1.0x)");
        await playSentenceAudio(item.sentence, "de_normal", true);
        if (signal.aborted) break;
        await waitAbortable(pauseMs, signal);
      } else if (pattern === "recall") {
        updateDockDisplay(item, "🇺🇦 1/4 · Слухаємо переклад");
        await playSentenceAudio(item.sentence, "uk", true);
        if (signal.aborted) break;

        const recallSecs = Math.max(1, Math.round(pauseSec));
        for (let s = recallSecs; s > 0; s--) {
          updateDockDisplay(item, `⏳ 2/4 · Згадайте німецькою (${s} с)...`);
          await waitAbortable(1000, signal);
        }

        updateDockDisplay(item, "🐢 3/4 · Німецька (повільно 0.8x)");
        await playSentenceAudio(item.sentence, "de_slow", true);
        if (signal.aborted) break;
        await waitAbortable(900, signal);

        updateDockDisplay(item, "🇩🇪 4/4 · Німецька (природно 1.0x)");
        await playSentenceAudio(item.sentence, "de_normal", true);
        if (signal.aborted) break;
        await waitAbortable(pauseMs, signal);
      } else if (pattern === "immersion") {
        updateDockDisplay(item, "🇩🇪 1/3 · Німецька (1.0x)");
        await playSentenceAudio(item.sentence, "de_normal", true);
        if (signal.aborted) break;
        await waitAbortable(700, signal);

        updateDockDisplay(item, "🇺🇦 2/3 · Український переклад");
        await playSentenceAudio(item.sentence, "uk", true);
        if (signal.aborted) break;
        await waitAbortable(700, signal);

        updateDockDisplay(item, "🇩🇪 3/3 · Закріплення (1.0x)");
        await playSentenceAudio(item.sentence, "de_normal", true);
        if (signal.aborted) break;
        await waitAbortable(pauseMs, signal);
      } else if (pattern === "de_only") {
        updateDockDisplay(item, "🐢 1/2 · Німецька (0.8x)");
        await playSentenceAudio(item.sentence, "de_slow", true);
        if (signal.aborted) break;
        await waitAbortable(pauseMs, signal);

        updateDockDisplay(item, "🇩🇪 2/2 · Німецька (1.0x)");
        await playSentenceAudio(item.sentence, "de_normal", true);
        if (signal.aborted) break;
        await waitAbortable(pauseMs, signal);
      } else {
        updateDockDisplay(item, "🇩🇪 Німецька (1.0x)");
        await playSentenceAudio(item.sentence, "de_normal", true);
        if (signal.aborted) break;
        await waitAbortable(pauseMs, signal);
      }

      if (signal.aborted) break;

      const loopEnabled = document.getElementById("player-loop").checked;
      if (state.currentTrackIndex + 1 < state.playlist.length) {
        state.currentTrackIndex += 1;
      } else if (loopEnabled) {
        // Коли пройшли всі слова по колу, у режимі рандому наново перемішуємо слова!
        if (pattern === "random_word_3") {
          rebuildPlaylist(true);
        }
        state.currentTrackIndex = 0;
      } else {
        stopPodcastPlayback();
        break;
      }
    }
  } catch (err) {
    if (err.message !== "aborted") {
      console.error("Podcast error:", err);
    }
  }
}

// ==================== ЗГОРТАННЯ НИЖНЬОГО АУДІО-ПЛЕЄРА ====================

function getDockMode() {
  return state.activeTab === "all" ? "cards" : "tools";
}

function getDefaultDockCollapsed() {
  if (window.innerWidth <= 768) return true;
  // На вкладках Вправ, Граматики, Бази та AI плеєр за замовчуванням згорнутий у компактний ярлик,
  // щоб не перекривати нижні кнопки й поля вводу.
  return state.activeTab !== "all";
}

function setDockCollapsed(collapsed) {
  state.dockOverride = state.dockOverride || { cards: null, tools: null };
  state.dockOverride[getDockMode()] = Boolean(collapsed);
  if (getDockMode() === "cards") {
    try {
      localStorage.setItem("du_dock_collapsed_cards", collapsed ? "1" : "0");
    } catch (_) {}
  }
  syncDockVisibility();
}

function syncDockVisibility() {
  const dock = document.getElementById("audio-dock");
  const pill = document.getElementById("audio-dock-pill");
  const isReview = state.activeTab === "review";
  const mode = getDockMode();
  const override = state.dockOverride ? state.dockOverride[mode] : null;
  const collapsed = override !== null && override !== undefined ? override : getDefaultDockCollapsed();
  if (dock) dock.classList.toggle("hidden", isReview || collapsed);
  if (pill) pill.classList.toggle("hidden", isReview || !collapsed);
  document.body.classList.toggle("dock-collapsed", isReview || collapsed);
}

function initDockCollapsedState() {
  state.dockOverride = { cards: null, tools: null };
  try {
    const saved = localStorage.getItem("du_dock_collapsed_cards");
    if (saved === "1") state.dockOverride.cards = true;
    else if (saved === "0") state.dockOverride.cards = false;
  } catch (_) {}
  window.addEventListener("resize", () => syncDockVisibility());
  syncDockVisibility();
}

// ==================== AI КОНСТРУКТОР ТА ІМПОРТ JSON ====================

async function handleGeneratePrompt() {
  const mode = document.querySelector('input[name="gen-mode"]:checked')?.value || "word_list";
  const categoryName = document.getElementById("builder-category").value.trim() || "Нові слова";
  const userInput = document.getElementById("builder-words").value.trim();
  const includeKnown = document.getElementById("builder-include-vocab").checked;
  const statusBox = document.getElementById("prompt-status");

  if (!userInput) {
    if (statusBox) {
      statusBox.textContent = "Введіть список слів або оберіть шаблон граматичної підтеми.";
      statusBox.className = "status-box error";
      statusBox.classList.remove("hidden");
    }
    document.getElementById("builder-words")?.focus();
    return;
  }

  if (statusBox) {
    statusBox.classList.add("hidden");
  }

  const res = await fetch("/api/build-prompt", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode,
      category_name: categoryName,
      user_input: userInput,
      include_known_vocab: includeKnown,
    }),
  });
  const data = await res.json();
  const outputEl = document.getElementById("prompt-output");
  outputEl.value = data.prompt || "";
  document.getElementById("btn-copy-prompt").disabled = false;
  if (statusBox) {
    statusBox.textContent = "✅ Промпт згенеровано! Скопіюй його і встав у чат ШІ.";
    statusBox.className = "status-box";
    statusBox.classList.remove("hidden");
  }
}

async function handleCopyPrompt() {
  const outputEl = document.getElementById("prompt-output");
  if (!outputEl.value) return;
  await navigator.clipboard.writeText(outputEl.value);
  const btn = document.getElementById("btn-copy-prompt");
  const prev = btn.textContent;
  btn.textContent = "✅ Скопійовано!";
  setTimeout(() => {
    btn.textContent = prev;
  }, 1800);
}

async function handleImportJson(preview) {
  const input = document.getElementById("json-import-input");
  const jsonText = input.value.trim();
  const generateTts = document.getElementById("import-run-tts").checked;
  const statusBox = document.getElementById("import-status");
  const previewButton = document.getElementById("btn-import-json");
  const confirmButton = document.getElementById("btn-confirm-import");
  confirmButton.classList.add("hidden");

  if (!jsonText) {
    statusBox.textContent = "Будь ласка, вставте JSON-пакет у поле вище.";
    statusBox.className = "status-box error";
    statusBox.classList.remove("hidden");
    return;
  }

  statusBox.textContent = preview ? "Перевіряємо пакет…" : "Зберігаємо пакет та готуємо озвучення…";
  statusBox.className = "status-box";
  statusBox.classList.remove("hidden");

  previewButton.disabled = true;
  input.readOnly = true;
  try {
    const res = await fetch("/api/import-pack", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ json_text: jsonText, generate_tts: generateTts, preview }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Помилка імпорту");
    }

    const { new: added, changed, unchanged } = data.import.counts;
    const summary = `Нових карток: ${added}. Змінених: ${changed}. Незмінних: ${unchanged}.`;
    if (preview) {
      statusBox.textContent = summary;
      confirmButton.classList.toggle("hidden", added + changed === 0);
    } else {
      statusBox.textContent = `Пакет збережено. ${summary} ${audioStatsText(data.tts)}`;
      await loadCards();
    }
  } catch (err) {
    statusBox.textContent = `❌ ${err.message}`;
    statusBox.className = "status-box error";
  } finally {
    previewButton.disabled = false;
    input.readOnly = false;
  }
}

function audioStatsText(stats) {
  const retry = stats.failed
    ? ` Потребують повторної озвучки (ID речень): ${stats.failed_sentence_ids.join(", ")}.`
    : "";
  return `Озвучено речень: ${stats.generated}.${retry}`;
}

async function handleRegenerateAllTTS() {
  const statusBox = document.getElementById("import-status");
  statusBox.textContent = "🔊 Перевіряємо та генеруємо MP3 озвучку для всіх речень у базі...";
  statusBox.className = "status-box";
  statusBox.classList.remove("hidden");

  try {
    const res = await fetch("/api/generate-audio", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Озвучення не вдалося");
    statusBox.textContent = audioStatsText(data.stats);
    await loadCards();
  } catch (err) {
    statusBox.textContent = `❌ Помилка генерації озвучки: ${err.message}`;
    statusBox.className = "status-box error";
  }
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

const today = {
  limit: 10,
  session: null,
  queue: [],
  baseCount: 0,
  index: 0,
  current: null,
  request: 0,
  saving: false,
  reloadOnReturn: false,
  stats: { done: 0, advanced: 0, again: 0, hints: 0, wrong: 0 },
  pendingNote: "",
  audioPlayedFor: "",
  showAnswer: false,
  usedHint: false,
  hintShown: false,
  draft: "",
  recognition: null,
  tailSeq: 0,
};

function bindReviewEvents() {
  document.getElementById("today-refresh")?.addEventListener("click", () => loadToday(true));
  const switchBox = document.getElementById("today-mode-switch");
  if (switchBox) {
    switchBox.querySelectorAll("[data-limit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const limit = Number(btn.dataset.limit || 10);
        if (!limit) return;
        today.limit = limit;
        switchBox.querySelectorAll("[data-limit]").forEach((b) => b.classList.toggle("active", b === btn));
        loadToday(true);
      });
    });
  }
}

function normAnswer(value) {
  return String(value ?? "")
    .toLowerCase()
    .replace(/[.,!?;:"'«»()—–]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function answerVariants(answer) {
  const raw = String(answer ?? "").trim();
  if (!raw) return [];
  const parts = raw.split(/\s*\/\s*/).map((s) => s.trim()).filter(Boolean);
  return parts.length > 1 ? parts : [raw];
}

function isAnswerCorrect(given, expected) {
  const g = normAnswer(given);
  if (!g) return false;
  return answerVariants(expected).some((variant) => normAnswer(variant) === g);
}

function compareGermanDraft(draftText, expectedText) {
  const tokenize = (s) =>
    String(s ?? "")
      .replace(/[.,!?;:„"«»()—–-]/g, " ")
      .trim()
      .split(/\s+/)
      .filter(Boolean);
  const got = tokenize(draftText);
  const exp = tokenize(expectedText);
  if (!got.length) return { hasDraft: false, exact: false };
  const exact =
    got.length === exp.length &&
    got.every((w, i) => w.toLowerCase() === exp[i].toLowerCase());
  return { hasDraft: true, exact };
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function showTodayStatus(message) {
  const status = document.getElementById("today-status");
  if (status) status.textContent = message || "";
}

function stopTodaySpeech() {
  if (today.recognition) {
    try {
      today.recognition.stop();
    } catch (_) {}
    today.recognition = null;
  }
}

function startTodayRecognition(onResult, btn) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    showTodayStatus("🎤 Мікрофон недоступний у цьому браузері — введи текст вручну.");
    return;
  }
  if (today.recognition) {
    stopTodaySpeech();
    return;
  }
  const SILENCE_TIMEOUT_MS = 4500;
  let silenceTimer = null;
  const clearTimer = () => {
    if (silenceTimer) {
      clearTimeout(silenceTimer);
      silenceTimer = null;
    }
  };
  const armTimer = (recRef) => {
    clearTimer();
    silenceTimer = setTimeout(() => {
      if (today.recognition === recRef) {
        try { recRef.stop(); } catch (_) {}
      }
    }, SILENCE_TIMEOUT_MS);
  };

  const rec = new SR();
  rec.lang = "de-DE";
  rec.interimResults = true;
  rec.continuous = true;
  rec.maxAlternatives = 1;
  rec.onresult = (ev) => {
    armTimer(rec);
    let finalStr = "";
    let interimStr = "";
    for (let i = 0; i < ev.results.length; i++) {
      const part = ev.results[i][0].transcript;
      if (ev.results[i].isFinal) finalStr += (finalStr ? " " : "") + part.trim();
      else interimStr += part;
    }
    const text = `${finalStr}${interimStr ? ` ${interimStr.trim()}` : ""}`.trim();
    if (text) onResult(text);
  };
  rec.onspeechstart = () => armTimer(rec);
  rec.onerror = (ev) => {
    if (ev.error === "no-speech" && today.recognition === rec) return;
    clearTimer();
    showTodayStatus("🎤 Не вдалося розпізнати мову. Спробуй ще раз або введи текст вручну.");
  };
  rec.onend = () => {
    clearTimer();
    if (today.recognition === rec) today.recognition = null;
    btn?.classList.remove("listening");
    showTodayStatus("🎙 Запис зупинено — перевір розпізнаний текст перед оцінкою.");
  };
  today.recognition = rec;
  btn?.classList.add("listening");
  try {
    rec.start();
    showTodayStatus("🎤 Слухаю… говори німецьке речення (після початку мовлення пауза до 4.5 сек або натисни мікрофон ще раз).");
  } catch (_) {
    clearTimer();
    btn?.classList.remove("listening");
  }
}

function attachTodayUmlaut(input) {
  if (!input || !window.DuApp.createUmlautBar) return;
  const row = input.closest(".today-input-row");
  if (row) row.insertAdjacentElement("afterend", window.DuApp.createUmlautBar(input));
}

function todayPendingNoteHtml() {
  const note = today.pendingNote;
  if (!note) return "";
  today.pendingNote = "";
  return `<div class="today-feedback ok"><strong>✅ ${escapeHtml(note)}</strong></div>`;
}

function todayMetaHtml(step) {
  const tailCount = Math.max(0, today.queue.length - today.baseCount);
  let counter = "";
  if (today.index < today.baseCount) {
    counter = `Крок ${today.index + 1} з ${today.baseCount}` + (tailCount > 0 ? ` (+${tailCount} повтор)` : "");
  } else {
    counter = `Повтор ${today.index - today.baseCount + 1} з ${tailCount}`;
  }
  return `
    <div class="today-step-meta">
      <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
        <span class="today-step-label">${escapeHtml(step.label || "Крок")}</span>
        ${step.isTail ? '<span class="today-tail-badge">🔁 Повтор у кінці заняття</span>' : ""}
      </div>
      <span class="today-step-counter">${counter}</span>
    </div>`;
}

function todayRatingButtonsHtml(step) {
  const ni = step.next_intervals || {};
  const label = (key, fallback) => (ni[key]?.label ? `${fallback} (${ni[key].label})` : fallback);
  return `
    <button type="button" class="btn-secondary" data-rating="again">${escapeHtml(label("again", "❌ Не згадав"))}</button>
    <button type="button" class="btn-secondary" data-rating="hard">${escapeHtml(label("hard", "😅 Важко"))}</button>
    <button type="button" class="btn-primary" data-rating="good">${escapeHtml(label("good", "✅ Згадав"))}</button>`;
}

function addTailStep(step, fallbackLabel, force = false) {
  if (!step || (step.isTail && !force)) return false;
  today.tailSeq++;
  const baseLabel = String(step.label || fallbackLabel || "").replace(/^🔁 Повтор у кінці заняття · /, "");
  const tail = {
    ...step,
    id: `${step.id || "step"}:tail:${today.tailSeq}`,
    isTail: true,
    label: `🔁 Повтор у кінці заняття · ${baseLabel}`,
  };
  delete tail._done;
  delete tail._result;
  delete tail._advanced;
  delete tail._usedHint;
  delete tail._rawOk;
  delete tail._counted;
  delete tail._tailAdded;
  delete tail._order;
  delete tail._revealed;
  today.queue.push(tail);
  return true;
}

function bindTodayHint(box, step, item, promptText, customHint = "") {
  const btn = box.querySelector("#today-hint-btn");
  if (!btn) return;
  btn.addEventListener("click", () => {
    today.usedHint = true;
    let hint = customHint || item.hint || "";
    if (!hint) {
      const answer = String(item.answer || "").trim();
      hint = answer
        ? `Перша літера: ${answer.charAt(0)}…`
        : `Підказка: ${String(promptText || "").trim().charAt(0)}…`;
    }
    const hintEl = box.querySelector("#today-hint-text");
    if (hintEl) {
      hintEl.textContent = `💡 ${hint}`;
      hintEl.classList.remove("hidden");
    }
    const fb = box.querySelector("#today-step-feedback");
    if (fb) {
      fb.innerHTML = `<div class="today-feedback warn">🟡 Підказку взято: завдання не зараховано як чисте — воно повториться в кінці сесії.</div>`;
    }
    btn.disabled = true;
  });
}

function activateTab(tab) {
  const btn = document.querySelector(`.tab-btn[data-tab="${tab}"]`);
  if (!btn) return;
  document.querySelectorAll(".tab-btn").forEach((b) => {
    const isAct = b === btn;
    b.classList.toggle("active", isAct);
    b.setAttribute("aria-selected", isAct ? "true" : "false");
  });
  if (state.activeTab === "review" && tab !== "review") {
    if (today.saving) today.reloadOnReturn = true;
    today.request++;
    today.saving = false;
    stopTodaySpeech();
    stopCurrentAudio();
    hidePopupImmediate();
  }
  state.activeTab = tab;

  const studying = tab === "all";
  document.getElementById("study-view").classList.toggle("hidden", !studying);
  document.getElementById("study-controls").classList.toggle("hidden", !studying);
  document.getElementById("ui-switcher")?.classList.toggle("hidden", !studying);
  document.getElementById("workbench-view")?.classList.toggle("hidden", tab !== "workbench");
  document.getElementById("grammar-labs-view")?.classList.toggle("hidden", tab !== "grammar_labs");
  document.getElementById("vocab-db-view")?.classList.toggle("hidden", tab !== "vocab_db");
  document.getElementById("builder-view").classList.toggle("hidden", tab !== "builder");
  document.getElementById("review-view").classList.toggle("hidden", tab !== "review");
  syncDockVisibility();
}

async function jumpToTarget(target) {
  if (!target) return;
  if (target.kind === "workbench" && target.exercise_key) {
    activateTab("workbench");
    await window.DuApp.workbench?.jumpToItem(target.exercise_key, target.item_key);
  } else if (target.kind === "grammar" && target.module_slug) {
    activateTab("grammar_labs");
    await window.DuApp.grammarLabs?.jumpToItem(target.module_slug, target.sub_slug, target.item_key);
  }
}

async function refreshReviewBadge() {
  const reqId = ++state.badgeReqId;
  try {
    const res = await fetch("/api/today/counts", { cache: "no-store" });
    if (!res.ok) return null;
    const data = await res.json();
    if (reqId !== state.badgeReqId) return null;
    const badge = document.getElementById("count-review");
    const total = Number(data.actionable_today_count || 0);
    if (badge) {
      if (total <= 0) {
        badge.classList.add("hidden");
      } else {
        badge.classList.remove("hidden");
        badge.textContent = String(total);
      }
    }
    if (today.session) {
      today.session.actionable_today_count = total;
    }
    const todayBadge = document.getElementById("today-count-badge");
    if (todayBadge) {
      if (total <= 0) {
        todayBadge.classList.add("hidden");
      } else {
        todayBadge.classList.remove("hidden");
        todayBadge.textContent = `Сьогодні: ${total}`;
      }
    }
    return data;
  } catch (_) {
    return null;
  }
}

function renderProgressDashboard(dash, todayData = null) {
  const box = document.getElementById("review-dashboard");
  if (!box || !dash) return;
  const firstZ = (dash.zashkvars || [])[0] || null;
  const todayTotal = todayData?.actionable_today_count ?? (Number(dash.review_due_count || 0) + Number(dash.zashkvar_count || 0));

  const zListHtml = (dash.zashkvars || []).length
    ? `
      <div style="margin-top:12px;">
        <div class="wb-header-bar">
          <strong>🔴 Активні помилки — почни саме з них (відповів правильно → помилка закривається):</strong>
          ${firstZ ? `<button type="button" class="btn-primary btn-sm" id="dash-start-zashkvar">🎯 Почати з помилки →</button>` : ""}
        </div>
        <div class="zashkvar-list">
          ${dash.zashkvars
            .slice(0, 6)
            .map(
              (z, i) => `
            <div class="zashkvar-row">
              <div>
                <strong>${escapeHtml(z.label)}</strong>
                ${z.word_lemma ? ` · <span class="vdb-form-chip">${escapeHtml(z.word_lemma)}</span>` : ""}
                ${
                  z.snippet
                    ? `<div class="vdb-form-sub" style="margin-top:2px;">«${escapeHtml(z.snippet)}»</div>`
                    : z.grammar_tag && !z.label.includes(z.grammar_tag)
                      ? `<span class="vdb-form-sub"> ${escapeHtml(z.grammar_tag)}</span>`
                      : ""
                }
              </div>
              <button type="button" class="btn-secondary btn-sm" data-z-idx="${i}">Повторити →</button>
            </div>`
            )
            .join("")}
        </div>
      </div>`
    : `<p class="panel-hint" style="margin-top:8px;">🎉 Активних помилок немає! Усі проблемні завдання закрито.</p>`;

  const wordRowsHtml = (dash.word_mastery || [])
    .map((w, i) => {
      let badge = `<span class="item-status-badge">🌱 ${w.passed_items}/${w.total_items}</span>`;
      let actionBtn = "";
      if (w.stage === "mastered") {
        badge = `<span class="item-status-badge status-passed" title="Слово засвоєне за 4 кроками SRS; пройдено вправ: ${w.passed_items}/${w.total_items}">✅ Знаю · вправи ${w.passed_items}/${w.total_items}</span>`;
      } else if (w.stage === "zashkvar" && w.first_fail) {
        badge = `<span class="item-status-badge status-failed">🔴 ${w.failed_items} помил. · ${w.passed_items}/${w.total_items}</span>`;
        actionBtn = `<button type="button" class="btn-secondary btn-sm" data-wm-fail="${i}">Повторити →</button>`;
      } else if (w.next_pending) {
        badge = `<span class="item-status-badge status-due">🔥 ${w.passed_items}/${w.total_items} вправ</span>`;
        actionBtn = `<button type="button" class="btn-secondary btn-sm" data-wm-next="${i}">Продовжити →</button>`;
      }
      return `
        <div class="word-mastery-row">
          <div>
            <strong>${escapeHtml(w.headword)}</strong>
            ${w.translation ? `<span class="vdb-form-sub"> — ${escapeHtml(w.translation)}</span>` : ""}
          </div>
          <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            <span class="wm-progress-bar"><span class="wm-progress-fill ${w.failed_items > 0 ? "has-fail" : ""}" style="width:${w.percent}%;"></span></span>
            ${badge}
            ${actionBtn}
          </div>
        </div>`;
    })
    .join("");

  box.innerHTML = `
    <div class="wb-header-bar">
      <div>
        <div class="panel-step-badge">Мій прогрес · Слово засвоєне = 4 кроки пам'яті (SRS); вправи рахуються окремо</div>
      </div>
      <div class="form-actions" style="margin:0; flex-wrap:wrap;">
        <button type="button" class="btn-secondary btn-sm" id="dash-export-progress" title="Завантажити JSON зі своїм прогресом, оцінками та історією">⬇ Експорт прогресу</button>
        <button type="button" class="btn-secondary btn-sm" id="dash-import-progress" title="Відновити прогрес з JSON-файлу">⬆ Імпорт прогресу</button>
        <button type="button" class="btn-secondary btn-sm" id="dash-export-csv" title="Завантажити картки й речення у CSV для Anki/Excel">⬇ CSV (Anki)</button>
        <input type="file" id="dash-import-file" accept="application/json,.json" class="hidden" />
      </div>
    </div>
    <div id="dash-io-status" class="panel-hint" style="margin:4px 0;"></div>
    <div class="progress-kpi-grid">
      <div class="progress-kpi-tile">
        <span class="progress-kpi-label">☀️ Завдань на сьогодні</span>
        <span class="progress-kpi-value">${todayTotal}</span>
      </div>
      <div class="progress-kpi-tile ${dash.zashkvar_count > 0 ? "kpi-alert" : ""}">
        <span class="progress-kpi-label">🔴 Активних помилок</span>
        <span class="progress-kpi-value">${dash.zashkvar_count}</span>
      </div>
      <div class="progress-kpi-tile">
        <span class="progress-kpi-label">✅ Знаю слів (засвоєно)</span>
        <span class="progress-kpi-value">${dash.words_mastered_count} / ${dash.words_active_count}</span>
      </div>
      <div class="progress-kpi-tile">
        <span class="progress-kpi-label">📚 Граматика · опрацьовано тем</span>
        <span class="progress-kpi-value">${dash.grammar_started_modules_count ?? 0} з ${dash.grammar_total_modules ?? 10}</span>
      </div>
    </div>
    ${zListHtml}
    ${
      wordRowsHtml
        ? `<details style="margin-top:10px;">
            <summary class="complexity-summary"><span class="complexity-arrow">▶</span><strong>📊 Прогрес по кожному активному слову (${dash.words_active_count})</strong></summary>
            <div class="word-mastery-list">${wordRowsHtml}</div>
          </details>`
        : ""
    }
  `;

  box.querySelector("#dash-start-zashkvar")?.addEventListener("click", () => jumpToTarget(firstZ));
  box.querySelectorAll("[data-z-idx]").forEach((btn) => {
    btn.addEventListener("click", () => jumpToTarget(dash.zashkvars[Number(btn.dataset.zIdx)]));
  });
  box.querySelectorAll("[data-wm-fail]").forEach((btn) => {
    const w = dash.word_mastery[Number(btn.dataset.wmFail)];
    btn.addEventListener("click", () => jumpToTarget(w?.first_fail));
  });
  box.querySelectorAll("[data-wm-next]").forEach((btn) => {
    const w = dash.word_mastery[Number(btn.dataset.wmNext)];
    btn.addEventListener("click", () => jumpToTarget(w?.next_pending));
  });

  const ioStatus = box.querySelector("#dash-io-status");
  const setIoStatus = (text, isErr = false) => {
    if (!ioStatus) return;
    ioStatus.textContent = text || "";
    ioStatus.style.color = isErr ? "#a61e1e" : "";
  };
  box.querySelector("#dash-export-progress")?.addEventListener("click", async () => {
    try {
      setIoStatus("⏳ Готуємо експорт прогресу...");
      const res = await fetch("/api/progress/export", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const stamp = new Date().toISOString().slice(0, 10);
      downloadBlob(
        new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
        `du_progress_${stamp}.json`
      );
      setIoStatus("✅ Прогрес експортовано у JSON.");
    } catch (err) {
      setIoStatus(`❌ Не вдалося експортувати прогрес: ${err.message}`, true);
    }
  });
  box.querySelector("#dash-export-csv")?.addEventListener("click", async () => {
    try {
      setIoStatus("⏳ Готуємо CSV...");
      const res = await fetch("/api/export-csv", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      downloadBlob(blob, "deutsch_karten.csv");
      setIoStatus("✅ CSV (Anki/Excel) завантажено.");
    } catch (err) {
      setIoStatus(`❌ Не вдалося експортувати CSV: ${err.message}`, true);
    }
  });
  const importInput = box.querySelector("#dash-import-file");
  box.querySelector("#dash-import-progress")?.addEventListener("click", () => importInput?.click());
  importInput?.addEventListener("change", async () => {
    const file = importInput.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const payload = JSON.parse(text);
      if (!window.confirm("Імпорт замінить поточний прогрес, історію помилок і оцінки тест-драйву. Продовжити?")) {
        importInput.value = "";
        return;
      }
      setIoStatus("⏳ Імпортуємо прогрес...");
      const res = await fetch("/api/progress/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const skipped = data.import?.skipped ?? 0;
      await loadToday(true);
      showTodayStatus(`✅ Прогрес імпортовано (пропущено: ${skipped}).`);
    } catch (err) {
      setIoStatus(`❌ Не вдалося імпортувати прогрес: ${err.message}`, true);
    } finally {
      importInput.value = "";
    }
  });
}

async function loadTodayDashboard() {
  try {
    const [dashRes, countsRes] = await Promise.all([
      fetch("/api/progress/dashboard", { cache: "no-store" }),
      fetch("/api/today/counts", { cache: "no-store" }),
    ]);
    if (!dashRes.ok) return;
    const dash = await dashRes.json();
    const counts = countsRes.ok ? await countsRes.json() : null;
    renderProgressDashboard(dash, counts);
  } catch (_) {}
}

function renderTodayHeader() {
  const hint = document.getElementById("today-portions-hint");
  const badge = document.getElementById("today-count-badge");
  const data = today.session;
  if (!data) return;
  const actionable = Number(data.actionable_today_count || 0);
  const portion = today.baseCount;
  const remaining = Number(data.remaining_after_portion || 0);
  const mins = Math.max(1, Number(data.estimated_minutes || 0));
  if (hint) {
    if (!actionable && portion === 0) {
      hint.innerHTML = `🎉 На сьогодні обов'язкових повторів немає. <button type="button" class="btn-secondary btn-sm" id="today-go-dict">📖 Відкрити словник</button>`;
      hint.querySelector("#today-go-dict")?.addEventListener("click", () => activateTab("vocab_db"));
    } else {
      let text = actionable > 0
        ? `Порція на сьогодні: ${portion} кроків (≈ ${mins} хв).`
        : `Нових тем граматики для старту: ${portion}.`;
      if (remaining > 0) {
        text += ` Решту (${remaining}) можна добрати кнопкою «Ще +5» після фінішу або в наступній сесії.`;
      }
      hint.textContent = text;
    }
  }
  if (badge) {
    if (actionable > 0) {
      badge.classList.remove("hidden");
      badge.textContent = `Сьогодні: ${actionable}`;
    } else {
      badge.classList.add("hidden");
    }
  }
}

async function loadToday(focus = false) {
  const request = ++today.request;
  today.saving = false;
  today.reloadOnReturn = false;
  today.session = null;
  today.queue = [];
  today.baseCount = 0;
  today.index = 0;
  today.current = null;
  today.pendingNote = "";
  today.showAnswer = false;
  today.usedHint = false;
  today.hintShown = false;
  today.draft = "";
  today.audioPlayedFor = "";
  today.stats = { done: 0, advanced: 0, again: 0, hints: 0, wrong: 0 };
  stopTodaySpeech();
  stopCurrentAudio();
  hidePopupImmediate();
  const stepBox = document.getElementById("today-step");
  if (stepBox) stepBox.innerHTML = "";
  showTodayStatus("Збираємо порцію на сьогодні…");
  try {
    const res = await fetch(`/api/today/session?limit=${today.limit}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (request !== today.request) return;
    today.session = data;
    today.queue = (data.items || []).map((item) => ({ ...item, isTail: false, _done: false }));
    today.baseCount = today.queue.length;
    today.index = 0;
    renderTodayHeader();
    showTodayStatus("");
    renderTodayStep(focus);
    refreshReviewBadge();
    loadTodayDashboard();
  } catch (_) {
    if (request !== today.request) return;
    showTodayStatus("Не вдалося зібрати сесію. Спробуй оновити.");
  }
}

async function loadExtraToday(extraLimit) {
  const request = today.request;
  const btn = document.getElementById("today-extra-5");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Шукаємо ще…";
  }
  try {
    const res = await fetch(`/api/today/session?limit=${extraLimit}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (request !== today.request) return;
    const existing = new Set(today.queue.map((it) => it.id));
    const fresh = (data.items || [])
      .filter((it) => !existing.has(it.id))
      .map((it) => ({ ...it, isTail: false, _done: false }));
    if (!fresh.length) {
      showTodayStatus("На сьогодні більше немає доступних завдань — гарна робота!");
      if (btn) {
        btn.disabled = false;
        btn.textContent = "➕ Потренуватися ще (+5)";
      }
      return;
    }
    today.session = { ...today.session, ...data };
    today.queue = fresh;
    today.baseCount = fresh.length;
    today.index = 0;
    today.current = null;
    today.pendingNote = "";
    today.showAnswer = false;
    today.usedHint = false;
    today.hintShown = false;
    today.draft = "";
    today.audioPlayedFor = "";
    today.stats = { done: 0, advanced: 0, again: 0, hints: 0, wrong: 0 };
    showTodayStatus("");
    renderTodayHeader();
    renderTodayStep(true);
    refreshReviewBadge();
  } catch (_) {
    if (request !== today.request) return;
    showTodayStatus("Не вдалося добрати додаткові завдання.");
    if (btn) {
      btn.disabled = false;
      btn.textContent = "➕ Потренуватися ще (+5)";
    }
  }
}

function renderTodayStep(focus = false) {
  const box = document.getElementById("today-step");
  if (!box) return;
  if (!today.queue.length || today.index >= today.queue.length) {
    renderTodayFinal();
    return;
  }
  const step = today.queue[today.index];
  today.current = step;
  if (step._done) {
    renderDoneExerciseStep(box, step, focus);
    return;
  }
  if (step.kind === "card") renderCardStep(box, step, focus);
  else if (step.kind === "grammar") renderGrammarStep(box, step, focus);
  else if (step.kind === "exercise") renderExerciseStep(box, step, focus);
  else renderGenericExerciseStep(box, step, focus);
}

function renderCardStep(box, step, focus = false) {
  const sentence = step.sentence || {};
  const isUkToDe = step.mode === "uk_to_de";
  const isAudio = step.mode === "audio";
  const revealed = Boolean(today.showAnswer);
  const noteHtml = todayPendingNoteHtml();

  let bodyHtml = "";
  if (isUkToDe) {
    bodyHtml = `
      <p class="today-sentence-uk">🇺🇦 ${escapeHtml(sentence.uk || "")}</p>
      <p class="today-word-hint">Цільове слово: <strong>${escapeHtml(step.translation || "")}</strong>${today.hintShown ? ` · підказка: <strong>${escapeHtml(String(step.headword || "").trim().charAt(0))}…</strong>` : ""}</p>
      ${
        revealed
          ? ""
          : `<div class="today-input-row">
        <input type="text" id="today-uk-de-input" class="control-input" placeholder="Введи німецьке речення або скажи вголос…" value="${escapeAttr(today.draft || "")}" autocomplete="off" />
        <button type="button" class="btn-secondary btn-sm today-mic-btn" id="today-mic-btn">🎤 Сказати</button>
      </div>
      <div class="today-actions-row">
        <button type="button" class="btn-secondary btn-sm" id="today-hint-btn">💡 Перша літера</button>
        <button type="button" class="btn-primary" id="today-reveal">Показати німецький оригінал</button>
      </div>`
      }`;
  } else {
    const promptHtml = isAudio
      ? `<p class="panel-hint">🎧 Прослухай речення і пригадай його зміст.</p>`
      : `<p class="today-sentence-de" lang="de">${escapeHtml(sentence.de || "")}</p>`;
    bodyHtml = `
      ${promptHtml}
      <div class="today-actions-row">
        <button type="button" class="btn-secondary btn-sm" id="today-listen">🔊 Слухати німецькою</button>
        <button type="button" class="btn-secondary btn-sm" id="today-listen-slow">🐢 Повільніше</button>
        ${revealed ? "" : `<button type="button" class="btn-primary" id="today-reveal">Показати відповідь</button>`}
      </div>`;
  }

  let answerHtml = "";
  if (revealed) {
    let draftNote = "";
    if (isUkToDe && String(today.draft || "").trim()) {
      const draft = String(today.draft).trim();
      const matches = normAnswer(draft) === normAnswer(sentence.de || "");
      draftNote = matches
        ? `<div class="today-feedback ok">✅ Твій варіант збігається з оригіналом!</div>`
        : `<div class="today-feedback warn">Твій варіант: «${escapeHtml(draft)}» — порівняй із оригіналом.</div>`;
    }
    answerHtml = `
      <div class="today-answer-box">
        ${draftNote}
        <div id="today-card-sentence"></div>
        <div class="today-ratings" role="group" aria-label="Оцінка відповіді">${todayRatingButtonsHtml(step)}</div>
        ${step.isTail ? `<div class="today-actions-row"><button type="button" class="btn-secondary btn-sm" id="today-postpone-btn">⏭ Відкласти на завтра</button></div>` : ""}
      </div>`;
  }

  box.innerHTML = `
    <div class="today-step-card">
      ${noteHtml}
      ${todayMetaHtml(step)}
      ${bodyHtml}
      ${answerHtml}
      <div id="today-step-feedback"></div>
    </div>`;

  if (isUkToDe && !revealed) {
    const input = box.querySelector("#today-uk-de-input");
    attachTodayUmlaut(input);
    input?.addEventListener("input", () => {
      today.draft = input.value;
    });
    input?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        today.draft = input.value;
        today.showAnswer = true;
        renderTodayStep(true);
        playSentenceAudio(sentence);
      }
    });
    box.querySelector("#today-mic-btn")?.addEventListener("click", (e) => {
      const btn = e.currentTarget;
      startTodayRecognition((text) => {
        today.draft = text;
        if (input) input.value = text;
        showTodayStatus(`🎤 Розпізнано: «${text}»`);
      }, btn);
    });
    box.querySelector("#today-hint-btn")?.addEventListener("click", () => {
      today.hintShown = true;
      if (input) today.draft = input.value;
      renderTodayStep(true);
    });
  }

  box.querySelector("#today-listen")?.addEventListener("click", () => {
    stopTodaySpeech();
    playSentenceAudio(sentence);
  });
  box.querySelector("#today-listen-slow")?.addEventListener("click", () => {
    stopTodaySpeech();
    playSentenceAudio(sentence, "de_slow");
  });
  box.querySelector("#today-reveal")?.addEventListener("click", () => {
    stopTodaySpeech();
    if (isUkToDe) {
      const input = box.querySelector("#today-uk-de-input");
      if (input) today.draft = input.value;
    }
    today.showAnswer = true;
    renderTodayStep(true);
    if (isUkToDe) playSentenceAudio(sentence);
  });

  if (revealed) {
    const holder = box.querySelector("#today-card-sentence");
    if (holder) {
      const block = createSentenceBlock(null, sentence);
      block.id = "today-result-sentence";
      const deEl = block.querySelector(".sentence-de");
      if (deEl) deEl.lang = "de";
      const details = block.querySelector("details");
      if (details) details.open = true;
      holder.replaceChildren(block);
    }
    box.querySelectorAll("[data-rating]").forEach((btn) => {
      btn.addEventListener("click", () => submitCardRating(step, btn.dataset.rating, btn));
    });
    box.querySelector("#today-postpone-btn")?.addEventListener("click", () => continueToday());
    if (focus) box.querySelector('[data-rating="good"]')?.focus();
  } else {
    if (isAudio && today.audioPlayedFor !== step.id) {
      today.audioPlayedFor = step.id;
      playSentenceAudio(sentence);
    }
    if (focus) {
      (box.querySelector("#today-reveal") || box.querySelector("#today-listen"))?.focus();
    }
  }
}

async function submitCardRating(step, rating, button) {
  if (today.saving) return;
  today.saving = true;
  const request = today.request;
  const buttons = document.querySelectorAll("#today-step [data-rating]");
  buttons.forEach((b) => (b.disabled = true));
  stopTodaySpeech();
  stopCurrentAudio();
  hidePopupImmediate();
  try {
    const res = await fetch(`/api/review/${step.card_id}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        rating,
        direction: step.direction,
        allow_early: Boolean(step.isTail),
      }),
    });
    if (request !== today.request) return;
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        detail = (await res.json()).detail || detail;
      } catch (_) {}
      throw new Error(detail);
    }
    const data = await res.json();
    today.saving = false;
    const previousStage = Number(step.mastery_stage || 0);
    step._result = data;
    step.mastery_stage = Number(data.mastery_stage ?? previousStage);
    step._advanced = step.mastery_stage > previousStage;
    if (rating === "again") {
      today.stats.again++;
      addTailStep(step, "Картка", Boolean(step.isTail));
    }
    today.pendingNote = data.next_review_label || "Наступний повтор заплановано";
    refreshReviewBadge();
    continueToday();
  } catch (err) {
    if (request !== today.request) return;
    today.saving = false;
    buttons.forEach((b) => (b.disabled = false));
    const fb = document.getElementById("today-step-feedback");
    if (fb) {
      fb.innerHTML = `<div class="today-feedback err">⚠️ Не вдалося зберегти оцінку: ${escapeHtml(err.message || "помилка")}. Спробуй ще раз.</div>`;
    }
    button?.focus();
  }
}

function renderExerciseStep(box, step, focus = false) {
  if (step._done) return renderDoneExerciseStep(box, step, focus);
  const key = step.exercise_key;
  const item = step.item || {};
  if (
    (key === "order_full" && Array.isArray(item.chunks)) ||
    (key === "order_clause" && Array.isArray(item.tail_chunks))
  ) {
    return renderOrderStep(box, step, focus);
  }
  if (
    (key === "cloze_grammar" || key === "cloze_audio" || key === "cloze_collocation") &&
    (item.de_template || item.full_de)
  ) {
    return renderClozeStep(box, step, focus);
  }
  if (key === "skeleton" && item.full_de) return renderSkeletonStep(box, step, focus);
  if (key === "audio_zoom" && item.full_de) return renderAudioZoomStep(box, step, focus);
  if (key === "vanishing" && item.step1_full) return renderVanishingStep(box, step, focus);
  if (key === "context_remix" && Array.isArray(item.template_tokens)) {
    return renderContextRemixStep(box, step, focus);
  }
  if (key === "minimal_pairs" && item.sent_a && item.sent_b) {
    return renderMinimalPairsStep(box, step, focus);
  }
  if (key === "synonyms_nuance" && item.prompt_de) {
    return renderSynonymNuanceStep(box, step, focus);
  }
  return renderGenericExerciseStep(box, step, focus);
}

function renderClozeStep(box, step, focus = false) {
  const item = step.item || {};
  const noteHtml = todayPendingNoteHtml();
  const template = String(item.de_template || item.full_de || step.label || "").replace(/_{3,}/g, "_____");
  const chips = Array.isArray(item.choices) && item.choices.length
    ? `<div class="today-choices-row">${item.choices
        .map((c) => `<button type="button" class="btn-secondary btn-sm" data-fill="${escapeAttr(String(c))}">${escapeHtml(String(c))}</button>`)
        .join("")}</div>`
    : "";
  box.innerHTML = `
    <div class="today-step-card">
      ${noteHtml}
      ${todayMetaHtml(step)}
      <p class="today-sentence-de" lang="de">${escapeHtml(template)}</p>
      ${item.uk ? `<p class="today-sentence-uk">🇺🇦 ${escapeHtml(item.uk)}</p>` : ""}
      ${chips}
      <div class="today-input-row">
        <input type="text" id="today-answer-input" class="control-input" placeholder="Впиши пропущене слово..." autocomplete="off" />
        <button type="button" class="btn-primary" id="today-check-btn">Перевірити</button>
      </div>
      <div class="panel-hint hidden" id="today-hint-text"></div>
      <div class="today-actions-row">
        <button type="button" class="btn-secondary btn-sm" id="today-hint-btn">💡 Перша літера</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  bindTodayHint(box, step, item, template);
  const input = box.querySelector("#today-answer-input");
  if (input && today.draft) input.value = today.draft;
  attachTodayUmlaut(input);
  input?.addEventListener("input", () => {
    today.draft = input.value;
  });
  box.querySelectorAll("[data-fill]").forEach((b) => {
    b.addEventListener("click", () => {
      if (!input) return;
      input.value = b.dataset.fill || "";
      today.draft = input.value;
      input.focus();
    });
  });
  const check = () => {
    const val = input?.value || "";
    if (!val.trim()) {
      showTodayStatus("Впиши пропущене слово або натисни «Підказка».");
      return;
    }
    const ok = isAnswerCorrect(val, item.answer || "");
    submitExerciseAnswer(step, ok, today.usedHint, box.querySelector("#today-check-btn"));
  };
  box.querySelector("#today-check-btn")?.addEventListener("click", check);
  input?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      check();
    }
  });
  if (focus) (input || box.querySelector("#today-check-btn"))?.focus();
}

function renderOrderStep(box, step, focus = false) {
  const item = step.item || {};
  const isClause = step.exercise_key === "order_clause" && Array.isArray(item.tail_chunks);
  const chunks = (isClause ? item.tail_chunks : Array.isArray(item.chunks) ? item.chunks : []).map(String);
  const fixedPrefix = isClause ? String(item.fixed_prefix || "") : "";
  if (!step._order) {
    const entries = chunks.map((text, idx) => ({ text, idx }));
    for (let i = entries.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [entries[i], entries[j]] = [entries[j], entries[i]];
    }
    step._order = { entries, picked: [] };
  }
  const noteHtml = todayPendingNoteHtml();
  box.innerHTML = `
    <div class="today-step-card">
      ${noteHtml}
      ${todayMetaHtml(step)}
      <p class="today-sentence-uk">🇺🇦 ${escapeHtml(item.uk || "")}</p>
      ${fixedPrefix ? `<p class="today-sentence-de" lang="de">${escapeHtml(fixedPrefix)} <strong>…</strong></p>` : ""}
      <p class="panel-hint">Склади німецьке речення зі слів у правильному порядку.</p>
      <div id="today-order-picked" class="today-choices-row" style="min-height:38px;"></div>
      <div id="today-order-pool" class="today-choices-row"></div>
      <div class="panel-hint hidden" id="today-hint-text"></div>
      <div class="today-actions-row">
        <button type="button" class="btn-primary" id="today-check-btn">Перевірити</button>
        <button type="button" class="btn-secondary btn-sm" id="today-clear-order">Очистити</button>
        <button type="button" class="btn-secondary btn-sm" id="today-hint-btn">💡 Перша літера</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  const customHint = `Перша літера речення: «${String(item.full_de || chunks[0] || "").trim().charAt(0)}…»`;
  bindTodayHint(box, step, item, item.full_de || "", customHint);

  const drawOrder = () => {
    const pool = box.querySelector("#today-order-pool");
    const pickedBox = box.querySelector("#today-order-picked");
    if (!pool || !pickedBox) return;
    const pickedSet = new Set(step._order.picked);
    pool.innerHTML = step._order.entries
      .filter((e) => !pickedSet.has(e.idx))
      .map((e) => `<button type="button" class="btn-secondary btn-sm" data-order-add="${e.idx}">${escapeHtml(e.text)}</button>`)
      .join("");
    pickedBox.innerHTML = step._order.picked.length
      ? step._order.picked
          .map((idx) => `<button type="button" class="btn-primary btn-sm" data-order-remove="${idx}">${escapeHtml(chunks[idx] || "")}</button>`)
          .join("")
      : `<span class="panel-hint">Натискай слова нижче, щоб додати їх у речення…</span>`;
    pool.querySelectorAll("[data-order-add]").forEach((btn) => {
      btn.addEventListener("click", () => {
        step._order.picked.push(Number(btn.dataset.orderAdd));
        drawOrder();
      });
    });
    pickedBox.querySelectorAll("[data-order-remove]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.orderRemove);
        step._order.picked = step._order.picked.filter((i) => i !== idx);
        drawOrder();
      });
    });
    const checkBtn = box.querySelector("#today-check-btn");
    if (checkBtn) checkBtn.disabled = step._order.picked.length < chunks.length;
  };
  drawOrder();

  box.querySelector("#today-clear-order")?.addEventListener("click", () => {
    step._order.picked = [];
    drawOrder();
  });
  box.querySelector("#today-check-btn")?.addEventListener("click", () => {
    const given = step._order.picked.map((i) => chunks[i] || "").join(" ");
    const expected = chunks.join(" ");
    const ok = normAnswer(given) === normAnswer(expected);
    submitExerciseAnswer(step, ok, today.usedHint, box.querySelector("#today-check-btn"));
  });
  if (focus) box.querySelector("#today-order-pool button")?.focus();
}

function renderGrammarStep(box, step, focus = false) {
  if (step._done) return renderDoneExerciseStep(box, step, focus);
  const item = step.item || {};
  const noteHtml = todayPendingNoteHtml();
  const choices = Array.isArray(item.choices) ? item.choices : [];
  const promptText = String(item.prompt || "").replace(/_{3,}/g, "_____");
  const choicesHtml = choices.length
    ? `<div class="today-choices-row" id="today-choices">${choices
        .map((c) => `<button type="button" class="btn-secondary btn-sm" data-choice="${escapeAttr(String(c))}">${escapeHtml(String(c))}</button>`)
        .join("")}</div>`
    : "";
  const inputHtml = choices.length
    ? ""
    : `<div class="today-input-row">
         <input type="text" id="today-answer-input" class="control-input" placeholder="Впиши відповідь..." autocomplete="off" />
         <button type="button" class="btn-primary" id="today-check-btn">Перевірити</button>
       </div>`;
  box.innerHTML = `
    <div class="today-step-card">
      ${noteHtml}
      ${todayMetaHtml(step)}
      <p class="today-sentence-de" lang="de">${escapeHtml(promptText)}</p>
      ${item.uk ? `<p class="today-sentence-uk">🇺🇦 ${escapeHtml(item.uk)}</p>` : ""}
      ${choicesHtml}
      ${inputHtml}
      <div class="panel-hint hidden" id="today-hint-text"></div>
      <div class="today-actions-row">
        <button type="button" class="btn-secondary btn-sm" id="today-hint-btn">💡 Перша літера</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  bindTodayHint(box, step, item, promptText);
  const input = box.querySelector("#today-answer-input");
  if (input && today.draft) input.value = today.draft;
  attachTodayUmlaut(input);
  input?.addEventListener("input", () => {
    today.draft = input.value;
  });
  const checkValue = (val, btn) => {
    if (!String(val || "").trim()) {
      showTodayStatus("Впиши відповідь або обери варіант.");
      return;
    }
    const ok = isAnswerCorrect(val, item.answer || "");
    submitExerciseAnswer(step, ok, today.usedHint, btn);
  };
  box.querySelector("#today-check-btn")?.addEventListener("click", (e) => {
    checkValue(input?.value || "", e.currentTarget);
  });
  input?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      checkValue(input.value, box.querySelector("#today-check-btn"));
    }
  });
  box.querySelectorAll("[data-choice]").forEach((btn) => {
    btn.addEventListener("click", () => checkValue(btn.dataset.choice || "", btn));
  });
  if (focus) {
    (input || box.querySelector("[data-choice]") || box.querySelector("#today-hint-btn"))?.focus();
  }
}

function renderSkeletonStep(box, step, focus = false) {
  const item = step.item || {};
  const draftText = today.draft || "";
  box.innerHTML = `
    <div class="today-step-card">
      ${todayPendingNoteHtml()}
      ${todayMetaHtml(step)}
      <p class="today-sentence-uk">🇺🇦 ${escapeHtml(item.uk || "")}</p>
      <div class="wb-skeleton-box">
        <span class="panel-hint">Словниковий кістяк (постав у правильні форми й порядок):</span>
        <div class="wb-skeleton-words">${escapeHtml(item.skeleton_hint || "")}</div>
      </div>
      <div class="form-row">
        <textarea id="today-sk-draft" class="control-textarea" rows="2" placeholder="Напиши або скажи вголос німецьке речення...">${escapeHtml(draftText)}</textarea>
        <div id="today-sk-mic-status" class="panel-hint hidden" style="margin-top:4px;"></div>
      </div>
      <div class="today-actions-row">
        <button type="button" class="btn-secondary btn-sm" id="today-sk-mic">🎤 Сказати вголос (DE)</button>
        <button type="button" class="btn-primary" id="today-sk-check">Перевірити</button>
        <button type="button" class="btn-secondary btn-sm" id="today-sk-show">👁 Показати еталон (помилка)</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  const draftEl = box.querySelector("#today-sk-draft");
  draftEl?.addEventListener("input", () => {
    today.draft = draftEl.value;
  });
  box.querySelector("#today-sk-mic")?.addEventListener("click", (e) => {
    const btn = e.currentTarget;
    startTodayRecognition((text) => {
      today.draft = text;
      if (draftEl) draftEl.value = text;
      showTodayStatus(`🎤 Розпізнано: «${text}»`);
    }, btn);
  });
  box.querySelector("#today-sk-check")?.addEventListener("click", (e) => {
    const val = draftEl?.value || "";
    if (!String(val).trim()) {
      showTodayStatus("Напиши або скажи німецьке речення.");
      return;
    }
    const cmp = compareGermanDraft(val, item.full_de || "");
    step._skeletonDiff = cmp;
    submitExerciseAnswer(step, cmp.exact, today.usedHint, e.currentTarget);
  });
  box.querySelector("#today-sk-show")?.addEventListener("click", (e) => {
    step._skeletonDiff = null;
    submitExerciseAnswer(step, false, today.usedHint, e.currentTarget, { revealed: true });
  });
  if (focus) draftEl?.focus();
}

function renderAudioZoomStep(box, step, focus = false) {
  const item = step.item || {};
  const z = Math.max(0, Math.min(3, Number(step._zoomStep || 0)));
  const sentence = {
    de: item.full_de || "",
    audio_de_normal: item.audio_de_normal || "",
    audio_de_slow: item.audio_de_slow || "",
  };
  const notes = Array.isArray(item.notes) ? item.notes : [];
  const badge = ["Крок 0 · Слухай 1.0x", "Крок 1 · Слухай 0.8x", "Крок 2 · Німецький текст", "Крок 3 · Переклад і розбір"][z];
  box.innerHTML = `
    <div class="today-step-card">
      ${todayPendingNoteHtml()}
      ${todayMetaHtml(step)}
      <div class="panel-step-badge">${badge}</div>
      <div class="today-actions-row" style="margin-top:10px;">
        <button type="button" class="btn-primary btn-sm" id="today-az-normal">🔊 Слухати 1.0x</button>
        <button type="button" class="btn-secondary btn-sm" id="today-az-slow">🐢 Повільніше 0.8x</button>
        ${z < 2 ? `<button type="button" class="btn-secondary btn-sm" id="today-az-text">📖 Показати текст</button>` : ""}
        ${z < 3 ? `<button type="button" class="btn-secondary btn-sm" id="today-az-uk">🇺🇦 Переклад і розбір</button>` : ""}
      </div>
      ${
        z >= 2
          ? `<p class="today-sentence-de" lang="de">${escapeHtml(item.full_de || "")}</p>`
          : `<p class="panel-hint">Слухай уважно, не підглядаючи в текст.</p>`
      }
      ${
        z >= 3
          ? `<p class="today-sentence-uk">🇺🇦 ${escapeHtml(item.uk || "")}</p>
             ${notes.length ? `<ul class="complexity-list">${notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul>` : ""}`
          : ""
      }
      <div class="today-actions-row" style="margin-top:10px;">
        <button type="button" class="btn-primary" id="today-az-ok">✅ Усе зрозумів на слух</button>
        <button type="button" class="btn-secondary" id="today-az-fail">❌ Не розібрав</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  const play = (kind) => {
    stopTodaySpeech();
    playSentenceAudio(sentence, kind);
  };
  box.querySelector("#today-az-normal")?.addEventListener("click", () => play("de_normal"));
  box.querySelector("#today-az-slow")?.addEventListener("click", () => {
    if (z < 1) {
      step._zoomStep = 1;
      renderAudioZoomStep(box, step, false);
    }
    play("de_slow");
  });
  box.querySelector("#today-az-text")?.addEventListener("click", () => {
    today.usedHint = true;
    step._zoomStep = Math.max(z, 2);
    renderAudioZoomStep(box, step, true);
  });
  box.querySelector("#today-az-uk")?.addEventListener("click", () => {
    today.usedHint = true;
    step._zoomStep = 3;
    renderAudioZoomStep(box, step, true);
  });
  box.querySelector("#today-az-ok")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, true, today.usedHint, e.currentTarget);
  });
  box.querySelector("#today-az-fail")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, false, today.usedHint, e.currentTarget);
  });
  if (focus) box.querySelector("#today-az-normal")?.focus();
}

function renderVanishingStep(box, step, focus = false) {
  const item = step.item || {};
  const v = Math.max(0, Math.min(3, Number(step._vanStep || 0)));
  const sentence = {
    de: item.step1_full || "",
    audio_de_normal: item.audio_de_normal || "",
    audio_de_slow: "",
  };
  const labels = [
    "Крок 1/4 · Повне речення",
    "Крок 2/4 · Без дієслівної рамки",
    "Крок 3/4 · Якорі",
    "Крок 4/4 · Відтвори по пам'яті",
  ];
  const main = v === 0 ? item.step1_full : v === 1 ? item.step2_no_frame : v === 2 ? item.step3_anchors : item.uk;
  const showRef = Boolean(step._vanRevealed);
  box.innerHTML = `
    <div class="today-step-card">
      ${todayPendingNoteHtml()}
      ${todayMetaHtml(step)}
      <div class="panel-step-badge">${labels[v]}</div>
      <p class="${v === 3 ? "today-sentence-uk" : "today-sentence-de"}" ${v < 3 ? 'lang="de"' : ""} style="margin-top:8px;">${v === 3 ? "🇺🇦 " : ""}${escapeHtml(main || "")}</p>
      ${v === 3 && showRef ? `<p class="today-sentence-de" lang="de">${escapeHtml(item.step1_full || "")}</p>` : ""}
      <div class="today-actions-row" style="margin-top:10px;">
        <button type="button" class="btn-secondary btn-sm" id="today-van-audio">🔊 Прослухати</button>
        ${
          v < 3
            ? `<button type="button" class="btn-primary" id="today-van-next">Далі: сховати більше слів →</button>`
            : `<button type="button" class="btn-secondary btn-sm" id="today-van-ref">👁 Показати еталон</button>`
        }
      </div>
      ${
        v === 3
          ? `<div class="today-actions-row" style="margin-top:8px;">
               <button type="button" class="btn-primary" id="today-van-ok">✅ Відтворив чисто</button>
               <button type="button" class="btn-secondary" id="today-van-fail">❌ Повторити ще</button>
             </div>`
          : ""
      }
      <div id="today-step-feedback"></div>
    </div>`;
  box.querySelector("#today-van-audio")?.addEventListener("click", () => {
    stopTodaySpeech();
    playSentenceAudio(sentence, "de_normal");
  });
  box.querySelector("#today-van-next")?.addEventListener("click", () => {
    step._vanStep = Math.min(3, v + 1);
    renderVanishingStep(box, step, true);
  });
  box.querySelector("#today-van-ref")?.addEventListener("click", () => {
    today.usedHint = true;
    step._vanRevealed = true;
    renderVanishingStep(box, step, true);
  });
  box.querySelector("#today-van-ok")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, true, today.usedHint, e.currentTarget);
  });
  box.querySelector("#today-van-fail")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, false, today.usedHint, e.currentTarget);
  });
  if (focus) box.querySelector("#today-van-next, #today-van-ok, #today-van-audio")?.focus();
}

function renderContextRemixStep(box, step, focus = false) {
  const item = step.item || {};
  box.innerHTML = `
    <div class="today-step-card">
      ${todayPendingNoteHtml()}
      ${todayMetaHtml(step)}
      <div class="wb-skeleton-box">
        <div class="panel-hint">Вихідне речення:</div>
        <div style="font-size:18px; font-weight:700;" lang="de">${escapeHtml(item.base_de || "")}</div>
        <div class="sentence-uk">${escapeHtml(item.base_uk || "")}</div>
      </div>
      <div class="wb-remix-task">🔄 Завдання: <strong>${escapeHtml(item.task || "")}</strong></div>
      <div class="wb-prompt-sentence" id="today-rmx-line" lang="de"></div>
      <div class="today-actions-row">
        <button type="button" class="btn-primary" id="today-rmx-check">Перевірити</button>
        <button type="button" class="btn-secondary btn-sm" id="today-rmx-show">👁 Показати відповідь (помилка)</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  const line = box.querySelector("#today-rmx-line");
  const inputs = [];
  let lastFocused = null;
  const tokens = Array.isArray(item.template_tokens) ? item.template_tokens : [];
  const answers = Array.isArray(item.answers) ? item.answers : [];
  let ansIdx = 0;
  const checkBtn = box.querySelector("#today-rmx-check");
  const submitRemix = () => {
    const allOk =
      inputs.length > 0 &&
      inputs.every((inp) => normAnswer(inp.value) === normAnswer(inp.dataset.expected));
    submitExerciseAnswer(step, allOk, today.usedHint, checkBtn);
  };
  tokens.forEach((tok) => {
    const t = String(tok);
    if (t.startsWith("___")) {
      const inp = document.createElement("input");
      inp.type = "text";
      inp.className = "wb-inline-input";
      inp.placeholder = "...";
      inp.autocomplete = "off";
      inp.dataset.expected = answers[ansIdx++] || "";
      inp.style.width = `${Math.max(8, String(inp.dataset.expected || "").length + 2)}ch`;
      inp.addEventListener("focus", () => { lastFocused = inp; });
      inp.addEventListener("click", () => { lastFocused = inp; });
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          submitRemix();
        }
      });
      inputs.push(inp);
      line.appendChild(inp);
      const punct = t.slice(3);
      if (punct) line.appendChild(document.createTextNode(punct));
      line.appendChild(document.createTextNode(" "));
    } else {
      line.appendChild(document.createTextNode(`${t} `));
    }
  });
  lastFocused = inputs[0] || null;
  if (inputs.length && window.DuApp.createUmlautBar) {
    line.insertAdjacentElement("afterend", window.DuApp.createUmlautBar(() => lastFocused || inputs[0]));
  }
  checkBtn?.addEventListener("click", submitRemix);
  box.querySelector("#today-rmx-show")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, false, today.usedHint, e.currentTarget, { revealed: true });
  });
  if (focus) inputs[0]?.focus();
}

function renderMinimalPairsStep(box, step, focus = false) {
  const item = step.item || {};
  box.innerHTML = `
    <div class="today-step-card">
      ${todayPendingNoteHtml()}
      ${todayMetaHtml(step)}
      <h3 style="margin-top:4px;">${escapeHtml(item.title || "Речення-близнюки")}</h3>
      <div class="builder-columns" id="today-mp-grid" style="margin-top:8px;">
        <div class="wb-pair-card" id="today-mp-a"></div>
        <div class="wb-pair-card" id="today-mp-b"></div>
      </div>
      <div class="today-actions-row">
        <button type="button" class="btn-primary" id="today-mp-check">Перевірити</button>
        <button type="button" class="btn-secondary btn-sm" id="today-mp-show">👁 Показати відповідь (помилка)</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  const allInputs = [];
  let lastFocused = null;
  const checkBtn = box.querySelector("#today-mp-check");
  const submitPairs = () => {
    const allOk =
      allInputs.length > 0 &&
      allInputs.every((inp) => normAnswer(inp.value) === normAnswer(inp.dataset.expected));
    submitExerciseAnswer(step, allOk, today.usedHint, checkBtn);
  };
  const buildPair = (mountId, label, sObj) => {
    const mount = box.querySelector(mountId);
    if (!mount) return;
    const badge = document.createElement("div");
    badge.className = "panel-step-badge";
    badge.textContent = label;
    mount.appendChild(badge);
    const line = document.createElement("div");
    line.className = "wb-prompt-sentence";
    line.lang = "de";
    const answers = Array.isArray(sObj?.answers) ? sObj.answers : [];
    const chunks = String(sObj?.template || sObj?.full_de || "").split("___");
    chunks.forEach((ch, idx) => {
      line.appendChild(document.createTextNode(ch));
      if (idx < answers.length) {
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "wb-inline-input";
        inp.placeholder = "...";
        inp.autocomplete = "off";
        inp.dataset.expected = answers[idx] || "";
        inp.style.width = `${Math.max(8, String(inp.dataset.expected || "").length + 2)}ch`;
        inp.addEventListener("focus", () => { lastFocused = inp; });
        inp.addEventListener("click", () => { lastFocused = inp; });
        inp.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            submitPairs();
          }
        });
        allInputs.push(inp);
        line.appendChild(inp);
      }
    });
    mount.appendChild(line);
    const uk = document.createElement("div");
    uk.className = "sentence-uk";
    uk.textContent = sObj?.uk || "";
    mount.appendChild(uk);
  };
  buildPair("#today-mp-a", "Ситуація А", item.sent_a);
  buildPair("#today-mp-b", "Ситуація Б", item.sent_b);
  lastFocused = allInputs[0] || null;
  const grid = box.querySelector("#today-mp-grid");
  if (grid && allInputs.length && window.DuApp.createUmlautBar) {
    grid.insertAdjacentElement("afterend", window.DuApp.createUmlautBar(() => lastFocused || allInputs[0]));
  }
  checkBtn?.addEventListener("click", submitPairs);
  box.querySelector("#today-mp-show")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, false, today.usedHint, e.currentTarget, { revealed: true });
  });
  if (focus) allInputs[0]?.focus();
}

function renderSynonymNuanceStep(box, step, focus = false) {
  const item = step.item || {};
  box.innerHTML = `
    <div class="today-step-card">
      ${todayPendingNoteHtml()}
      ${todayMetaHtml(step)}
      <div class="wb-prompt-sentence" id="today-syn-line" lang="de"></div>
      <div class="sentence-uk">${escapeHtml(item.uk || "")} <span class="vdb-form-chip">${escapeHtml(item.cluster_title || "")}</span></div>
      ${item.context_hint ? `<div class="panel-hint" style="margin-top:4px;">💡 Контекст: ${escapeHtml(item.context_hint)}</div>` : ""}
      <div class="wb-choices-row" id="today-syn-choices"></div>
      <div class="today-actions-row">
        <button type="button" class="btn-primary" id="today-syn-check">Перевірити</button>
        <button type="button" class="btn-secondary btn-sm" id="today-syn-show">👁 Показати відповідь (помилка)</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  const line = box.querySelector("#today-syn-line");
  const parts = String(item.prompt_de || "").split(/\[\s*___\s*\]|___/);
  line.appendChild(document.createTextNode(parts[0] || ""));
  const inp = document.createElement("input");
  inp.type = "text";
  inp.className = "wb-inline-input";
  inp.placeholder = "...";
  inp.autocomplete = "off";
  inp.style.width = `${Math.max(8, String(item.answer || "").length + 2)}ch`;
  line.appendChild(inp);
  line.appendChild(document.createTextNode(parts.slice(1).join("___") || ""));
  const choicesWrap = box.querySelector("#today-syn-choices");
  const checkBtn = box.querySelector("#today-syn-check");
  const submitSyn = () => {
    if (!inp.value.trim()) {
      showTodayStatus("Впиши синонім або обери варіант.");
      return;
    }
    const ok = normAnswer(inp.value) === normAnswer(item.answer || "");
    submitExerciseAnswer(step, ok, today.usedHint, checkBtn);
  };
  if (window.DuApp.createUmlautBar && choicesWrap) {
    choicesWrap.insertAdjacentElement("beforebegin", window.DuApp.createUmlautBar(inp));
  }
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      submitSyn();
    }
  });
  const options = Array.isArray(item.options) ? item.options : [];
  const shuffled = window.DuApp.deterministicShuffle
    ? window.DuApp.deterministicShuffle(options, item.id || item.prompt_de || "")
    : options;
  shuffled.forEach((opt) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "wb-choice-chip";
    btn.textContent = String(opt);
    btn.addEventListener("click", () => {
      inp.value = String(opt);
      inp.focus();
    });
    choicesWrap.appendChild(btn);
  });
  checkBtn?.addEventListener("click", submitSyn);
  box.querySelector("#today-syn-show")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, false, today.usedHint, e.currentTarget, { revealed: true });
  });
  if (focus) inp.focus();
}

function renderGenericExerciseStep(box, step, focus = false) {
  const item = step.item || {};
  const prompt =
    item.prompt ||
    item.prompt_de ||
    item.de_template ||
    item.de ||
    item.base_de ||
    item.full_de ||
    item.uk ||
    item.snippet ||
    "";
  const answer = item.answer || item.target_de || item.full_de || "";
  box.innerHTML = `
    <div class="today-step-card">
      ${todayPendingNoteHtml()}
      ${todayMetaHtml(step)}
      ${
        prompt
          ? `<p class="today-sentence-de" lang="de">${escapeHtml(String(prompt).replace(/_{3,}/g, "_____"))}</p>`
          : `<p class="panel-hint">Формат «${escapeHtml(step.label || step.exercise_label || "вправа")}».</p>`
      }
      ${item.uk ? `<p class="today-sentence-uk">🇺🇦 ${escapeHtml(item.uk)}</p>` : ""}
      <div class="panel-hint hidden" id="today-hint-text"></div>
      <div class="today-actions-row">
        <button type="button" class="btn-primary" id="today-self-ok">✅ Я відповів правильно</button>
        <button type="button" class="btn-secondary" id="today-generic-reveal">👁 Показати відповідь (зарахується як помилка)</button>
        <button type="button" class="btn-secondary btn-sm" id="today-hint-btn">💡 Підказка</button>
      </div>
      <div id="today-step-feedback"></div>
    </div>`;
  const customHint = answer ? `Перша літера відповіді: ${String(answer).trim().charAt(0)}…` : "";
  bindTodayHint(box, step, item, prompt || answer, customHint);
  box.querySelector("#today-self-ok")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, true, today.usedHint, e.currentTarget);
  });
  box.querySelector("#today-generic-reveal")?.addEventListener("click", (e) => {
    submitExerciseAnswer(step, false, today.usedHint, e.currentTarget, { revealed: true });
  });
  if (focus) box.querySelector("#today-self-ok")?.focus();
}

async function submitExerciseAnswer(step, isCorrect, usedHint, button, opts = {}) {
  if (today.saving) return;
  today.saving = true;
  const request = today.request;
  if (button) button.disabled = true;
  stopTodaySpeech();
  const item = step.item || {};
  const revealed = Boolean(opts?.revealed);
  const cleanOk = Boolean(isCorrect) && !revealed;
  const payload = {
    exercise_type:
      step.kind === "grammar" ? `grammar:${step.module_slug}:${step.sub_slug}` : step.exercise_key || "exercise",
    is_correct: cleanOk,
    module_slug: step.kind === "grammar" ? step.module_slug || "" : "",
    word_lemma: step.word_lemma || item.headword || item.answer_headword || item.word_lemma || "",
    grammar_tag:
      step.kind === "grammar"
        ? step.sub_title || step.grammar_tag || ""
        : step.grammar_tag || item.grammar_tag || "",
    item_key: step.item_key || item.item_key || "",
    revealed,
    log_error: true,
    same_screen_retry: false,
    used_hint: Boolean(usedHint),
  };
  try {
    const res = await fetch("/api/exercises/attempt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (request !== today.request) return;
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    today.saving = false;
    finishExerciseStep(step, cleanOk, usedHint, data.item_state || {}, revealed);
    refreshReviewBadge();
  } catch (err) {
    if (request !== today.request) return;
    today.saving = false;
    if (button) button.disabled = false;
    const fb = document.getElementById("today-step-feedback");
    if (fb) {
      fb.innerHTML = `<div class="today-feedback err">⚠️ Не вдалося зберегти відповідь: ${escapeHtml(err.message || "помилка")}. Спробуй ще раз.</div>`;
    }
  }
}

function finishExerciseStep(step, ok, usedHint, itemState, revealed = false) {
  step._done = true;
  step._rawOk = Boolean(ok);
  step._usedHint = Boolean(usedHint);
  step._revealed = Boolean(revealed);
  step._result = itemState || {};
  step._advanced =
    Number(itemState?.word_mastery_stage || 0) > Number(step.mastery_stage || 0);
  if (usedHint) today.stats.hints++;
  if (!ok) today.stats.wrong++;
  if (!ok || usedHint || revealed) {
    step._tailAdded = addTailStep(step, step.exercise_label || "Вправа");
  }
  renderTodayStep(true);
}

function renderDoneExerciseStep(box, step, focus = false) {
  const item = step.item || {};
  const rawOk = Boolean(step._rawOk);
  const usedHint = Boolean(step._usedHint);
  const revealed = Boolean(step._revealed);
  const okClean = rawOk && !usedHint && !revealed;
  const cls = okClean ? "ok" : usedHint ? "warn" : "err";
  let title;
  if (okClean) title = "✅ Правильно!";
  else if (revealed) title = "👁 Еталон показано — зараховано як помилку";
  else if (usedHint) title = "🟡 Відповідь із підказкою — не зараховано, повторимо в кінці сесії";
  else title = step.isTail ? "❌ Помилка — повторимо ще раз наступного разу" : "❌ Помилка — повторимо в кінці сесії";
  const expected = item.answer || item.target_de || "";
  const fullDe =
    item.full_de ||
    item.target_de ||
    item.step1_full ||
    (item.sent_a && item.sent_b ? `${item.sent_a.full_de || ""} / ${item.sent_b.full_de || ""}` : "") ||
    (item.de_template ? String(item.de_template).replace(/___/g, item.answer || "") : "");
  const note = item.note || (Array.isArray(item.notes) ? item.notes.slice(0, 2).join(" ") : "");
  const nextLabel = step._result?.next_review_label || "";
  const skDiff = step._skeletonDiff;
  const skDiffHtml =
    skDiff && skDiff.hasDraft && !skDiff.exact && !revealed
      ? `<div style="margin-top:6px;">Твій варіант: ${skDiff.diffsHtml}</div>` +
        (skDiff.mismatchWords?.length
          ? `<div style="margin-top:4px; font-size:13px;">Розбіжності: ${escapeHtml(skDiff.mismatchWords.join("; "))}</div>`
          : "")
      : "";
  box.innerHTML = `
    <div class="today-step-card">
      ${todayMetaHtml(step)}
      <div class="today-feedback ${cls}">
        <strong>${escapeHtml(title)}</strong>
        ${skDiffHtml}
        ${expected ? `<div style="margin-top:6px;">Відповідь: <strong>${escapeHtml(expected)}</strong></div>` : ""}
        ${
          fullDe
            ? `<div style="margin-top:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                 <button type="button" class="btn-secondary btn-sm" id="today-done-audio">🔊 Прослухати</button>
                 <span lang="de"><strong>${escapeHtml(fullDe)}</strong></span>
               </div>`
            : ""
        }
        ${note ? `<div style="margin-top:6px;">💡 ${escapeHtml(note)}</div>` : ""}
        ${item.uk ? `<div style="margin-top:4px;">🇺🇦 ${escapeHtml(item.uk)}</div>` : ""}
      </div>
      ${nextLabel ? `<div class="today-feedback ok"><strong>✅ ${escapeHtml(nextLabel)}</strong></div>` : ""}
      <div class="today-actions-row">
        <button type="button" class="btn-primary" id="today-continue-btn">${step.isTail && !okClean ? "⏭ Відкласти на завтра" : "Далі →"}</button>
      </div>
    </div>`;
  box.querySelector("#today-continue-btn")?.addEventListener("click", () => continueToday());
  box.querySelector("#today-done-audio")?.addEventListener("click", () => {
    if (item.audio_de_normal) window.DuApp.playUrlOrTts(item.audio_de_normal, fullDe, "de", false);
    else if (fullDe) window.DuApp.playSingleTTS(fullDe, "de", false, false);
  });
  if (focus) box.querySelector("#today-continue-btn")?.focus();
  if (okClean && fullDe && window.DuApp.isAutoSpeakEnabled?.()) {
    if (item.audio_de_normal) window.DuApp.playUrlOrTts(item.audio_de_normal, fullDe, "de", false);
    else window.DuApp.playSingleTTS(fullDe, "de", false, false);
  }
}

function continueToday() {
  const step = today.current;
  if (step && !step._counted) {
    step._counted = true;
    today.stats.done++;
    if (step._advanced) today.stats.advanced++;
  }
  today.index++;
  today.current = null;
  today.showAnswer = false;
  today.usedHint = false;
  today.hintShown = false;
  today.draft = "";
  stopTodaySpeech();
  stopCurrentAudio();
  hidePopupImmediate();
  renderTodayStep(true);
}

async function renderTodayFinal() {
  const box = document.getElementById("today-step");
  if (!box) return;
  const request = today.request;
  showTodayStatus("");
  box.innerHTML = `<div class="today-step-card"><p class="panel-hint">⏳ Підбиваємо підсумок…</p></div>`;
  let payload = null;
  try {
    const res = await fetch("/api/today/counts", { cache: "no-store" });
    if (res.ok) payload = await res.json();
  } catch (_) {}
  if (request !== today.request) return;
  const forecast = payload?.forecast || today.session?.forecast || {};
  const stats = today.stats;
  const summaryParts = [`Опрацьовано: ${stats.done} завдань`];
  if (stats.advanced > 0) summaryParts.push(`підвищено крок для ${stats.advanced} слів`);
  if (stats.again > 0) summaryParts.push(`«Не згадав»: ${stats.again}`);
  if (stats.wrong > 0) summaryParts.push(`помилок: ${stats.wrong}`);
  if (stats.hints > 0) summaryParts.push(`з підказкою: ${stats.hints}`);
  const days = (forecast.days || []).filter((d) => Number(d.count || 0) > 0);
  const pills = days
    .map((d) => `<span class="today-forecast-pill">${escapeHtml(d.label)} — ${Number(d.count || 0)}</span>`)
    .join("");
  const forecastLine = `Наступні повтори: завтра — ${forecast.tomorrow ?? 0}, через 2 дні — ${forecast.in_2_days ?? 0}, цього тижня — ${forecast.this_week ?? 0}.`;
  box.innerHTML = `
    <div class="today-step-card today-final">
      <h3>🎉 На сьогодні все!</h3>
      <p>${escapeHtml(summaryParts.join(" · "))}.</p>
      <div class="today-feedback ok">
        <strong>📅 ${escapeHtml(forecastLine)}</strong>
        ${pills ? `<div class="today-forecast-list" style="margin-top:8px;">${pills}</div>` : ""}
      </div>
      <div class="today-actions-row">
        <button type="button" class="btn-primary" id="today-extra-5">➕ Потренуватися ще (+5)</button>
        <button type="button" class="btn-secondary" id="today-podcast-btn">🎧 Увімкнути фоновий подкаст</button>
        <button type="button" class="btn-secondary" id="today-restart-btn">🔄 Нова порція</button>
      </div>
      <div id="today-final-feedback"></div>
    </div>`;
  box.querySelector("#today-extra-5")?.addEventListener("click", () => loadExtraToday(5));
  box.querySelector("#today-podcast-btn")?.addEventListener("click", () => {
    togglePodcastPlayback();
    const fb = document.getElementById("today-final-feedback");
    if (fb) {
      fb.innerHTML = `<div class="today-feedback ok">${state.isPlayingPodcast ? "🎧 Фоновий подкаст запущено." : "⏸ Подкаст на паузі."}</div>`;
    }
  });
  box.querySelector("#today-restart-btn")?.addEventListener("click", () => loadToday(true));
  refreshReviewBadge();
  const title = document.getElementById("today-title");
  if (title) title.focus();
}

function escapeAttr(str) {
  return escapeHtml(str).replace(/'/g, "&#39;");
}

// Спільний інтерфейс для підмодулів Комбайна
window.DuApp.playSingleTTS = (text, lang = "de", slow = false, cleanLemma = false) =>
  playSingleTTS(text, lang, slow, cleanLemma, false);
window.DuApp.playUrlOrTts = async function (url, fallbackText, lang = "de", slow = false) {
  if (state.isPlayingPodcast) stopPodcastPlayback();
  if (url) {
    await playAudioUrl(url, fallbackText, lang === "de" ? "de-DE" : "uk-UA", slow);
  } else {
    await playSingleTTS(fallbackText, lang, slow, false, false);
  }
};
window.DuApp.renderInteractiveSentence = renderInteractiveSentence;
window.DuApp.reloadCards = loadCards;
window.DuApp.jumpToTarget = jumpToTarget;
window.DuApp.refreshReviewBadge = refreshReviewBadge;
window.DuApp.activateTab = activateTab;
