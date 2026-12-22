// Стан додатку
const state = {
  cards: [],
  categories: [],
  uiTheme: localStorage.getItem("du_ui_theme") || "v2", // "v1" | "v2" | "v3"
  focusedCardIndex: 0,
  activeTab: "all",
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

const review = { current: null, request: 0, saving: false };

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
  refreshReviewBadge();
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
        document.getElementById("review-title").focus();
        loadReview();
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

function bindReviewEvents() {
  document.getElementById("review-mode").addEventListener("change", () => {
    stopCurrentAudio();
    hidePopupImmediate();
    showReviewPrompt();
  });
  document.getElementById("review-refresh").addEventListener("click", () => loadReview(true));
  document.getElementById("review-audio").addEventListener("click", () => {
    if (review.current) playSentenceAudio(review.current.sentence);
  });
  document.getElementById("review-audio-slow").addEventListener("click", () => {
    if (review.current) playSentenceAudio(review.current.sentence, "de_slow");
  });
  document.getElementById("review-reveal").addEventListener("click", () => {
    if (!review.current) return;
    document.getElementById("review-prompt").classList.add("hidden");
    document.getElementById("review-listen").classList.add("hidden");
    document.getElementById("review-reveal").classList.add("hidden");
    const block = createSentenceBlock(null, review.current.sentence);
    block.id = "review-result-sentence";
    block.querySelector(".sentence-de").lang = "de";
    block.querySelector("details").open = true;
    document.getElementById("review-answer").replaceChildren(block);
    document.getElementById("review-ratings").classList.remove("hidden");
    const answer = block.querySelector(".sentence-uk");
    answer.tabIndex = -1;
    answer.focus();
  });
  document.querySelectorAll("#review-ratings button").forEach((button) => {
    button.addEventListener("click", () => submitReview(button.dataset.rating, button));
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
    review.request++;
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
    const res = await fetch("/api/progress/dashboard", { cache: "no-store" });
    if (!res.ok) return null;
    const dash = await res.json();
    if (reqId !== state.badgeReqId) return null;
    const badge = document.getElementById("count-review");
    if (badge) {
      const due = dash.review_due_count || 0;
      const z = dash.zashkvar_count || 0;
      if (due === 0 && z === 0) {
        badge.classList.add("hidden");
      } else {
        badge.classList.remove("hidden");
        badge.textContent = z > 0 ? `${due} · 🔴${z}` : String(due);
      }
    }
    return dash;
  } catch (_) {
    return null;
  }
}

function renderProgressDashboard(dash) {
  const box = document.getElementById("review-dashboard");
  if (!box || !dash) return;
  const firstZ = (dash.zashkvars || [])[0] || null;

  const zListHtml = (dash.zashkvars || []).length
    ? `
      <div style="margin-top:12px;">
        <div class="wb-header-bar">
          <strong>🔴 Зашквари — почни саме з них (відповів правильно → зашквар закривається):</strong>
          ${firstZ ? `<button type="button" class="btn-primary btn-sm" id="dash-start-zashkvar">🎯 Почати із зашквару →</button>` : ""}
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
              <button type="button" class="btn-secondary btn-sm" data-z-idx="${i}">Перездати →</button>
            </div>`
            )
            .join("")}
        </div>
      </div>`
    : `<p class="panel-hint" style="margin-top:8px;">🎉 Активних зашкварів немає! Усі проблемні завдання закрито.</p>`;

  const wordRowsHtml = (dash.word_mastery || [])
    .map((w, i) => {
      let badge = `<span class="item-status-badge">🌱 ${w.passed_items}/${w.total_items}</span>`;
      let actionBtn = "";
      if (w.stage === "mastered") {
        badge = `<span class="item-status-badge status-passed">✅ Засвоєно (${w.passed_items}/${w.total_items})</span>`;
      } else if (w.stage === "zashkvar" && w.first_fail) {
        badge = `<span class="item-status-badge status-failed">🔴 ${w.failed_items} зашкв. · ${w.passed_items}/${w.total_items}</span>`;
        actionBtn = `<button type="button" class="btn-secondary btn-sm" data-wm-fail="${i}">Перездати зашквар →</button>`;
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
        <div class="panel-step-badge">Мій прогрес · Слово засвоєне = усі його вправи пройдені без зашкварів</div>
      </div>
    </div>
    <div class="progress-kpi-grid">
      <div class="progress-kpi-tile">
        <span class="progress-kpi-label">🔁 Карток до повтору сьогодні</span>
        <span class="progress-kpi-value">${dash.review_due_count}</span>
      </div>
      <div class="progress-kpi-tile ${dash.zashkvar_count > 0 ? "kpi-alert" : ""}">
        <span class="progress-kpi-label">🔴 Зашкварів до перездачі</span>
        <span class="progress-kpi-value">${dash.zashkvar_count}</span>
      </div>
      <div class="progress-kpi-tile">
        <span class="progress-kpi-label">✅ Засвоєно слів (усі вправи)</span>
        <span class="progress-kpi-value">${dash.words_mastered_count} / ${dash.words_active_count}</span>
      </div>
      <div class="progress-kpi-tile">
        <span class="progress-kpi-label">📚 Граматика (пройдено)</span>
        <span class="progress-kpi-value">${dash.grammar_passed_items} / ${dash.grammar_total_items}</span>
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
}

function showReviewPrompt(focus = false) {
  const audioMode = document.getElementById("review-mode").value === "audio";
  const prompt = document.getElementById("review-prompt");
  const lvlBadge = document.getElementById("review-level-indicator");
  if (lvlBadge) {
    lvlBadge.textContent = review.current
      ? `${review.current.headword || ""} · Рівень ${review.current.sentence_index || 1}/${review.current.sentence_total || 3} (${review.current.sentence.level})`
      : "";
    lvlBadge.classList.toggle("hidden", !review.current);
  }
  const ni = review.current?.next_intervals || {};
  const againBtn = document.querySelector('#review-ratings button[data-rating="again"]');
  const hardBtn = document.querySelector('#review-ratings button[data-rating="hard"]');
  const goodBtn = document.querySelector('#review-ratings button[data-rating="good"]');
  if (againBtn) againBtn.textContent = ni.again ? `❌ Не згадав (${ni.again.label})` : "Не згадав";
  if (hardBtn) hardBtn.textContent = ni.hard ? `😅 Важко (${ni.hard.label})` : "Важко";
  if (goodBtn) goodBtn.textContent = ni.good ? `✅ Згадав (${ni.good.label})` : "Згадав";

  prompt.textContent = audioMode ? "" : review.current?.sentence.de || "";
  prompt.classList.toggle("hidden", audioMode);
  document.getElementById("review-exercise").classList.toggle("hidden", !review.current);
  document.getElementById("review-listen").classList.toggle("hidden", !audioMode);
  document.getElementById("review-answer").replaceChildren();
  document.getElementById("review-ratings").classList.add("hidden");
  document.getElementById("review-reveal").classList.remove("hidden");
  if (audioMode && review.current) {
    playSentenceAudio(review.current.sentence);
  }
  if (focus && review.current) {
    document.getElementById(audioMode ? "review-audio" : "review-reveal").focus();
  }
}

async function loadReview(focus = false) {
  const request = ++review.request;
  review.current = null;
  review.saving = false;
  document.getElementById("review-mode").disabled = false;
  document.querySelectorAll("#review-ratings button").forEach((button) => (button.disabled = false));
  const status = document.getElementById("review-status");
  const refresh = document.getElementById("review-refresh");
  refresh.classList.add("hidden");
  status.textContent = "Завантажуємо чергу…";
  showReviewPrompt();
  let latestDash = null;
  refreshReviewBadge().then((d) => {
    if (d) {
      latestDash = d;
      renderProgressDashboard(d);
    }
  });
  try {
    const response = await fetch("/api/review/queue", { cache: "no-store" });
    if (!response.ok) throw new Error("Не вдалося завантажити чергу.");
    const { queue } = await response.json();
    if (request !== review.request) return;
    review.current = queue[0] ?? null;
    const totalDueText =
      latestDash && latestDash.review_due_count > queue.length
        ? `показано перші ${queue.length} із ${latestDash.review_due_count}`
        : `${queue.length}`;
    status.textContent = review.current
      ? `У черзі залишилось: ${totalDueText}. Пригадайте зміст речення.`
      : "✅ Усі картки на сьогодні повторено!";
    showReviewPrompt(focus);
  } catch (_) {
    if (request !== review.request) return;
    status.textContent = "Не вдалося завантажити чергу.";
  }
  if (!review.current) {
    refresh.classList.remove("hidden");
    if (focus) refresh.focus();
  }
}

async function submitReview(rating, button) {
  if (!review.current || review.saving) return;
  const request = review.request;
  const mode = document.getElementById("review-mode");
  const buttons = document.querySelectorAll("#review-ratings button");
  const status = document.getElementById("review-status");
  review.saving = true;
  mode.disabled = true;
  buttons.forEach((control) => (control.disabled = true));
  stopCurrentAudio();
  hidePopupImmediate();
  try {
    const response = await fetch(`/api/review/${review.current.card_id}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rating }),
    });
    if (request !== review.request) return;
    if (response.ok || response.status === 409 || response.status === 404) {
      await loadReview(true);
      return;
    }
    throw new Error("Не вдалося зберегти оцінку.");
  } catch (_) {
    if (request !== review.request) return;
    status.textContent = "Не вдалося зберегти оцінку. Спробуйте ще раз.";
    review.saving = false;
    mode.disabled = false;
    buttons.forEach((control) => (control.disabled = false));
    button.focus();
  }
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
