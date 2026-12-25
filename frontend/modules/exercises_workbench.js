/* ==========================================================================
   МОДУЛЬ 1: КОМБАЙН КОНТЕКСТНИХ ВПРАВ (14 окремих підвкладок + Драбинка)
   ========================================================================== */
window.DuApp = window.DuApp || {};

(function () {
  const EXERCISE_TABS = [
    { key: "cloze_grammar", label: "1 · Cloze: Граматика", desc: "Впиши або обери правильний артикль, займенник або форму дієслова в реченні." },
    { key: "cloze_audio", label: "2 · Аудіо-Cloze", desc: "Прослухай речення і впиши на слух пропущену форму ключового слова." },
    { key: "cloze_collocation", label: "3 · Колокації", desc: "Стійкі пари іменник + дієслово (einen Fehler machen, Pech haben, Bescheid sagen...)." },
    { key: "triple_context", label: "4 · Вгадай за 3 реченнями", desc: "Усі 3 речення без перекладу з прихованим словом у різних формах — виведи слово з контексту!" },
    { key: "order_full", label: "5 · Конструктор Satzklammer", desc: "Збери німецьке речення з окремих слів (перше слово з малої літери, без підказок)." },
    { key: "order_clause", label: "6 · Хвіст після сполучника", desc: "Перша частина й сполучник (weil, damit, obwohl, dass, wenn) вже є — збери другу частину!" },
    { key: "vanishing", label: "7 · Розчинення речення", desc: "4 кроки запам'ятовування конструкції: Повне → Без рамки → Якорі → По пам'яті." },
    { key: "skeleton", label: "8 · Кістяк речення", desc: "Переклад з української за допомогою словникових початкових форм (усно або чернеткою)." },
    { key: "audio_zoom", label: "9 · Аудіо-зум", desc: "Розуміння на слух сходинками: 1.0x без тексту → 0.8x → Німецький текст → Переклад і розбір." },
    { key: "mini_dialogue", label: "10 · Міні-діалог ⭐", desc: "Жива реакція німецькою на німецьке питання співрозмовника за опорними словами (без УКР!)." },
    { key: "context_remix", label: "11 · Перебудова (Remix)", desc: "Зміни один параметр (множина, особа, час, Wo↔Wohin) і заповни слова, які зазнали змін." },
    { key: "minimal_pairs", label: "12 · Речення-близнюки", desc: "Два схожі речення поруч для розрізнення пар-пасток (liegen/legen, in die/in den, günstig/billig)." },
    { key: "story_pack", label: "13 · Мікро-історії тижня", desc: "Зв'язний сюжет із 8–10 слів разом: режим читання/прослуховування та сюжетні пропуски." },
    { key: "synonyms_nuance", label: "14 · Синоніми та відтінки", desc: "Обери точний синонім за контекстом (Ding / Sache / Gegenstand / Objekt, billig / günstig, schwer / schwierig...)." },
  ];

  const RATINGS_STORAGE_KEY = "du_exercise_ratings_v1";
  const AUTOSPEAK_STORAGE_KEY = "du_auto_speak_after_answer";
  const WB_POS_STORAGE_KEY = "du_wb_positions_v1";

  function loadWbPositions() {
    try {
      return JSON.parse(localStorage.getItem(WB_POS_STORAGE_KEY) || "{}") || {};
    } catch {
      return {};
    }
  }

  function saveWbPositions(map) {
    try {
      localStorage.setItem(WB_POS_STORAGE_KEY, JSON.stringify({
        idxByKey: map || {},
        activeKey: wb?.activeKey || "cloze_grammar",
      }));
    } catch (_) {}
  }

  const savedWbRaw = loadWbPositions();
  const savedIdxMap = savedWbRaw.idxByKey && typeof savedWbRaw.idxByKey === "object" ? savedWbRaw.idxByKey : savedWbRaw;
  const savedActiveKey = typeof savedWbRaw.activeKey === "string" && EXERCISE_TABS.some((t) => t.key === savedWbRaw.activeKey)
    ? savedWbRaw.activeKey
    : "cloze_grammar";

  function isAutoSpeakEnabled() {
    try {
      return localStorage.getItem(AUTOSPEAK_STORAGE_KEY) === "true";
    } catch {
      return false;
    }
  }

  function setAutoSpeakEnabled(val) {
    try {
      localStorage.setItem(AUTOSPEAK_STORAGE_KEY, val ? "true" : "false");
    } catch (_) {}
    ["wb-autospeak-check", "gl-autospeak-check"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.checked = Boolean(val);
    });
  }

  window.DuApp.isAutoSpeakEnabled = isAutoSpeakEnabled;

  function bindGermanMicButton(btn, targetTextarea, statusEl) {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      btn.addEventListener("click", () => {
        if (statusEl) {
          statusEl.textContent = "⚠️ Голосовий ввід підтримується у Chrome / Edge.";
          statusEl.classList.remove("hidden");
        }
      });
      return;
    }

    const SILENCE_TIMEOUT_MS = 4500;
    let recognition = null;
    let listening = false;
    let silenceTimer = null;
    const defaultLabel = btn.textContent;

    const clearSilenceTimer = () => {
      if (silenceTimer) {
        clearTimeout(silenceTimer);
        silenceTimer = null;
      }
    };

    const armSilenceTimer = () => {
      clearSilenceTimer();
      silenceTimer = setTimeout(() => {
        if (listening && recognition) {
          try { recognition.stop(); } catch (_) {}
        }
      }, SILENCE_TIMEOUT_MS);
    };

    btn.addEventListener("click", () => {
      if (listening && recognition) {
        clearSilenceTimer();
        try { recognition.stop(); } catch (_) {}
        return;
      }
      recognition = new SpeechRec();
      recognition.lang = "de-DE";
      recognition.interimResults = true;
      recognition.continuous = true;
      const baseText = targetTextarea.value.trim();
      let finalTranscript = "";
      listening = true;
      btn.textContent = "⏹ Слухаю німецьку... (натисни щоб зупинити)";
      btn.classList.add("btn-primary", "mic-listening");
      btn.classList.remove("btn-secondary");
      if (statusEl) {
        statusEl.textContent = "🎙 Говори німецькою (можна робити паузи до 4.5 сек, або зупини вручну)...";
        statusEl.classList.remove("hidden");
      }
      armSilenceTimer();

      recognition.onresult = (event) => {
        armSilenceTimer();
        let interim = "";
        let rebuiltFinal = "";
        for (let i = 0; i < event.results.length; i++) {
          const chunk = event.results[i][0].transcript;
          if (event.results[i].isFinal) {
            rebuiltFinal += (rebuiltFinal ? " " : "") + chunk.trim();
          } else {
            interim += chunk;
          }
        }
        finalTranscript = rebuiltFinal.trim();
        const combined = `${finalTranscript}${interim ? ` ${interim.trim()}` : ""}`.trim();
        targetTextarea.value = baseText && combined ? `${baseText} ${combined}` : (combined || baseText);
      };
      recognition.onspeechstart = () => armSilenceTimer();
      recognition.onerror = (event) => {
        if (event.error === "no-speech" && listening) return;
        clearSilenceTimer();
        if (statusEl) {
          statusEl.textContent =
            event.error === "not-allowed"
              ? "⚠️ Дозволь доступ до мікрофона в браузері (іконка замка біля адреси)."
              : `⚠️ Не вдалося розпізнати голос (${event.error}). Спробуй ще раз.`;
          statusEl.classList.remove("hidden");
        }
      };
      recognition.onend = () => {
        clearSilenceTimer();
        listening = false;
        btn.textContent = defaultLabel;
        btn.classList.remove("btn-primary", "mic-listening");
        btn.classList.add("btn-secondary");
        if (statusEl && targetTextarea.value.trim()) {
          statusEl.textContent = "🎙 Запис зупинено (це лише розпізнаний текст, ще не перевірка). Натисни «Перевірити й відкрити еталон».";
          statusEl.classList.remove("hidden");
        }
      };
      recognition.start();
    });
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
    if (!got.length) return { hasDraft: false, exact: false, diffsHtml: "", mismatchWords: [] };
    const exact =
      got.length === exp.length &&
      got.every((w, i) => w.toLowerCase() === exp[i].toLowerCase());
    if (exact) {
      return { hasDraft: true, exact: true, diffsHtml: esc(draftText.trim()), mismatchWords: [] };
    }
    const mismatchWords = [];
    const highlighted = got
      .map((w, i) => {
        const expW = exp[i];
        const ok = expW && w.toLowerCase() === expW.toLowerCase();
        if (!ok) {
          mismatchWords.push(expW ? `«${w}» замість «${expW}»` : `зайве «${w}»`);
          return `<span style="color:#b42318; text-decoration:line-through; font-weight:700;">${esc(w)}</span>`;
        }
        return `<span style="color:#166534;">${esc(w)}</span>`;
      })
      .join(" ");
    if (exp.length > got.length) {
      mismatchWords.push(`бракує: «${exp.slice(got.length).join(" ")}»`);
    }
    return { hasDraft: true, exact: false, diffsHtml: highlighted, mismatchWords };
  }

  function loadRatings() {
    try {
      return JSON.parse(localStorage.getItem(RATINGS_STORAGE_KEY) || "{}") || {};
    } catch {
      return {};
    }
  }

  function saveRating(key, val) {
    const map = loadRatings();
    if (map[key] === val) delete map[key];
    else map[key] = val;
    try {
      localStorage.setItem(RATINGS_STORAGE_KEY, JSON.stringify(map));
    } catch (_) {}
    renderSubtabs();
    // Оновлюємо лише кнопки оцінки й відкриту панель вердикту, НЕ стираючи набрану відповідь!
    const curRate = map[key] || "";
    const stage = document.getElementById("wb-stage");
    if (stage) {
      stage.querySelectorAll(".wb-td-btn[data-rate]").forEach((b) => {
        const r = b.dataset.rate;
        b.classList.toggle("active-like", r === "like" && curRate === "like");
        b.classList.toggle("active-meh", r === "meh" && curRate === "meh");
        b.classList.toggle("active-drop", r === "drop" && curRate === "drop");
      });
      if (stage.querySelector(".wb-verdict-box")) {
        toggleVerdictSummary(stage);
        toggleVerdictSummary(stage);
      }
    }
  }

  function ratingBadge(val) {
    if (val === "like") return " 👍";
    if (val === "meh") return " 🤷";
    if (val === "drop") return " 👎";
    return "";
  }

  const wb = {
    data: null,
    exerciseProgress: {},
    activeKey: savedActiveKey,
    idxByKey: savedIdxMap,
    ladder: false,
    smart: true,
    category: "all",
    vanishingStep: 0,
    zoomStep: 0,
    storyMode: "read", // "read" | "cloze"
    orderPicked: [],
    loadReqId: 0,
    canAdvanceOnEnter: false,
  };

  function statusBadgeHtml(prog) {
    const st = prog?.status || "new";
    if (st === "failed") return `<span class="item-status-badge status-failed">🔴 Помилка — повторити</span>`;
    if (st === "hinted") return `<span class="item-status-badge status-due">🟡 З підказкою — повторити</span>`;
    if (st === "passed") return `<span class="item-status-badge status-passed">✅ Пройдено</span>`;
    if (st === "due") return `<span class="item-status-badge status-due">⏰ Час повторити</span>`;
    return `<span class="item-status-badge">🆕 Нове</span>`;
  }

  function updateLocalItemProgress(item, exKey, isOk, revealed = false, serverState = null) {
    if (!item) return;
    const prevStatus = item.progress?.status || "new";
    const fallbackStatus = isOk && !revealed ? "passed" : "failed";
    const nextStatus = serverState?.status || fallbackStatus;
    const nextNeedsReview =
      serverState && typeof serverState.needs_review !== "undefined"
        ? Boolean(serverState.needs_review)
        : nextStatus === "failed";
    item.progress = {
      ...(item.progress || {}),
      status: nextStatus,
      needs_review: nextNeedsReview,
      resolution_state: serverState?.resolution_state || item.progress?.resolution_state || "none",
    };
    const slot = document.getElementById("wb-item-status-slot");
    if (slot) slot.innerHTML = statusBadgeHtml(item.progress);

    const ep = wb.exerciseProgress[exKey];
    if (ep && prevStatus !== nextStatus) {
      if (prevStatus === "failed") ep.failed = Math.max(0, ep.failed - 1);
      else if (prevStatus === "passed") ep.passed = Math.max(0, ep.passed - 1);
      if (nextStatus === "failed") ep.failed += 1;
      else if (nextStatus === "passed") ep.passed += 1;
      renderSubtabs();
    }
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function norm(str) {
    return String(str ?? "").trim().replace(/\s+/g, " ").toLowerCase();
  }

  let attemptQueue = Promise.resolve();

  function logAttempt(exerciseType, isCorrect, wordLemma, grammarTag, item = null, revealed = false, logError = true, opts = {}) {
    const run = async () => {
      try {
        const sameScreenRetry = Boolean(opts?.sameScreenRetry);
        const usedHint = Boolean(opts?.usedHint);
        const res = await fetch("/api/exercises/attempt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            exercise_type: exerciseType,
            is_correct: Boolean(isCorrect),
            word_lemma: wordLemma || "",
            grammar_tag: grammarTag || "",
            item_key: item?.item_key || "",
            revealed: Boolean(revealed),
            log_error: Boolean(logError),
            same_screen_retry: sameScreenRetry,
            used_hint: usedHint,
          }),
        });
        if (!res.ok) return null;
        const data = await res.json().catch(() => ({}));
        const itemState = data?.item_state || null;
        if (item) {
          updateLocalItemProgress(item, exerciseType, isCorrect, revealed || usedHint, itemState);
        }
        window.DuApp.refreshReviewBadge?.();
        return itemState || { status: isCorrect && !revealed && !usedHint ? "passed" : usedHint ? "hinted" : "failed" };
      } catch (_) {
        return null;
      }
    };
    const chained = attemptQueue.then(run, run);
    attemptQueue = chained.then(() => undefined, () => undefined);
    return chained;
  }

  function appendSaveRetryBanner(container, retryFn) {
    if (!container) return;
    container.querySelector(".wb-save-warn")?.remove();
    const warn = document.createElement("div");
    warn.className = "wb-save-warn";
    warn.style.marginTop = "6px";
    warn.style.color = "#a61e1e";
    warn.innerHTML = `⚠️ Не вдалося зберегти прогрес на сервері. <button type="button" class="btn-secondary btn-sm">🔄 Повторити</button>`;
    warn.querySelector("button").addEventListener("click", async (e) => {
      e.target.disabled = true;
      const ok = await retryFn();
      if (ok) warn.remove();
      else e.target.disabled = false;
    });
    container.appendChild(warn);
  }

  function deterministicShuffle(arr, seedStr) {
    const copy = arr.slice();
    if (copy.length <= 1) return copy;
    let h = 2166136261;
    const s = String(seedStr || "seed");
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    const nextRand = () => {
      h += 0x6d2b79f5;
      let t = Math.imul(h ^ (h >>> 15), 1 | h);
      t ^= t + Math.imul(t ^ (t >>> 7), 61 | t);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(nextRand() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    // Guarantee the first element is not always unchanged if length > 1
    if (copy[0] === arr[0]) {
      [copy[0], copy[1]] = [copy[1], copy[0]];
    }
    return copy;
  }

  window.DuApp.deterministicShuffle = deterministicShuffle;

  function createUmlautBar(targetOrGetter) {
    const bar = document.createElement("div");
    bar.className = "umlaut-bar";
    ["ä", "ö", "ü", "ß", "Ä", "Ö", "Ü"].forEach((ch) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "umlaut-btn";
      b.textContent = ch;
      b.addEventListener("mousedown", (e) => e.preventDefault());
      b.addEventListener("click", () => {
        const target = typeof targetOrGetter === "function" ? targetOrGetter() : targetOrGetter;
        if (!target) return;
        const start = target.selectionStart ?? target.value.length;
        const end = target.selectionEnd ?? target.value.length;
        target.value = target.value.slice(0, start) + ch + target.value.slice(end);
        target.classList.remove("wb-input-ok", "wb-input-err");
        target.focus();
        target.setSelectionRange(start + 1, start + 1);
      });
      bar.appendChild(b);
    });
    return bar;
  }

  function sizeBlankInput(inp, expectedText) {
    const len = String(expectedText || "").trim().length;
    if (len <= 5) inp.style.width = "8ch";
    else if (len <= 10) inp.style.width = "12.5ch";
    else if (len <= 16) inp.style.width = "17.5ch";
    else inp.style.width = "23ch";
  }

  function focusInputSafely(inp) {
    if (!inp) return;
    setTimeout(() => {
      if (!document.body.contains(inp)) return;
      try {
        inp.focus({ preventScroll: true });
      } catch {
        inp.focus();
      }
    }, 30);
  }

  window.DuApp.createUmlautBar = createUmlautBar;
  window.DuApp.sizeBlankInput = sizeBlankInput;
  window.DuApp.focusInputSafely = focusInputSafely;

  async function loadWorkbenchData(targetExKey = null, targetItemKey = null) {
    const reqId = ++wb.loadReqId;
    const params = new URLSearchParams();
    if (wb.category && wb.category !== "all") params.set("category", wb.category);
    if (wb.ladder) params.set("ladder", "true");
    params.set("smart", wb.smart ? "true" : "false");
    try {
      const res = await fetch(`/api/exercises/context?${params.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      if (reqId !== wb.loadReqId) return;
      wb.data = json.exercises || {};
      wb.exerciseProgress = json.exercise_progress || {};
      if (targetExKey && wb.data[targetExKey]) {
        wb.activeKey = targetExKey;
        if (targetItemKey) {
          const foundIdx = wb.data[targetExKey].findIndex((it) => it.item_key === targetItemKey);
          wb.idxByKey[targetExKey] = foundIdx >= 0 ? foundIdx : 0;
        } else {
          wb.idxByKey[targetExKey] = 0;
        }
        saveWbPositions(wb.idxByKey);
      }
      renderSubtabs();
      renderActiveExercise();
    } catch (err) {
      if (reqId !== wb.loadReqId) return;
      const stage = document.getElementById("wb-stage");
      if (stage) {
        stage.innerHTML = `<div class="status-box error">⚠️ Не вдалося завантажити вправи (${esc(err.message)}).</div>`;
      }
    }
  }

  function syncCategoriesDropdown(categories) {
    const sel = document.getElementById("wb-category-filter");
    if (!sel) return;
    const prev = wb.category;
    sel.innerHTML = `<option value="all">Усі картки бази</option>`;
    (categories || []).forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c;
      opt.textContent = c;
      if (c === prev) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function renderSubtabs() {
    const strip = document.getElementById("wb-subtabs");
    if (!strip) return;
    strip.innerHTML = "";
    const ratings = loadRatings();
    EXERCISE_TABS.forEach((t) => {
      const count = (wb.data?.[t.key] || []).length;
      const ep = wb.exerciseProgress[t.key] || {};
      const failBadge = ep.failed > 0 ? ` <span class="pill-fail-badge">🔴 ${ep.failed}</span>` : "";
      const rBadge = ratingBadge(ratings[t.key]);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `subtab-pill ${wb.activeKey === t.key ? "active" : ""}`;
      btn.innerHTML = `${esc(t.label)} <span class="pill-count">${count}</span>${failBadge}${rBadge ? `<span class="wb-rate-mark">${rBadge}</span>` : ""}`;
      btn.addEventListener("click", () => {
        wb.activeKey = t.key;
        wb.vanishingStep = 0;
        wb.zoomStep = 0;
        wb.orderPicked = [];
        saveWbPositions(wb.idxByKey);
        renderSubtabs();
        renderActiveExercise();
      });
      strip.appendChild(btn);
    });
  }

  function currentItems() {
    return wb.data?.[wb.activeKey] || [];
  }

  function currentIndex() {
    const items = currentItems();
    const idx = wb.idxByKey[wb.activeKey] || 0;
    return items.length ? Math.max(0, Math.min(idx, items.length - 1)) : 0;
  }

  function stepItem(delta) {
    const items = currentItems();
    if (!items.length) return;
    const nextIdx = Math.max(0, Math.min(currentIndex() + delta, items.length - 1));
    if (nextIdx === currentIndex()) return;
    wb.idxByKey[wb.activeKey] = nextIdx;
    saveWbPositions(wb.idxByKey);
    wb.vanishingStep = 0;
    wb.zoomStep = 0;
    wb.orderPicked = [];
    renderActiveExercise();
  }

  function renderNavHeader(stage, tabMeta, idx, total, extraMetaHtml) {
    const ratings = loadRatings();
    const curRate = ratings[tabMeta.key] || "";
    const head = document.createElement("div");
    head.className = "wb-ex-header";
    head.innerHTML = `
      <div>
        <div class="panel-step-badge">${esc(tabMeta.label)}</div>
        <p class="panel-hint" style="margin-top:4px;">${esc(tabMeta.desc)}</p>
        <div class="wb-testdrive-bar">
          <span class="wb-td-label">Тест-драйв формату:</span>
          <button type="button" class="wb-td-btn ${curRate === "like" ? "active-like" : ""}" data-rate="like">👍 Подобається</button>
          <button type="button" class="wb-td-btn ${curRate === "meh" ? "active-meh" : ""}" data-rate="meh">🤷 Норм</button>
          <button type="button" class="wb-td-btn ${curRate === "drop" ? "active-drop" : ""}" data-rate="drop">👎 Не моє</button>
          <button type="button" class="wb-td-btn" id="wb-show-verdict" title="Показати зведення твоїх оцінок по всіх 14 вправах">📋 Мій вердикт</button>
        </div>
      </div>
      <div class="wb-ex-nav">
        ${extraMetaHtml || ""}
        <button type="button" class="btn-secondary btn-sm" id="wb-prev-item" ${idx <= 0 ? "disabled" : ""}>← Попереднє</button>
        <span class="wb-counter-pill">${idx + 1} / ${total}</span>
        <button type="button" class="btn-secondary btn-sm" id="wb-next-item" ${idx >= total - 1 ? "disabled" : ""}>Наступне →</button>
      </div>
    `;
    stage.appendChild(head);
    head.querySelector("#wb-prev-item").addEventListener("click", () => stepItem(-1));
    head.querySelector("#wb-next-item").addEventListener("click", () => stepItem(1));
    head.querySelectorAll("[data-rate]").forEach((b) => {
      b.addEventListener("click", () => saveRating(tabMeta.key, b.dataset.rate));
    });
    head.querySelector("#wb-show-verdict").addEventListener("click", () => toggleVerdictSummary(stage));
  }

  function toggleVerdictSummary(stage) {
    const existing = stage.querySelector(".wb-verdict-box");
    if (existing) {
      existing.remove();
      return;
    }
    const ratings = loadRatings();
    const groups = { like: [], meh: [], drop: [], unrated: [] };
    EXERCISE_TABS.forEach((t) => {
      const r = ratings[t.key];
      if (r && groups[r]) groups[r].push(t.label);
      else groups.unrated.push(t.label);
    });
    const summaryText = [
      `👍 Залишити (${groups.like.length}): ${groups.like.join(", ") || "—"}`,
      `🤷 Під питанням (${groups.meh.length}): ${groups.meh.join(", ") || "—"}`,
      `👎 Прибрати (${groups.drop.length}): ${groups.drop.join(", ") || "—"}`,
      `⏳ Ще не оцінено (${groups.unrated.length}): ${groups.unrated.join(", ") || "—"}`,
    ].join("\n");

    const box = document.createElement("div");
    box.className = "wb-verdict-box";
    box.innerHTML = `
      <div class="wb-verdict-top">
        <strong>📋 Твій вердикт по тест-драйву вправ</strong>
        <button type="button" class="btn-secondary btn-sm" id="wb-copy-verdict">📋 Скопіювати для чату</button>
      </div>
      <pre class="wb-verdict-pre">${esc(summaryText)}</pre>
    `;
    stage.insertBefore(box, stage.children[1] || null);
    box.querySelector("#wb-copy-verdict").addEventListener("click", async (e) => {
      try {
        await navigator.clipboard.writeText(summaryText);
        e.target.textContent = "✅ Скопійовано!";
      } catch {
        e.target.textContent = "Виділи текст нижче";
      }
    });
  }

  function renderActiveExercise() {
    wb.canAdvanceOnEnter = false;
    const stage = document.getElementById("wb-stage");
    if (!stage) return;
    stage.innerHTML = "";

    const tabMeta = EXERCISE_TABS.find((t) => t.key === wb.activeKey) || EXERCISE_TABS[0];
    const items = currentItems();
    if (!items.length) {
      stage.innerHTML = `<p class="panel-hint">Немає завдань для цього фільтра. Оберіть «Усі картки бази».</p>`;
      return;
    }
    const idx = currentIndex();
    const item = items[idx];
    const levelPill = item.level ? `<span class="level-pill">${esc(item.level)}</span>` : "";
    const statusPill = `<span id="wb-item-status-slot">${statusBadgeHtml(item.progress)}</span>`;
    renderNavHeader(stage, tabMeta, idx, items.length, `${statusPill}${levelPill}`);

    const body = document.createElement("div");
    body.className = "wb-ex-body";
    stage.appendChild(body);

    if (wb.activeKey === "cloze_grammar" || wb.activeKey === "cloze_audio" || wb.activeKey === "cloze_collocation") {
      renderClozeExercise(body, item, wb.activeKey);
    } else if (wb.activeKey === "triple_context") {
      renderTripleContext(body, item);
    } else if (wb.activeKey === "order_full" || wb.activeKey === "order_clause") {
      renderOrderBuilder(body, item, wb.activeKey === "order_clause");
    } else if (wb.activeKey === "vanishing") {
      renderVanishing(body, item);
    } else if (wb.activeKey === "skeleton") {
      renderSkeleton(body, item);
    } else if (wb.activeKey === "audio_zoom") {
      renderAudioZoom(body, item);
    } else if (wb.activeKey === "mini_dialogue") {
      renderMiniDialogue(body, item);
    } else if (wb.activeKey === "context_remix") {
      renderContextRemix(body, item);
    } else if (wb.activeKey === "minimal_pairs") {
      renderMinimalPairs(body, item);
    } else if (wb.activeKey === "story_pack") {
      renderStoryPack(body, item);
    } else if (wb.activeKey === "synonyms_nuance") {
      renderSynonymNuance(body, item);
    }
  }

  // 1–3. Smart Cloze (Граматика / Аудіо / Колокації)
  function renderClozeExercise(body, item, modeKey) {
    const isAudio = modeKey === "cloze_audio";
    const hasChoices = Boolean(item.choices && item.choices.length);
    const hintText = item.hint || item.lemma_hint || "";

    if (isAudio) {
      const audioRow = document.createElement("div");
      audioRow.className = "wb-audio-bar";
      audioRow.innerHTML = `
        <button type="button" class="btn-primary btn-sm" id="wb-play-1x">🔊 Прослухати речення (1.0x)</button>
        <button type="button" class="btn-secondary btn-sm" id="wb-play-slow">🐢 Повільно (0.8x)</button>
      `;
      body.appendChild(audioRow);
      audioRow.querySelector("#wb-play-1x").addEventListener("click", () => window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false));
      audioRow.querySelector("#wb-play-slow").addEventListener("click", () => window.DuApp.playUrlOrTts(item.audio_de_slow, item.full_de, "de", true));
      if (isAutoSpeakEnabled()) {
        window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
      }
    }

    const parts = item.de_template.split("___");
    const sentBox = document.createElement("div");
    sentBox.className = "wb-prompt-sentence";
    sentBox.appendChild(document.createTextNode(parts[0] || ""));

    const inp = document.createElement("input");
    inp.type = "text";
    inp.className = "wb-inline-input";
    inp.placeholder = "...";
    inp.autocomplete = "off";
    sizeBlankInput(inp, item.answer);
    inp.addEventListener("input", () => {
      inp.classList.remove("wb-input-ok", "wb-input-err");
    });
    sentBox.appendChild(inp);
    sentBox.appendChild(document.createTextNode(parts.slice(1).join("___") || ""));
    body.appendChild(sentBox);

    const cleanHint = (() => {
      if (hasChoices || !hintText) return "";
      const low = hintText.toLowerCase();
      if (low.startsWith("дієслово:")) return `дієслово · ${hintText.slice(9).trim()}`;
      if (low.includes("артикль / займенник")) return "артикль / займенник";
      return hintText;
    })();

    if (isAudio) {
      const trWrap = document.createElement("div");
      trWrap.style.margin = "8px 0";
      const trToggle = document.createElement("button");
      trToggle.type = "button";
      trToggle.className = "btn-secondary btn-sm";
      trToggle.textContent = "🇺🇦 Показати підказку-переклад";
      const ukEl = document.createElement("div");
      ukEl.className = "sentence-uk hidden";
      ukEl.style.marginTop = "6px";
      ukEl.innerHTML = `${esc(item.uk)}${cleanHint ? ` <span class="vdb-form-chip">${esc(cleanHint)}</span>` : ""}`;
      trToggle.addEventListener("click", () => {
        const hidden = ukEl.classList.toggle("hidden");
        trToggle.textContent = hidden ? "🇺🇦 Показати підказку-переклад" : "🇺🇦 Сховати переклад";
      });
      trWrap.appendChild(trToggle);
      trWrap.appendChild(ukEl);
      body.appendChild(trWrap);
    } else {
      const ukEl = document.createElement("div");
      ukEl.className = "sentence-uk";
      ukEl.innerHTML = `${esc(item.uk)}${cleanHint ? ` <span class="vdb-form-chip">${esc(cleanHint)}</span>` : ""}`;
      body.appendChild(ukEl);
    }

    if (!hasChoices) {
      body.appendChild(createUmlautBar(inp));
    }

    let choicesWrap = null;
    if (hasChoices) {
      choicesWrap = document.createElement("div");
      choicesWrap.className = "wb-choices-row";
      const shuffledChoices = deterministicShuffle(item.choices, `${modeKey}:${item.id || item.de_template}`);
      shuffledChoices.forEach((ch) => {
        const cb = document.createElement("button");
        cb.type = "button";
        cb.className = "wb-choice-chip";
        cb.textContent = ch;
        cb.addEventListener("click", () => {
          inp.value = ch;
          check(false, cb);
        });
        choicesWrap.appendChild(cb);
      });
      body.appendChild(choicesWrap);
    }

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="wb-check-btn">Перевірити</button>
      ${hasChoices ? "" : `<button type="button" class="btn-secondary" id="wb-hint-letter">💡 Перша літера</button>`}
      <button type="button" class="btn-secondary" id="wb-show-ans">Показати відповідь</button>
    `;
    body.appendChild(actions);

    const feedback = document.createElement("div");
    feedback.className = "status-box hidden";
    body.appendChild(feedback);

    const checkBtn = actions.querySelector("#wb-check-btn");
    const showAnsBtn = actions.querySelector("#wb-show-ans");
    let errorLogged = false;
    let lastLoggedStatus = "";
    let usedHint = false;
    let solved = false;
    const check = (revealOnly = false, clickedChip = null) => {
      if (solved && !revealOnly) return;
      const ok = !revealOnly && norm(inp.value) === norm(item.answer);
      const effectiveReveal = Boolean(revealOnly);
      const hintUsedForOk = Boolean(ok && usedHint);
      const isCleanPass = ok && !effectiveReveal && !hintUsedForOk;
      const nextStatus = isCleanPass ? "passed" : hintUsedForOk ? "hinted" : "failed";

      inp.classList.toggle("wb-input-ok", isCleanPass);
      inp.classList.toggle("wb-input-revealed", hintUsedForOk || revealOnly);
      inp.classList.toggle("wb-input-err", !ok && !revealOnly);

      if (clickedChip && !ok && !revealOnly) {
        clickedChip.classList.add("wb-input-err");
      }
      if (choicesWrap && (ok || revealOnly)) {
        choicesWrap.querySelectorAll(".wb-choice-chip").forEach((b) => {
          b.disabled = true;
          if (norm(b.textContent) === norm(item.answer)) {
            b.classList.remove("wb-input-err");
            b.classList.add(effectiveReveal || hintUsedForOk ? "wb-input-revealed" : "wb-input-ok");
          }
        });
      }

      feedback.classList.remove("hidden");
      feedback.className = `status-box ${ok || revealOnly ? "" : "error"}`;

      if (!ok && !revealOnly) {
        feedback.innerHTML = `<div><strong>❌ Поки не зовсім — спробуй ще раз${hasChoices ? " (обери інший варіант)" : " (або натисни «💡 Перша літера» / «Показати відповідь»)"}.</strong></div>`;
      } else {
        solved = true;
        checkBtn.disabled = true;
        if (showAnsBtn) showAnsBtn.disabled = true;
        if (ok) wb.canAdvanceOnEnter = true;
        const fullDe = item.full_de || item.de_template.replace("___", item.answer);
        const extraNote = item.note || (item.notes || []).join(" ");
        inp.value = item.answer;
        const enterHint = ok ? ` <span class="panel-hint">(Enter → далі)</span>` : "";
        const headline = isCleanPass
          ? "✅ Правильно!"
          : hintUsedForOk
            ? "🟡 З підказкою — не зараховано, повторимо завтра:"
            : "👁 Еталон:";
        feedback.innerHTML = `
          <div><strong id="wb-cloze-headline">${headline}</strong>${enterHint}</div>
          <div style="margin-top:4px; font-size:16px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            <button type="button" class="audio-chip" id="wb-cloze-speak" title="Озвучити речення">🔊</button>
            <strong>${esc(fullDe)}</strong>
          </div>
          ${extraNote ? `<div style="margin-top:4px;">💡 ${esc(extraNote)}</div>` : ""}
        `;
        feedback.querySelector("#wb-cloze-speak")?.addEventListener("click", () => {
          window.DuApp.playUrlOrTts(item.audio_de_normal, fullDe, "de", false);
        });
        if (isAutoSpeakEnabled()) {
          window.DuApp.playUrlOrTts(item.audio_de_normal, fullDe, "de", false);
        }
      }

      const shouldLog = !errorLogged || lastLoggedStatus !== nextStatus;
      if (shouldLog) {
        const sendAttempt = async () => {
          const logErr = !errorLogged;
          const saved = await logAttempt(
            modeKey,
            ok,
            item.word_lemma || item.headword,
            item.grammar_tag,
            item,
            effectiveReveal,
            logErr,
            { sameScreenRetry: !logErr && isCleanPass, usedHint: hintUsedForOk }
          );
          if (saved) {
            errorLogged = true;
            lastLoggedStatus = nextStatus;
            const hl = feedback.querySelector("#wb-cloze-headline");
            if (hl && saved.resolution_state === "fixed_same_screen") {
              hl.textContent = "✔ Виправлено! Перевіримо ще раз без підказок пізніше:";
            }
          } else {
            appendSaveRetryBanner(feedback, sendAttempt);
          }
          return Boolean(saved);
        };
        sendAttempt();
      }
    };

    checkBtn.addEventListener("click", () => check(false));
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        if (solved && wb.canAdvanceOnEnter) {
          wb.canAdvanceOnEnter = false;
          stepItem(1);
        } else {
          check(false);
        }
      }
    });
    const hintBtn = actions.querySelector("#wb-hint-letter");
    if (hintBtn) {
      hintBtn.addEventListener("click", () => {
        usedHint = true;
        const cur = inp.value;
        const ans = item.answer;
        let matchLen = 0;
        while (
          matchLen < cur.length &&
          matchLen < ans.length &&
          cur[matchLen].toLowerCase() === ans[matchLen].toLowerCase()
        ) {
          matchLen++;
        }
        const nextLen = Math.min(ans.length, matchLen + 1);
        inp.value = ans.slice(0, Math.max(1, nextLen));
        inp.classList.remove("wb-input-ok", "wb-input-err");
        inp.focus();
      });
    }
    actions.querySelector("#wb-show-ans").addEventListener("click", () => check(true));
    focusInputSafely(inp);
  }

  // 4. Вгадай слово за 3 контекстами
  function renderTripleContext(body, item) {
    const list = document.createElement("div");
    list.className = "wb-triple-list";
    item.sentences.forEach((s) => {
      const row = document.createElement("div");
      row.className = "wb-triple-item";
      row.innerHTML = `<span class="level-pill">${esc(s.level)}</span> <span class="wb-triple-de">${esc(s.masked_de)}</span>`;
      list.appendChild(row);
    });
    body.appendChild(list);

    const inpWrap = document.createElement("div");
    inpWrap.className = "wb-input-group";
    inpWrap.innerHTML = `<label>Яке це слово? (можна з артиклем або без, категорія: <b>${esc(item.pos_hint)}</b>):</label>`;
    const inp = document.createElement("input");
    inp.type = "text";
    inp.className = "control-input";
    inp.placeholder = "Наприклад: der Anwalt або Anwalt...";
    inpWrap.appendChild(inp);
    inpWrap.appendChild(createUmlautBar(inp));
    body.appendChild(inpWrap);

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="tc-check">Перевірити</button>
      <button type="button" class="btn-secondary" id="tc-reveal">Показати відповідь</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const tcCheckBtn = actions.querySelector("#tc-check");
    const tcRevealBtn = actions.querySelector("#tc-reveal");
    let errorLogged = false;
    let lastLoggedStatus = "";
    let solved = false;
    const verify = (reveal = false) => {
      if (solved && !reveal) return;
      const val = norm(inp.value);
      const ok = !reveal && (val === norm(item.answer_headword) || val === norm(item.bare_answer));
      const nextStatus = ok && !reveal ? "passed" : "failed";
      if (!errorLogged || lastLoggedStatus !== nextStatus) {
        const send = async () => {
          const saved = await logAttempt("triple_context", ok, item.answer_headword, "Вгадай за 3 контекстами", item, reveal, !errorLogged);
          if (saved) { errorLogged = true; lastLoggedStatus = nextStatus; }
          else appendSaveRetryBanner(fb, send);
          return saved;
        };
        send();
      }
      inp.classList.toggle("wb-input-ok", ok);
      inp.classList.toggle("wb-input-revealed", reveal);
      inp.classList.toggle("wb-input-err", !ok && !reveal);
      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || reveal ? "" : "error"}`;
      if (!ok && !reveal) {
        fb.innerHTML = `<div><strong>❌ Поки не це слово — спробуй ще раз або натисни «Показати відповідь».</strong></div>`;
        return;
      }
      solved = true;
      tcCheckBtn.disabled = true;
      tcRevealBtn.disabled = true;
      if (ok) wb.canAdvanceOnEnter = true;
      if (reveal) inp.value = item.answer_headword;
      fb.innerHTML = `
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="audio-chip" id="tc-speak-ans" title="Озвучити слово">🔊</button>
          <strong>${ok ? "✅ Точно!" : "🔑 Слово:"} ${esc(item.answer_headword)} — ${esc(item.translation)}</strong>${ok ? ` <span class="panel-hint">(Enter → далі)</span>` : ""}
        </div>
        <div style="margin-top:6px;">Форми у цих 3 реченнях: <b>${esc(item.forms_found.join(" · "))}</b></div>
        <ul style="margin-top:8px; margin-left:18px;">
          ${item.sentences.map((s) => `<li><b>${esc(s.full_de)}</b> — ${esc(s.uk)}</li>`).join("")}
        </ul>
      `;
      fb.querySelector("#tc-speak-ans").addEventListener("click", () => {
        window.DuApp.playSingleTTS(item.answer_headword, "de", false, true);
      });
      if (isAutoSpeakEnabled()) {
        window.DuApp.playSingleTTS(item.answer_headword, "de", false, true);
      }
    };
    inp.addEventListener("input", () => inp.classList.remove("wb-input-ok", "wb-input-err"));
    actions.querySelector("#tc-check").addEventListener("click", () => verify(false));
    actions.querySelector("#tc-reveal").addEventListener("click", () => verify(true));
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        if (solved && wb.canAdvanceOnEnter) {
          wb.canAdvanceOnEnter = false;
          stepItem(1);
        } else {
          verify(false);
        }
      }
    });
    focusInputSafely(inp);
  }

  // 5–6. Конструктор порядку слів (Satzklammer & Хвіст після сполучника)
  function renderOrderBuilder(body, item, isClauseTail) {
    const sourceChunks = isClauseTail ? item.tail_chunks : item.chunks;
    if (!wb.orderPicked.length && !wb._shuffledFor) {
      wb._shuffledOrder = sourceChunks.map((text, i) => ({ text, i }));
      for (let i = wb._shuffledOrder.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [wb._shuffledOrder[i], wb._shuffledOrder[j]] = [wb._shuffledOrder[j], wb._shuffledOrder[i]];
      }
      if (wb._shuffledOrder.map((x) => x.text).join(" ") === sourceChunks.join(" ") && wb._shuffledOrder.length > 1) {
        wb._shuffledOrder.reverse();
      }
      wb._shuffledFor = item.id;
    } else if (wb._shuffledFor !== item.id) {
      wb._shuffledFor = null;
      wb.orderPicked = [];
      return renderOrderBuilder(body, item, isClauseTail);
    }

    const ukEl = document.createElement("div");
    ukEl.className = "wb-uk-lead";
    ukEl.textContent = `🇺🇦 ${item.uk}`;
    body.appendChild(ukEl);

    const dropZone = document.createElement("div");
    dropZone.className = "wb-dropzone";
    if (isClauseTail) {
      const fixed = document.createElement("span");
      fixed.className = "wb-fixed-prefix";
      fixed.textContent = item.fixed_prefix + " ";
      dropZone.appendChild(fixed);
    }
    if (!wb.orderPicked.length) {
      const ph = document.createElement("span");
      ph.className = "panel-hint";
      ph.textContent = isClauseTail
        ? "Клікайте на блоки нижче у правильному порядку..."
        : "Клікайте на слова нижче у правильному порядку...";
      dropZone.appendChild(ph);
    } else {
      wb.orderPicked.forEach((pickedObj, pIdx) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "wb-chunk-chip picked";
        chip.textContent = pickedObj.text;
        chip.addEventListener("click", () => {
          wb.orderPicked.splice(pIdx, 1);
          renderActiveExercise();
        });
        dropZone.appendChild(chip);
      });
    }
    if (item.end_punct) {
      const punctEl = document.createElement("span");
      punctEl.className = "wb-fixed-prefix";
      punctEl.style.marginLeft = "4px";
      punctEl.textContent = item.end_punct;
      dropZone.appendChild(punctEl);
    }
    body.appendChild(dropZone);

    const bank = document.createElement("div");
    bank.className = "wb-chunk-bank";
    wb._shuffledOrder.forEach((obj) => {
      const used = wb.orderPicked.some((p) => p.i === obj.i);
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "wb-chunk-chip";
      chip.disabled = used;
      chip.textContent = obj.text;
      chip.addEventListener("click", () => {
        wb.orderPicked.push(obj);
        renderActiveExercise();
      });
      bank.appendChild(chip);
    });
    body.appendChild(bank);

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="ord-check">Перевірити</button>
      <button type="button" class="btn-secondary" id="ord-reset">Скинути</button>
      <button type="button" class="btn-secondary" id="ord-show">Показати відповідь</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const ordCheckBtn = actions.querySelector("#ord-check");
    let errorLogged = false;
    let lastLoggedStatus = "";
    let solved = false;
    const checkOrder = (reveal = false) => {
      if (solved && !reveal) return;
      if (!reveal && wb.orderPicked.length < sourceChunks.length) {
        const left = sourceChunks.length - wb.orderPicked.length;
        fb.classList.remove("hidden");
        fb.className = "status-box error";
        fb.innerHTML = `<div><strong>Постав у речення ще ${left} блок(и), потім перевіряй.</strong></div>`;
        return;
      }

      const ok =
        !reveal &&
        wb.orderPicked.length === sourceChunks.length &&
        wb.orderPicked.every((x, i) => norm(x.text) === norm(sourceChunks[i]));

      const nextStatus = ok && !reveal ? "passed" : "failed";
      if (!errorLogged || lastLoggedStatus !== nextStatus) {
        const send = async () => {
          const saved = await logAttempt(isClauseTail ? "order_clause" : "order_full", ok, item.headword, item.grammar_tag, item, reveal, !errorLogged);
          if (saved) { errorLogged = true; lastLoggedStatus = nextStatus; }
          else appendSaveRetryBanner(fb, send);
          return saved;
        };
        send();
      }

      // Highlight each placed chip in dropZone
      const pickedChips = dropZone.querySelectorAll(".wb-chunk-chip.picked");
      let inPlace = 0;
      pickedChips.forEach((chip, pIdx) => {
        const chipOk = norm(wb.orderPicked[pIdx]?.text) === norm(sourceChunks[pIdx]);
        if (chipOk) inPlace++;
        chip.classList.toggle("wb-input-ok", !reveal && chipOk);
        chip.classList.toggle("wb-input-revealed", reveal);
        chip.classList.toggle("wb-input-err", !reveal && !chipOk);
      });

      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || reveal ? "" : "error"}`;

      if (!ok && !reveal) {
        fb.innerHTML = `<div><strong>На своїх місцях: ${inPlace} із ${sourceChunks.length} блоків</strong> — перестав підсвічені червоним і перевір ще раз (або натисни «Показати відповідь»).</div>`;
        return;
      }

      solved = true;
      ordCheckBtn.disabled = true;
      if (ok) wb.canAdvanceOnEnter = true;

      fb.innerHTML = `
        <div><strong>${ok ? "✅ Бездоганний порядок слів!" : "👁 Еталон порядку:"}</strong>${ok ? ` <span class="panel-hint">(Enter → далі)</span>` : ""}</div>
        <div style="margin-top:4px; font-size:17px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="audio-chip" id="ord-speak-ans" title="Озвучити речення">🔊</button>
          <strong>${esc(item.full_de)}</strong>
        </div>
        ${(item.notes || []).length ? `<div style="margin-top:6px;">💡 ${esc(item.notes[0])}</div>` : ""}
      `;
      fb.querySelector("#ord-speak-ans").addEventListener("click", () => {
        window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
      });
      if ((ok || reveal) && isAutoSpeakEnabled()) {
        window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
      }
    };

    actions.querySelector("#ord-check").addEventListener("click", () => checkOrder(false));
    actions.querySelector("#ord-reset").addEventListener("click", () => {
      wb.orderPicked = [];
      renderActiveExercise();
    });
    actions.querySelector("#ord-show").addEventListener("click", () => checkOrder(true));
  }

  // 7. Розчинення речення (Vanishing Context)
  function renderVanishing(body, item) {
    const steps = [
      { title: "Крок 1/4 · Повне речення (прочитай і прослухай)", text: item.step1_full },
      { title: "Крок 2/4 · Зникла дієслівна рамка (промов цілком!)", text: item.step2_no_frame },
      { title: "Крок 3/4 · Лишилися тільки якорі", text: item.step3_anchors },
      { title: "Крок 4/4 · Тільки український зміст — скажи німецькою по пам'яті!", text: "🇩🇪 [ Відтвори речення вголос по пам'яті ]" },
    ];
    const cur = steps[wb.vanishingStep] || steps[0];

    body.innerHTML = `
      <div class="wb-step-pills">
        ${steps.map((s, i) => `<button type="button" class="subtab-pill ${i === wb.vanishingStep ? "active" : ""}" data-vstep="${i}">Крок ${i + 1}</button>`).join("")}
      </div>
      <div class="wb-uk-lead">🇺🇦 ${esc(item.uk)}</div>
      <div class="wb-prompt-sentence">${esc(cur.text)}</div>
      <div class="form-actions">
        <button type="button" class="btn-secondary" id="van-audio">🔊 Прослухати</button>
        <button type="button" class="btn-primary" id="van-next-step">
          ${wb.vanishingStep < 3 ? "Далі: сховати більше слів →" : "👁 Перевірити"}
        </button>
      </div>
      <div id="van-reveal" class="status-box hidden">
        <div>🇩🇪 <strong>${esc(item.step1_full)}</strong></div>
        <div class="form-actions" style="margin-top:8px;">
          <button type="button" class="btn-secondary btn-sm" id="van-mark-fail">❌ Повторити ще</button>
          <button type="button" class="btn-primary btn-sm" id="van-mark-ok">✅ Відтворив чисто</button>
        </div>
      </div>
    `;

    body.querySelectorAll("[data-vstep]").forEach((b) => {
      b.addEventListener("click", () => {
        wb.vanishingStep = parseInt(b.dataset.vstep, 10);
        renderActiveExercise();
      });
    });
    body.querySelector("#van-audio").addEventListener("click", () => {
      window.DuApp.playUrlOrTts(item.audio_de_normal, item.step1_full, "de", false);
    });
    const lockAndRate = async (btn, otherBtn, exKey, isOk, lemma, tag) => {
      if (btn.disabled) return;
      btn.disabled = true;
      if (otherBtn) otherBtn.disabled = true;
      const saved = await logAttempt(exKey, isOk, lemma, tag, item, false, true);
      if (!saved) {
        btn.disabled = false;
        if (otherBtn) otherBtn.disabled = false;
        return;
      }
      stepItem(1);
    };
    const vFailBtn = body.querySelector("#van-mark-fail");
    const vOkBtn = body.querySelector("#van-mark-ok");
    vFailBtn?.addEventListener("click", () => lockAndRate(vFailBtn, vOkBtn, "vanishing", false, item.headword, item.grammar_tag));
    vOkBtn?.addEventListener("click", () => lockAndRate(vOkBtn, vFailBtn, "vanishing", true, item.headword, item.grammar_tag));
    body.querySelector("#van-next-step").addEventListener("click", () => {
      if (wb.vanishingStep < 3) {
        wb.vanishingStep++;
        renderActiveExercise();
      } else {
        body.querySelector("#van-reveal").classList.remove("hidden");
        if (isAutoSpeakEnabled()) {
          window.DuApp.playUrlOrTts(item.audio_de_normal, item.step1_full, "de", false);
        }
      }
    });
  }

  // 8. Кістяк речення (Skeleton Translation)
  function renderSkeleton(body, item) {
    body.innerHTML = `
      <div class="wb-uk-lead">🇺🇦 ${esc(item.uk)}</div>
      <div class="wb-skeleton-box">
        <span class="panel-hint">Словниковий кістяк (постав у правильні форми й порядок):</span>
        <div class="wb-skeleton-words">${esc(item.skeleton_hint)}</div>
      </div>
      <div class="form-row">
        <textarea id="sk-draft" class="control-textarea" rows="2" placeholder="Натисни «🎤 Сказати вголос» або напиши свій варіант перед перевіркою..."></textarea>
        <div id="sk-mic-status" class="panel-hint hidden" style="margin-top:4px;"></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn-secondary" id="sk-mic-btn">🎤 Сказати вголос (DE)</button>
        <button type="button" class="btn-primary" id="sk-reveal">👁 Перевірити й відкрити еталон</button>
      </div>
      <div id="sk-answer-wrap" class="hidden">
        <div id="sk-compare-box" class="status-box hidden" style="margin-bottom:8px;"></div>
        <div class="status-box" id="sk-sent-mount"></div>
        <div class="form-actions" style="margin-top:10px;">
          <button type="button" class="btn-secondary" id="sk-speak-btn">🔊 Озвучити еталон</button>
          <button type="button" class="btn-secondary" id="sk-rate-err">❌ Помилився у формах</button>
          <button type="button" class="btn-primary" id="sk-rate-ok">✅ Сказав правильно → Далі</button>
        </div>
      </div>
    `;

    const draftEl = body.querySelector("#sk-draft");
    bindGermanMicButton(
      body.querySelector("#sk-mic-btn"),
      draftEl,
      body.querySelector("#sk-mic-status")
    );

    const skErrBtn = body.querySelector("#sk-rate-err");
    const skOkBtn = body.querySelector("#sk-rate-ok");

    body.querySelector("#sk-reveal").addEventListener("click", () => {
      const wrap = body.querySelector("#sk-answer-wrap");
      wrap.classList.remove("hidden");

      const cmpBox = body.querySelector("#sk-compare-box");
      const cmp = compareGermanDraft(draftEl?.value || "", item.full_de);
      if (cmp.hasDraft) {
        cmpBox.classList.remove("hidden");
        if (cmp.exact) {
          cmpBox.className = "status-box";
          cmpBox.innerHTML = `<div><strong>✅ Твій варіант повністю збігається з еталоном!</strong></div>`;
          skOkBtn.className = "btn-primary";
          skErrBtn.className = "btn-secondary";
        } else {
          cmpBox.className = "status-box error";
          cmpBox.innerHTML = `
            <div><strong>❌ Знайдено відмінності від еталона:</strong></div>
            <div style="margin-top:4px; font-size:15px;">Твій варіант: ${cmp.diffsHtml}</div>
            ${cmp.mismatchWords.length ? `<div style="margin-top:4px; font-size:13px;">Розбіжності: ${esc(cmp.mismatchWords.join("; "))}</div>` : ""}
          `;
          skErrBtn.className = "btn-primary";
          skOkBtn.className = "btn-secondary";
        }
      } else {
        cmpBox.classList.add("hidden");
      }

      const mount = body.querySelector("#sk-sent-mount");
      mount.innerHTML = `<div class="sentence-de" id="sk-interactive-de"></div>`;
      window.DuApp.renderInteractiveSentence(
        mount.querySelector("#sk-interactive-de"),
        item.full_de,
        item.tokens || []
      );
      if (isAutoSpeakEnabled()) {
        window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
      }
    });
    body.querySelector("#sk-speak-btn").addEventListener("click", () => {
      window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
    });
    const skRate = async (btn, other, ok) => {
      if (btn.disabled) return;
      btn.disabled = true;
      other.disabled = true;
      const saved = await logAttempt("skeleton", ok, item.headword, item.grammar_tag, item, false, true);
      if (!saved) { btn.disabled = false; other.disabled = false; return; }
      stepItem(1);
    };
    skErrBtn.addEventListener("click", () => skRate(skErrBtn, skOkBtn, false));
    skOkBtn.addEventListener("click", () => skRate(skOkBtn, skErrBtn, true));
  }

  // 9. Аудіо-зум
  function renderAudioZoom(body, item) {
    const z = wb.zoomStep;
    body.innerHTML = `
      <div class="wb-audio-bar">
        <button type="button" class="${z === 0 ? "btn-primary" : "btn-secondary"}" id="az-play-1x">🔊 Крок 0: Слухати 1.0x</button>
        <button type="button" class="${z === 1 ? "btn-primary" : "btn-secondary"}" id="az-step-slow">🐢 Крок 1: Повільно 0.8x</button>
        <button type="button" class="${z === 2 ? "btn-primary" : "btn-secondary"}" id="az-step-de">🇩🇪 Крок 2: Німецький текст</button>
        <button type="button" class="${z === 3 ? "btn-primary" : "btn-secondary"}" id="az-step-uk">🇺🇦 Крок 3: Переклад + Розбір</button>
      </div>
      <div id="az-de-box" class="wb-prompt-sentence ${z >= 2 ? "" : "hidden"}"></div>
      <div id="az-uk-box" class="status-box ${z >= 3 ? "" : "hidden"}">
        <div><strong>🇺🇦 ${esc(item.uk)}</strong></div>
        <ul style="margin-top:6px; margin-left:18px;">
          ${(item.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}
        </ul>
        <div class="form-actions" style="margin-top:8px;">
          <button type="button" class="btn-secondary btn-sm" id="az-mark-fail">❌ Не розібрав на слух</button>
          <button type="button" class="btn-primary btn-sm" id="az-mark-ok">✅ Усе зрозумів на слух</button>
        </div>
      </div>
    `;
    if (z >= 2) {
      window.DuApp.renderInteractiveSentence(body.querySelector("#az-de-box"), item.full_de, item.tokens || []);
    }
    const azFailBtn = body.querySelector("#az-mark-fail");
    const azOkBtn = body.querySelector("#az-mark-ok");
    const azRate = async (btn, other, ok) => {
      if (btn.disabled) return;
      btn.disabled = true;
      if (other) other.disabled = true;
      const saved = await logAttempt("audio_zoom", ok, item.headword, item.grammar_tag, item, false, true);
      if (!saved) { btn.disabled = false; if (other) other.disabled = false; return; }
      stepItem(1);
    };
    azFailBtn?.addEventListener("click", () => azRate(azFailBtn, azOkBtn, false));
    azOkBtn?.addEventListener("click", () => azRate(azOkBtn, azFailBtn, true));
    body.querySelector("#az-play-1x").addEventListener("click", () => {
      wb.zoomStep = 0;
      renderActiveExercise();
      window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
    });
    body.querySelector("#az-step-slow").addEventListener("click", () => {
      wb.zoomStep = 1;
      renderActiveExercise();
      window.DuApp.playUrlOrTts(item.audio_de_slow, item.full_de, "de", true);
    });
    body.querySelector("#az-step-de").addEventListener("click", () => {
      wb.zoomStep = 2;
      renderActiveExercise();
    });
    body.querySelector("#az-step-uk").addEventListener("click", () => {
      wb.zoomStep = 3;
      renderActiveExercise();
    });
  }

  // 10. Міні-діалог «Репліка → Відповідь»
  function renderMiniDialogue(body, item) {
    body.innerHTML = `
      <div class="wb-dialogue-bubble">
        <div class="panel-hint">🗣 Співрозмовник питає німецькою:</div>
        <div class="wb-prompt-sentence" style="margin:6px 0;">${esc(item.question_de)}</div>
        <button type="button" class="btn-secondary btn-sm" id="dlg-speak-q">🔊 Прослухати питання</button>
      </div>
      <div class="wb-skeleton-box">
        <span>🎯 Використай у відповіді ці слова:</span>
        <div class="wb-skeleton-words">${item.cue_words.map((w) => `<span class="grammar-tag-pill">${esc(w)}</span>`).join(" ")}</div>
      </div>
      <div class="form-row">
        <textarea id="dlg-draft" class="control-textarea" rows="2" placeholder="Натисни «🎤 Сказати вголос» або напиши свою відповідь німецькою..."></textarea>
        <div id="dlg-mic-status" class="panel-hint hidden" style="margin-top:4px;"></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn-secondary" id="dlg-mic-btn">🎤 Сказати вголос (DE)</button>
        <button type="button" class="btn-primary" id="dlg-reveal">👁 Звірити з еталонною реплікою</button>
      </div>
      <div id="dlg-feedback" class="status-box hidden">
        <div style="font-size:17px;">🇩🇪 <strong>${esc(item.model_reply_de)}</strong></div>
        <div style="margin-top:4px;">🇺🇦 ${esc(item.model_reply_uk)}</div>
        <div style="margin-top:6px;">🔑 Ключові форми: <b>${esc(item.key_forms.join(" · "))}</b></div>
        <div class="form-actions" style="margin-top:10px;">
          <button type="button" class="btn-secondary btn-sm" id="dlg-speak-a">🔊 Озвучити відповідь</button>
          <button type="button" class="btn-secondary btn-sm" id="dlg-err">Потрібно повторити</button>
          <button type="button" class="btn-primary btn-sm" id="dlg-ok">✅ Відповів добре → Далі</button>
        </div>
      </div>
    `;
    bindGermanMicButton(
      body.querySelector("#dlg-mic-btn"),
      body.querySelector("#dlg-draft"),
      body.querySelector("#dlg-mic-status")
    );
    if (isAutoSpeakEnabled()) {
      window.DuApp.playSingleTTS(item.question_de, "de", false, false);
    }
    body.querySelector("#dlg-speak-q").addEventListener("click", () => window.DuApp.playSingleTTS(item.question_de, "de", false, false));
    body.querySelector("#dlg-reveal").addEventListener("click", () => {
      body.querySelector("#dlg-feedback").classList.remove("hidden");
      if (isAutoSpeakEnabled()) {
        window.DuApp.playSingleTTS(item.model_reply_de, "de", false, false);
      }
    });
    body.querySelector("#dlg-speak-a").addEventListener("click", () => window.DuApp.playSingleTTS(item.model_reply_de, "de", false, false));
    const dlgErrBtn = body.querySelector("#dlg-err");
    const dlgOkBtn = body.querySelector("#dlg-ok");
    const dlgRate = async (btn, other, ok) => {
      if (btn.disabled) return;
      btn.disabled = true;
      other.disabled = true;
      const saved = await logAttempt("mini_dialogue", ok, item.word_lemma, item.grammar_tag, item, false, true);
      if (!saved) { btn.disabled = false; other.disabled = false; return; }
      stepItem(1);
    };
    dlgErrBtn.addEventListener("click", () => dlgRate(dlgErrBtn, dlgOkBtn, false));
    dlgOkBtn.addEventListener("click", () => dlgRate(dlgOkBtn, dlgErrBtn, true));
  }

  // 11. Перебудова речення (Context Remix)
  function renderContextRemix(body, item) {
    body.innerHTML = `
      <div class="wb-skeleton-box">
        <div class="panel-hint">Вихідне речення:</div>
        <div style="font-size:18px; font-weight:700;">${esc(item.base_de)}</div>
        <div class="sentence-uk" style="margin:2px 0 0;">${esc(item.base_uk)}</div>
      </div>
      <div class="wb-remix-task">🔄 Завдання: <strong>${esc(item.task)}</strong></div>
    `;

    const line = document.createElement("div");
    line.className = "wb-prompt-sentence";
    const inputs = [];
    let lastFocusedInput = null;
    let ansIdx = 0;
    item.template_tokens.forEach((tok) => {
      if (tok.startsWith("___")) {
        const punct = tok.slice(3);
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "wb-inline-input";
        inp.dataset.expected = item.answers[ansIdx++] || "";
        sizeBlankInput(inp, inp.dataset.expected);
        inp.placeholder = "...";
        inp.autocomplete = "off";
        inp.addEventListener("focus", () => { lastFocusedInput = inp; });
        inp.addEventListener("click", () => { lastFocusedInput = inp; });
        inp.addEventListener("input", () => {
          inp.classList.remove("wb-input-ok", "wb-input-err");
        });
        inp.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            e.stopPropagation();
            if (solved && wb.canAdvanceOnEnter) {
              wb.canAdvanceOnEnter = false;
              stepItem(1);
            } else {
              verify(false);
            }
          }
        });
        inputs.push(inp);
        line.appendChild(inp);
        if (punct) line.appendChild(document.createTextNode(punct));
        line.appendChild(document.createTextNode(" "));
      } else {
        line.appendChild(document.createTextNode(tok + " "));
      }
    });
    body.appendChild(line);
    lastFocusedInput = inputs[0] || null;
    if (inputs.length) {
      body.appendChild(createUmlautBar(() => lastFocusedInput || inputs[0]));
    }

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="rmx-check">Перевірити</button>
      <button type="button" class="btn-secondary" id="rmx-show">Показати відповідь</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const rmxCheckBtn = actions.querySelector("#rmx-check");
    const rmxShowBtn = actions.querySelector("#rmx-show");
    let errorLogged = false;
    let lastLoggedStatus = "";
    let solved = false;
    const verify = (reveal = false) => {
      if (solved && !reveal) return;
      let correctCount = 0;
      inputs.forEach((inp) => {
        if (reveal) inp.value = inp.dataset.expected;
        const oneOk = norm(inp.value) === norm(inp.dataset.expected);
        if (oneOk) correctCount++;
        inp.classList.toggle("wb-input-ok", !reveal && oneOk);
        inp.classList.toggle("wb-input-revealed", reveal);
        inp.classList.toggle("wb-input-err", !reveal && !oneOk);
      });
      const allOk = !reveal && correctCount === inputs.length;
      const nextStatus = allOk && !reveal ? "passed" : "failed";
      if (!errorLogged || lastLoggedStatus !== nextStatus) {
        const send = async () => {
          const saved = await logAttempt("context_remix", allOk, item.word_lemma, item.grammar_tag, item, reveal, !errorLogged);
          if (saved) { errorLogged = true; lastLoggedStatus = nextStatus; }
          else appendSaveRetryBanner(fb, send);
          return saved;
        };
        send();
      }

      fb.classList.remove("hidden");
      fb.className = `status-box ${allOk || reveal ? "" : "error"}`;
      if (!allOk && !reveal) {
        fb.innerHTML = `
          <div><strong>Результат: ${correctCount} із ${inputs.length} слів правильно.</strong></div>
          <div style="margin-top:4px;">Виправ підсвічені червоним клітинки та натисни «Перевірити» ще раз (або «Показати відповідь»).</div>
        `;
        return;
      }

      solved = true;
      rmxCheckBtn.disabled = true;
      rmxShowBtn.disabled = true;
      if (allOk) wb.canAdvanceOnEnter = true;

      fb.innerHTML = `
        <div><strong>${allOk ? "✅ Чудова трансформація!" : "👁 Еталон перебудови:"}</strong></div>
        <div style="margin-top:4px; font-size:17px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="audio-chip" id="rmx-speak-ans" title="Озвучити речення">🔊</button>
          <strong>${esc(item.target_de)}</strong>
        </div>
        <div style="margin-top:4px;">💡 ${esc(item.explanation)}</div>
      `;
      fb.querySelector("#rmx-speak-ans").addEventListener("click", () => {
        window.DuApp.playSingleTTS(item.target_de, "de", false, false);
      });
      if (isAutoSpeakEnabled()) {
        window.DuApp.playSingleTTS(item.target_de, "de", false, false);
      }
    };
    actions.querySelector("#rmx-check").addEventListener("click", () => verify(false));
    actions.querySelector("#rmx-show").addEventListener("click", () => verify(true));
    focusInputSafely(inputs[0]);
  }

  // 12. Речення-близнюки (Minimal Pairs)
  function renderMinimalPairs(body, item) {
    const titleEl = document.createElement("h3");
    titleEl.textContent = item.title;
    body.appendChild(titleEl);

    const inputsA = [];
    const inputsB = [];
    let lastFocusedInput = null;

    const buildPairCard = (label, sObj, bucket) => {
      const box = document.createElement("div");
      box.className = "wb-pair-card";
      const line = document.createElement("div");
      line.className = "wb-prompt-sentence";
      const chunks = sObj.template.split("___");
      chunks.forEach((ch, idx) => {
        line.appendChild(document.createTextNode(ch));
        if (idx < sObj.answers.length) {
          const inp = document.createElement("input");
          inp.type = "text";
          inp.className = "wb-inline-input";
          inp.dataset.expected = sObj.answers[idx];
          sizeBlankInput(inp, inp.dataset.expected);
          inp.placeholder = "...";
          inp.autocomplete = "off";
          inp.addEventListener("focus", () => { lastFocusedInput = inp; });
          inp.addEventListener("click", () => { lastFocusedInput = inp; });
          inp.addEventListener("input", () => {
            inp.classList.remove("wb-input-ok", "wb-input-err");
          });
          inp.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              verify(false);
            }
          });
          bucket.push(inp);
          line.appendChild(inp);
        }
      });
      box.innerHTML = `<div class="panel-step-badge">${esc(label)}</div>`;
      box.appendChild(line);
      const uk = document.createElement("div");
      uk.className = "sentence-uk";
      uk.textContent = sObj.uk;
      box.appendChild(uk);
      return box;
    };

    const grid = document.createElement("div");
    grid.className = "builder-columns";
    grid.appendChild(buildPairCard("Ситуація А", item.sent_a, inputsA));
    grid.appendChild(buildPairCard("Ситуація Б", item.sent_b, inputsB));
    body.appendChild(grid);

    const allInputs = [...inputsA, ...inputsB];
    lastFocusedInput = allInputs[0] || null;
    if (allInputs.length) {
      body.appendChild(createUmlautBar(() => lastFocusedInput || allInputs[0]));
    }

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="mp-check">Перевірити</button>
      <button type="button" class="btn-secondary" id="mp-show">Показати відповідь</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const summarizeGroup = (label, groupInputs) => {
      let groupOk = true;
      groupInputs.forEach((inp) => {
        const okOne = norm(inp.value) === norm(inp.dataset.expected);
        inp.classList.toggle("wb-input-ok", okOne);
        inp.classList.toggle("wb-input-err", !okOne);
        if (!okOne) groupOk = false;
      });
      return {
        ok: groupOk,
        html: groupOk
          ? `✅ <strong>${label}:</strong> усе правильно!`
          : `❌ <strong>${label}:</strong> виправ підсвічені червоним клітинки`,
      };
    };

    const mpCheckBtn = actions.querySelector("#mp-check");
    const mpShowBtn = actions.querySelector("#mp-show");
    let errorLogged = false;
    let lastLoggedStatus = "";
    let solved = false;
    const verify = (reveal = false) => {
      if (solved && !reveal) return;
      if (reveal) {
        allInputs.forEach((i) => {
          i.value = i.dataset.expected;
          i.classList.add("wb-input-revealed");
          i.classList.remove("wb-input-ok", "wb-input-err");
        });
      }
      const resA = reveal ? { ok: true, html: "" } : summarizeGroup("Ситуація А", inputsA);
      const resB = reveal ? { ok: true, html: "" } : summarizeGroup("Ситуація Б", inputsB);
      const correctCount = allInputs.filter((i) => norm(i.value) === norm(i.dataset.expected)).length;
      const allOk = !reveal && resA.ok && resB.ok;
      const nextStatus = allOk && !reveal ? "passed" : "failed";
      if (!errorLogged || lastLoggedStatus !== nextStatus) {
        const send = async () => {
          const saved = await logAttempt("minimal_pairs", allOk, item.word_lemma, item.grammar_tag, item, reveal, !errorLogged);
          if (saved) { errorLogged = true; lastLoggedStatus = nextStatus; }
          else appendSaveRetryBanner(fb, send);
          return saved;
        };
        send();
      }

      fb.classList.remove("hidden");
      fb.className = `status-box ${allOk || reveal ? "" : "error"}`;
      if (!allOk && !reveal) {
        fb.innerHTML = `
          <div><strong>Результат: ${correctCount} із ${allInputs.length} пропусків правильно.</strong></div>
          <div style="margin-top:6px;">${resA.html}</div>
          <div>${resB.html}</div>
          <div style="margin-top:4px;">Спробуй виправити червоні поля ще раз або натисни «Показати відповідь».</div>
        `;
        return;
      }

      solved = true;
      mpCheckBtn.disabled = true;
      mpShowBtn.disabled = true;
      if (allOk) wb.canAdvanceOnEnter = true;

      fb.innerHTML = `
        <div><strong>${allOk ? "✅ Обидва речення правильні!" : "👁 Еталон контрасту:"}</strong></div>
        <div style="margin-top:8px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="audio-chip" id="mp-speak-a" title="Озвучити Ситуацію А">🔊</button>
          <span>🅰 <b>${esc(item.sent_a.full_de)}</b></span>
        </div>
        <div style="margin-top:4px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="audio-chip" id="mp-speak-b" title="Озвучити Ситуацію Б">🔊</button>
          <span>🅱 <b>${esc(item.sent_b.full_de)}</b></span>
        </div>
        <div style="margin-top:6px;">💡 ${esc(item.note)}</div>
      `;
      fb.querySelector("#mp-speak-a").addEventListener("click", () => {
        window.DuApp.playSingleTTS(item.sent_a.full_de, "de", false, false);
      });
      fb.querySelector("#mp-speak-b").addEventListener("click", () => {
        window.DuApp.playSingleTTS(item.sent_b.full_de, "de", false, false);
      });
    };
    actions.querySelector("#mp-check").addEventListener("click", () => verify(false));
    actions.querySelector("#mp-show").addEventListener("click", () => verify(true));
    focusInputSafely(allInputs[0]);
  }

  // 13. Мікро-історії тижня (Story Pack)
  function renderStoryPack(body, item) {
    const storyWords = wb.storyMode === "cloze"
      ? deterministicShuffle(item.target_words || [], `${item.id || item.title}:cloze`)
      : (item.target_words || []);
    const wordsLabel = wb.storyMode === "cloze"
      ? "Банк слів сюжету (початкові форми):"
      : "Слова сюжету:";
    body.innerHTML = `
      <div class="wb-header-bar">
        <div>
          <h3>📖 ${esc(item.title)}</h3>
          <div style="margin-top:6px;">${wordsLabel} ${storyWords.map((w) => `<span class="grammar-tag-pill">${esc(w)}</span>`).join(" ")}</div>
        </div>
        <div class="subtabs-strip compact">
          <button type="button" class="subtab-pill ${wb.storyMode === "read" ? "active" : ""}" id="st-mode-read">🎧 Читання &amp; Озвучка</button>
          <button type="button" class="subtab-pill ${wb.storyMode === "cloze" ? "active" : ""}" id="st-mode-cloze">✍️ Сюжетні пропуски</button>
        </div>
      </div>
    `;
    body.querySelector("#st-mode-read").addEventListener("click", () => { wb.storyMode = "read"; renderActiveExercise(); });
    body.querySelector("#st-mode-cloze").addEventListener("click", () => { wb.storyMode = "cloze"; renderActiveExercise(); });

    const storyBox = document.createElement("div");
    storyBox.className = "wb-story-box";
    const inputs = [];
    let lastFocusedInput = null;

    item.sentences.forEach((s) => {
      const p = document.createElement("div");
      p.className = "wb-story-line";
      if (wb.storyMode === "read") {
        const highlighted = esc(s.de).replace(
          new RegExp(`\\b(${esc(s.gap_word)})\\b`, "i"),
          `<mark class="vowel-shift">$1</mark>`
        );
        p.innerHTML = `
          <div class="wb-story-de">${highlighted} <button type="button" class="audio-chip" data-say="${esc(s.de)}">🔊</button></div>
          <div class="sentence-uk">${esc(s.uk)}</div>
        `;
      } else {
        const parts = s.de.split(s.gap_word);
        const deLine = document.createElement("div");
        deLine.className = "wb-story-de";
        deLine.appendChild(document.createTextNode(parts[0] || ""));
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "wb-inline-input";
        inp.placeholder = "...";
        inp.dataset.expected = s.gap_word;
        sizeBlankInput(inp, s.gap_word);
        inp.autocomplete = "off";
        inp.addEventListener("focus", () => { lastFocusedInput = inp; });
        inp.addEventListener("click", () => { lastFocusedInput = inp; });
        inp.addEventListener("input", () => inp.classList.remove("wb-input-ok", "wb-input-err"));
        inputs.push(inp);
        deLine.appendChild(inp);
        deLine.appendChild(document.createTextNode(parts.slice(1).join(s.gap_word) || ""));
        p.appendChild(deLine);
        const ukLine = document.createElement("div");
        ukLine.className = "sentence-uk";
        ukLine.textContent = s.uk;
        p.appendChild(ukLine);
      }
      storyBox.appendChild(p);
    });
    body.appendChild(storyBox);

    storyBox.querySelectorAll("[data-say]").forEach((btn) => {
      btn.addEventListener("click", () => window.DuApp.playSingleTTS(btn.dataset.say, "de", false, false));
    });

    if (wb.storyMode === "read") {
      const playAll = document.createElement("button");
      playAll.type = "button";
      playAll.className = "btn-primary";
      playAll.textContent = "▶ Прослухати всю мікро-історію цілком";
      playAll.addEventListener("click", () => {
        const fullText = item.sentences.map((s) => s.de).join(" ");
        window.DuApp.playSingleTTS(fullText, "de", false, false);
      });
      body.appendChild(playAll);
    } else {
      lastFocusedInput = inputs[0] || null;
      if (inputs.length) {
        body.appendChild(createUmlautBar(() => lastFocusedInput || inputs[0]));
      }

      const actions = document.createElement("div");
      actions.className = "form-actions";
      const checkBtn = document.createElement("button");
      checkBtn.type = "button";
      checkBtn.className = "btn-primary";
      checkBtn.textContent = "Перевірити";
      const showBtn = document.createElement("button");
      showBtn.type = "button";
      showBtn.className = "btn-secondary";
      showBtn.textContent = "Показати відповідь";
      actions.appendChild(checkBtn);
      actions.appendChild(showBtn);

      const fb = document.createElement("div");
      fb.className = "status-box hidden";

      let errorLogged = false;
      let lastLoggedStatus = "";
      let solved = false;
      const checkStory = () => {
        if (solved) return;
        let correct = 0;
        inputs.forEach((inp) => {
          const ok = norm(inp.value) === norm(inp.dataset.expected);
          if (ok) correct++;
          inp.classList.remove("wb-input-revealed");
          inp.classList.toggle("wb-input-ok", ok);
          inp.classList.toggle("wb-input-err", !ok);
        });
        const allOk = correct === inputs.length;
        const nextStatus = allOk ? "passed" : "failed";
        if (!errorLogged || lastLoggedStatus !== nextStatus) {
          const send = async () => {
            const saved = await logAttempt("story_pack", allOk, "", "Мікро-історія", item, false, !errorLogged);
            if (saved) { errorLogged = true; lastLoggedStatus = nextStatus; }
            else appendSaveRetryBanner(fb, send);
            return saved;
          };
          send();
        }
        if (allOk) {
          solved = true;
          checkBtn.disabled = true;
          showBtn.disabled = true;
          wb.canAdvanceOnEnter = true;
        }
        fb.classList.remove("hidden");
        fb.className = `status-box ${allOk ? "" : "error"}`;
        fb.textContent =
          allOk
            ? `✅ Усі ${inputs.length} слів у сюжеті правильні! (Enter → далі)`
            : `Результат: ${correct} із ${inputs.length} слів правильно. Виправ підсвічені червоним або натисни «Показати відповідь».`;
      };

      inputs.forEach((inp) => {
        inp.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            e.stopPropagation();
            if (solved && wb.canAdvanceOnEnter) {
              wb.canAdvanceOnEnter = false;
              stepItem(1);
            } else {
              checkStory();
            }
          }
        });
      });

      checkBtn.addEventListener("click", checkStory);

      showBtn.addEventListener("click", () => {
        if (!solved && lastLoggedStatus !== "failed") {
          const send = async () => {
            const saved = await logAttempt("story_pack", false, "", "Мікро-історія", item, true, !errorLogged);
            if (saved) { errorLogged = true; lastLoggedStatus = "failed"; }
            else appendSaveRetryBanner(fb, send);
            return saved;
          };
          send();
        }
        solved = true;
        checkBtn.disabled = true;
        showBtn.disabled = true;
        inputs.forEach((inp) => {
          inp.value = inp.dataset.expected;
          inp.classList.add("wb-input-revealed");
          inp.classList.remove("wb-input-ok", "wb-input-err");
        });
        fb.classList.remove("hidden");
        fb.className = "status-box";
        fb.textContent = "👁 Еталонні форми підставлено у всі пропуски.";
      });

      body.appendChild(actions);
      body.appendChild(fb);
      focusInputSafely(inputs[0]);
    }
  }

  // 14. Синоніми та відтінки значення — уніфікований інтерфейс, як у 1–3 Cloze
  function renderSynonymNuance(body, item) {
    const parts = String(item.prompt_de || "").split(/\[\s*___\s*\]|___/);
    const sentBox = document.createElement("div");
    sentBox.className = "wb-prompt-sentence";
    sentBox.appendChild(document.createTextNode(parts[0] || ""));

    const inp = document.createElement("input");
    inp.type = "text";
    inp.className = "wb-inline-input";
    inp.placeholder = "...";
    inp.autocomplete = "off";
    sizeBlankInput(inp, item.answer);
    inp.addEventListener("input", () => {
      inp.classList.remove("wb-input-ok", "wb-input-err");
    });
    sentBox.appendChild(inp);
    sentBox.appendChild(document.createTextNode(parts.slice(1).join("___") || ""));
    body.appendChild(sentBox);

    const ukEl = document.createElement("div");
    ukEl.className = "sentence-uk";
    ukEl.innerHTML = `${esc(item.uk)} <span class="vdb-form-chip">${esc(item.cluster_title)}</span>`;
    body.appendChild(ukEl);

    if (item.context_hint) {
      const ctxEl = document.createElement("div");
      ctxEl.className = "panel-hint";
      ctxEl.style.marginTop = "4px";
      ctxEl.textContent = `💡 Контекст: ${item.context_hint}`;
      body.appendChild(ctxEl);
    }

    const choicesWrap = document.createElement("div");
    choicesWrap.className = "wb-choices-row";
    const shuffledOptions = deterministicShuffle(item.options || [], item.id || item.prompt_de);

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="wb-syn-check">Перевірити</button>
      <button type="button" class="btn-secondary" id="wb-syn-show">Показати відповідь</button>
    `;

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    const nuanceBox = document.createElement("div");
    nuanceBox.className = "wb-nuance-table hidden";

    const checkBtn = actions.querySelector("#wb-syn-check");
    const showBtn = actions.querySelector("#wb-syn-show");
    let synErrorLogged = false;
    let synLastStatus = "";
    let synSolved = false;

    const evaluateSyn = (revealOnly = false, clickedChip = null) => {
      if (synSolved && !revealOnly) return;
      const ok = !revealOnly && norm(inp.value) === norm(item.answer);
      const nextStatus = ok && !revealOnly ? "passed" : "failed";

      inp.classList.toggle("wb-input-ok", ok && !revealOnly);
      inp.classList.toggle("wb-input-revealed", revealOnly);
      inp.classList.toggle("wb-input-err", !ok && !revealOnly);

      if (clickedChip && !ok && !revealOnly) {
        clickedChip.classList.add("wb-input-err");
      }

      if (!synErrorLogged || synLastStatus !== nextStatus) {
        const send = async () => {
          const logErr = !synErrorLogged;
          const saved = await logAttempt(
            "synonyms_nuance",
            ok,
            item.answer,
            `Синоніми: ${item.cluster_title}`,
            item,
            revealOnly,
            logErr,
            { sameScreenRetry: !logErr && ok && !revealOnly }
          );
          if (saved) {
            synErrorLogged = true;
            synLastStatus = nextStatus;
            const hl = fb.querySelector("#wb-syn-headline");
            if (hl && saved.resolution_state === "fixed_same_screen") {
              hl.textContent = "✔ Виправлено! Перевіримо ще раз без підказок пізніше:";
            }
          } else {
            appendSaveRetryBanner(fb, send);
          }
          return Boolean(saved);
        };
        send();
      }

      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || revealOnly ? "" : "error"}`;

      if (!ok && !revealOnly) {
        fb.innerHTML = `<div><strong>❌ Не зовсім підходить у цьому контексті — обери інший синонім або впиши свій варіант.</strong></div>`;
        return;
      }

      synSolved = true;
      checkBtn.disabled = true;
      showBtn.disabled = true;
      inp.value = item.answer;
      if (ok) wb.canAdvanceOnEnter = true;

      choicesWrap.querySelectorAll(".wb-choice-chip").forEach((b) => {
        b.disabled = true;
        if (norm(b.textContent) === norm(item.answer)) {
          b.classList.remove("wb-input-err");
          b.classList.add(revealOnly ? "wb-input-revealed" : "wb-input-ok");
        }
      });

      const enterHint = ok ? ` <span class="panel-hint">(Enter → далі)</span>` : "";
      fb.innerHTML = `
        <div><strong id="wb-syn-headline">${ok ? "✅ Точно в ціль!" : "👁 Еталон:"}</strong>${enterHint}</div>
        <div style="margin-top:6px; font-size:16px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="audio-chip" id="wb-syn-speak" title="Озвучити речення">🔊</button>
          <strong>${esc(item.full_de)}</strong>
        </div>
        <div style="margin-top:4px;">💡 ${esc(item.explanation)}</div>
      `;
      fb.querySelector("#wb-syn-speak")?.addEventListener("click", () => {
        window.DuApp.playSingleTTS(item.full_de, "de", false, false);
      });
      if (isAutoSpeakEnabled()) {
        window.DuApp.playSingleTTS(item.full_de, "de", false, false);
      }

      if (item.nuances && item.nuances.length) {
        nuanceBox.innerHTML = `
          <div class="wb-nuance-title">🔍 Різниця відтінків у цьому кластері:</div>
          <ul class="complexity-list">
            ${item.nuances.map((n) => `<li><strong>${esc(n.word)}</strong> — ${esc(n.note)}</li>`).join("")}
          </ul>
        `;
        nuanceBox.classList.remove("hidden");
      }
    };

    shuffledOptions.forEach((opt) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "wb-choice-chip";
      btn.textContent = opt;
      btn.addEventListener("click", () => {
        if (synSolved) return;
        inp.value = opt;
        evaluateSyn(false, btn);
      });
      choicesWrap.appendChild(btn);
    });

    checkBtn.addEventListener("click", () => evaluateSyn(false));
    showBtn.addEventListener("click", () => evaluateSyn(true));
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        if (synSolved && wb.canAdvanceOnEnter) {
          wb.canAdvanceOnEnter = false;
          stepItem(1);
        } else {
          evaluateSyn(false);
        }
      }
    });

    body.appendChild(choicesWrap);
    body.appendChild(actions);
    body.appendChild(fb);
    body.appendChild(nuanceBox);
    focusInputSafely(inp);
  }

  function initWorkbenchEvents() {
    const catSel = document.getElementById("wb-category-filter");
    const ladChk = document.getElementById("wb-ladder-check");
    const smartChk = document.getElementById("wb-smart-check");
    if (catSel) {
      catSel.addEventListener("change", () => {
        wb.category = catSel.value;
        wb.idxByKey = {};
        saveWbPositions(wb.idxByKey);
        loadWorkbenchData();
      });
    }
    if (ladChk) {
      ladChk.addEventListener("change", () => {
        wb.ladder = ladChk.checked;
        wb.idxByKey = {};
        saveWbPositions(wb.idxByKey);
        loadWorkbenchData();
      });
    }
    if (smartChk) {
      smartChk.checked = wb.smart;
      smartChk.addEventListener("change", () => {
        wb.smart = smartChk.checked;
        wb.idxByKey = {};
        saveWbPositions(wb.idxByKey);
        loadWorkbenchData();
      });
    }
    ["wb-autospeak-check", "gl-autospeak-check"].forEach((id) => {
      const chk = document.getElementById(id);
      if (chk) {
        chk.checked = isAutoSpeakEnabled();
        chk.addEventListener("change", () => setAutoSpeakEnabled(chk.checked));
      }
    });

    // Повторний Enter після правильної відповіді одразу переходить до наступного речення
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
      const wbView = document.getElementById("workbench-view");
      if (!wbView || wbView.classList.contains("hidden")) return;
      if (!wb.canAdvanceOnEnter) return;
      if (e.target && e.target.tagName === "TEXTAREA") return;
      e.preventDefault();
      wb.canAdvanceOnEnter = false;
      stepItem(1);
    });
  }

  async function jumpToItem(exerciseKey, itemKey) {
    wb.category = "all";
    const catSel = document.getElementById("wb-category-filter");
    if (catSel) catSel.value = "all";
    wb.vanishingStep = 0;
    wb.zoomStep = 0;
    wb.orderPicked = [];
    await loadWorkbenchData(exerciseKey, itemKey);
  }

  window.DuApp.workbench = {
    init: initWorkbenchEvents,
    load: loadWorkbenchData,
    syncCategories: syncCategoriesDropdown,
    jumpToItem,
  };
})();
