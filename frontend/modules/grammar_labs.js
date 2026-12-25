/* ==========================================================================
   МОДУЛЬ 2: ГРАМАТИЧНІ РОЗДІЛИ (10 тем × 5 підвкладок-вправ у кожній)
   ========================================================================== */
window.DuApp = window.DuApp || {};

(function () {
  const GL_POS_KEY = "du_gl_position_v1";
  const savedGl = (() => {
    try { return JSON.parse(localStorage.getItem(GL_POS_KEY) || "{}") || {}; } catch { return {}; }
  })();
  function persistGlPos() {
    try {
      localStorage.setItem(GL_POS_KEY, JSON.stringify({
        activeSlug: gl.activeSlug,
        activeSubIdx: gl.activeSubIdx,
        activeItemIdx: gl.activeItemIdx,
      }));
    } catch (_) {}
  }

  const gl = {
    modules: [],
    activeSlug: savedGl.activeSlug || "strong_verbs",
    detail: null,
    activeSubIdx: Number(savedGl.activeSubIdx || 0),
    activeItemIdx: Number(savedGl.activeItemIdx || 0),
    detailReqId: 0,
    smart: true,
    inited: false,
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

  async function loadModulesList(keepSelection = false) {
    if (!gl.inited) {
      gl.inited = true;
      const smartChk = document.getElementById("gl-smart-check");
      if (smartChk) {
        smartChk.checked = gl.smart;
        smartChk.addEventListener("change", () => {
          gl.smart = smartChk.checked;
          gl.activeItemIdx = 0;
          persistGlPos();
          loadModuleDetail(gl.activeSlug);
        });
      }
      document.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
        const glView = document.getElementById("grammar-labs-view");
        if (!glView || glView.classList.contains("hidden")) return;
        if (!gl.canAdvanceOnEnter) return;
        if (e.target && e.target.tagName === "TEXTAREA") return;
        e.preventDefault();
        gl.canAdvanceOnEnter = false;
        const nextBtn = document.getElementById("gl-next");
        if (nextBtn && !nextBtn.disabled) nextBtn.click();
      });
    }
    try {
      const res = await fetch("/api/grammar/modules");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      gl.modules = json.modules || [];
      if (gl.modules.length && !gl.modules.some((m) => m.slug === gl.activeSlug)) {
        gl.activeSlug = gl.modules[0].slug;
        gl.activeSubIdx = 0;
        gl.activeItemIdx = 0;
        persistGlPos();
      }
      renderModulesSidebar();
      if (!keepSelection) {
        await loadModuleDetail(gl.activeSlug);
      }
    } catch (err) {
      if (!keepSelection) {
        const stage = document.getElementById("gl-stage");
        if (stage) {
          stage.innerHTML = `<div class="status-box error">⚠️ Не вдалося завантажити граматичні розділи (${esc(err.message)}).</div>`;
        }
      }
    }
  }

  function renderModulesSidebar() {
    const nav = document.getElementById("gl-modules-nav");
    if (!nav) return;
    const totalModules = gl.modules.length || 10;
    const startedModules = gl.modules.filter(
      (m) => Number(m.passed_items || 0) + Number(m.failed_items || 0) > 0
    ).length;
    const topProgress = document.getElementById("gl-topics-progress");
    if (topProgress) {
      topProgress.textContent = `Опрацьовано тем: ${startedModules} з ${totalModules}`;
    }
    nav.innerHTML = "";
    gl.modules.forEach((m) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `gl-mod-btn ${gl.activeSlug === m.slug ? "active" : ""}`;
      const failBadge = m.failed_items > 0 ? ` · <span class="pill-fail-badge">🔴 ${m.failed_items}</span>` : "";
      const progText = `✅ ${m.passed_items || 0}/${m.total_items || 0}`;
      btn.innerHTML = `
        <div class="gl-mod-title">${esc(m.icon)} ${esc(m.title)}</div>
        <div class="gl-mod-meta">${progText}${failBadge} · ${m.matching_user_words_count} слів</div>
      `;
      btn.addEventListener("click", () => {
        gl.activeSlug = m.slug;
        gl.activeSubIdx = 0;
        gl.activeItemIdx = 0;
        persistGlPos();
        renderModulesSidebar();
        loadModuleDetail(m.slug);
      });
      nav.appendChild(btn);
    });
  }

  async function loadModuleDetail(slug, targetSubSlug = null, targetItemKey = null) {
    const reqId = ++gl.detailReqId;
    try {
      const res = await fetch(`/api/grammar/modules/${encodeURIComponent(slug)}?smart=${gl.smart ? "true" : "false"}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (reqId !== gl.detailReqId) return;
      gl.detail = data;
      if (targetSubSlug) {
        const sIdx = (gl.detail.sub_exercises || []).findIndex((s) => s.slug === targetSubSlug);
        if (sIdx >= 0) gl.activeSubIdx = sIdx;
      }
      const subsList = gl.detail.sub_exercises || [];
      gl.activeSubIdx = subsList.length ? Math.max(0, Math.min(gl.activeSubIdx, subsList.length - 1)) : 0;
      if (targetItemKey) {
        const sub = subsList[gl.activeSubIdx];
        const iIdx = (sub?.items || []).findIndex((it) => it.item_key === targetItemKey);
        if (iIdx >= 0) gl.activeItemIdx = iIdx;
      }
      const curItems = subsList[gl.activeSubIdx]?.items || [];
      gl.activeItemIdx = curItems.length ? Math.max(0, Math.min(gl.activeItemIdx, curItems.length - 1)) : 0;
      persistGlPos();
      renderModuleHeader();
      renderSubExerciseTabs();
      renderCurrentDrill();
      renderMatchingUserWords();
    } catch (err) {
      if (reqId !== gl.detailReqId) return;
      const stage = document.getElementById("gl-stage");
      if (stage) {
        stage.innerHTML = `<div class="status-box error">⚠️ Не вдалося завантажити розділ (${esc(err.message)}).</div>`;
      }
    }
  }

  function renderModuleHeader() {
    const box = document.getElementById("gl-module-header");
    if (!box || !gl.detail) return;
    box.innerHTML = `
      <h2>${esc(gl.detail.icon)} ${esc(gl.detail.title)}</h2>
      <p>${esc(gl.detail.rule_summary)}</p>
    `;
  }

  function renderSubExerciseTabs() {
    const strip = document.getElementById("gl-subtabs");
    if (!strip || !gl.detail) return;
    strip.innerHTML = "";
    (gl.detail.sub_exercises || []).forEach((sub, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `subtab-pill ${idx === gl.activeSubIdx ? "active" : ""}`;
      btn.innerHTML = `${esc(sub.title)} <span class="pill-count">${sub.items.length}</span>${sub.failed_items > 0 ? ` <span class="pill-fail-badge">🔴 ${sub.failed_items}</span>` : ""}`;
      btn.addEventListener("click", () => {
        gl.activeSubIdx = idx;
        gl.activeItemIdx = 0;
        persistGlPos();
        renderSubExerciseTabs();
        renderCurrentDrill();
      });
      strip.appendChild(btn);
    });
  }

  function renderCurrentDrill() {
    gl.canAdvanceOnEnter = false;
    const stage = document.getElementById("gl-stage");
    if (!stage || !gl.detail) return;
    const sub = (gl.detail.sub_exercises || [])[gl.activeSubIdx];
    if (!sub || !sub.items.length) {
      stage.innerHTML = `<p class="panel-hint">Немає завдань у цій підвправі.</p>`;
      return;
    }
    const items = sub.items;
    const idx = Math.max(0, Math.min(gl.activeItemIdx, items.length - 1));
    gl.activeItemIdx = idx;
    const item = items[idx];

    stage.innerHTML = `
      <div class="wb-ex-header">
        <div>
          <span class="panel-step-badge">${esc(sub.title)}</span>
          <p class="panel-hint" style="margin-top:4px;">${esc(sub.description)}</p>
        </div>
        <div class="wb-ex-nav">
          <span id="gl-item-status-slot">${statusBadgeHtml(item.progress)}</span>
          <button type="button" class="btn-secondary btn-sm" id="gl-prev" ${idx <= 0 ? "disabled" : ""}>← Попереднє</button>
          <span class="wb-counter-pill">${idx + 1} / ${items.length}</span>
          <button type="button" class="btn-secondary btn-sm" id="gl-next" ${idx >= items.length - 1 ? "disabled" : ""}>Наступне →</button>
        </div>
      </div>

      <div class="wb-prompt-sentence">${esc(item.prompt)}</div>
      <div class="sentence-uk">🇺🇦 ${esc(item.uk)}</div>

      <div class="wb-choices-row" id="gl-choices"></div>

      <div id="gl-umlaut-slot"></div>

      <div class="wb-input-inline-row">
        <input type="text" id="gl-manual-input" class="control-input" placeholder="Впиши відповідь і натисни Enter..." autocomplete="off" />
        <button type="button" class="btn-primary" id="gl-check-btn">Перевірити</button>
        <button type="button" class="btn-secondary" id="gl-show-btn">Показати відповідь</button>
      </div>

      <div id="gl-feedback" class="status-box hidden"></div>
    `;

    const choicesBox = stage.querySelector("#gl-choices");
    const umlautSlot = stage.querySelector("#gl-umlaut-slot");
    const manualInp = stage.querySelector("#gl-manual-input");
    const fb = stage.querySelector("#gl-feedback");

    if (window.DuApp.createUmlautBar) {
      umlautSlot.replaceWith(window.DuApp.createUmlautBar(manualInp));
    }

    manualInp.addEventListener("input", () => {
      manualInp.classList.remove("wb-input-ok", "wb-input-err");
    });

    const buildFullSentence = () => {
      if (item.full_de) return item.full_de;
      let cleanPrompt = item.prompt.includes("→") ? item.prompt.split("→").pop().trim() : item.prompt;
      if (cleanPrompt.includes(":")) {
        const afterColon = cleanPrompt.split(":").slice(1).join(":").trim();
        if (afterColon.includes("___")) cleanPrompt = afterColon;
      }
      cleanPrompt = cleanPrompt.replace(/\([^)]*\)/g, "").replace(/\s{2,}/g, " ");
      if (item.answer.includes("...")) {
        const [a1, a2] = item.answer.split("...").map((s) => s.trim());
        return cleanPrompt.replace("___", a1).replace("___", a2 === "—" ? "" : a2);
      }
      if (item.answer.includes(" / ")) {
        const [a1, a2] = item.answer.split(" / ").map((s) => s.trim());
        return cleanPrompt.replace("___", a1).replace("___", a2);
      }
      return cleanPrompt.replace(/___(\s*___)?/, item.answer);
    };

    const checkBtn = stage.querySelector("#gl-check-btn");
    const showBtn = stage.querySelector("#gl-show-btn");
    let errorLogged = false;
    let lastLoggedStatus = "";
    let solved = false;
    let attemptSeq = 0;
    let isSubmitting = false;

    const evaluate = async (givenVal, clickedChip = null, revealOnly = false, forceRetry = false) => {
      if ((solved && !revealOnly && !forceRetry) || isSubmitting) return;
      const ok = !revealOnly && norm(givenVal) === norm(item.answer);
      const nextStatus = ok && !revealOnly ? "passed" : "failed";

      // Одразу показуємо фідбек (без затримки мережі)
      manualInp.classList.toggle("wb-input-ok", ok);
      manualInp.classList.toggle("wb-input-revealed", revealOnly);
      manualInp.classList.toggle("wb-input-err", !ok && !revealOnly);

      if (clickedChip && !ok && !revealOnly) {
        clickedChip.classList.add("wb-input-err");
      }

      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || revealOnly ? "" : "error"}`;

      if (!ok && !revealOnly) {
        fb.innerHTML = `<div><strong>❌ Не зовсім — спробуй інший варіант або натисни «Показати відповідь».</strong></div>`;
      } else {
        solved = true;
        if (checkBtn) checkBtn.disabled = true;
        if (showBtn) showBtn.disabled = true;
        if (ok) gl.canAdvanceOnEnter = true;
        manualInp.value = item.answer;
        choicesBox.querySelectorAll(".wb-choice-chip").forEach((b) => {
          b.disabled = true;
          if (norm(b.textContent) === norm(item.answer)) {
            b.classList.remove("wb-input-err");
            b.classList.add(revealOnly ? "wb-input-revealed" : "wb-input-ok");
          }
        });
        const spokenFull = buildFullSentence();
        fb.innerHTML = `
          <div><strong id="gl-feedback-headline">${ok ? "✅ Правильно!" : `👁 Еталон: ${esc(item.answer)}`}</strong>${ok ? ` <span class="panel-hint">(Enter → далі)</span>` : ""}</div>
          <div style="margin-top:4px; font-size:16px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            <button type="button" class="audio-chip" id="gl-speak-ans" title="Озвучити речення">🔊</button>
            <strong>${esc(spokenFull)}</strong>
          </div>
          <div style="margin-top:4px;">💡 ${esc(item.note)}</div>
        `;
        fb.querySelector("#gl-speak-ans")?.addEventListener("click", () => {
          window.DuApp.playSingleTTS(spokenFull, "de", false, false);
        });
        if (ok && window.DuApp.isAutoSpeakEnabled?.()) {
          window.DuApp.playSingleTTS(spokenFull, "de", false, false);
        }
      }

      const shouldLog = !errorLogged || lastLoggedStatus !== nextStatus;
      if (!shouldLog) return;

      const logErr = !errorLogged;
      const seq = ++attemptSeq;
      isSubmitting = true;
      if (checkBtn) checkBtn.disabled = true;
      try {
        const resp = await fetch("/api/exercises/attempt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            exercise_type: `grammar:${gl.activeSlug}:${sub.slug}`,
            is_correct: ok,
            module_slug: gl.activeSlug,
            grammar_tag: sub.title,
            item_key: item.item_key || "",
            revealed: Boolean(revealOnly),
            log_error: logErr,
            same_screen_retry: !logErr && ok && !revealOnly,
          }),
        });
        if (seq !== attemptSeq) return;
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json().catch(() => ({}));
        const itemState = data?.item_state || null;
        errorLogged = true;
        lastLoggedStatus = nextStatus;

        const prevStatus = item.progress?.status || "new";
        const actualStatus = itemState?.status || nextStatus;
        const actualNeedsReview =
          itemState && typeof itemState.needs_review !== "undefined"
            ? Boolean(itemState.needs_review)
            : actualStatus === "failed";
        item.progress = {
          ...(item.progress || {}),
          status: actualStatus,
          needs_review: actualNeedsReview,
          resolution_state: itemState?.resolution_state || item.progress?.resolution_state || "none",
        };
        const hl = fb.querySelector("#gl-feedback-headline");
        if (hl && itemState?.resolution_state === "fixed_same_screen") {
          hl.textContent = "✔ Виправлено! Перевіримо ще раз без підказок пізніше:";
        }
        const slot = stage.querySelector("#gl-item-status-slot");
        if (slot) slot.innerHTML = statusBadgeHtml(item.progress);

        if (prevStatus !== actualStatus) {
          if (prevStatus === "failed") sub.failed_items = Math.max(0, (sub.failed_items || 0) - 1);
          else if (prevStatus === "passed") sub.passed_items = Math.max(0, (sub.passed_items || 0) - 1);
          if (actualStatus === "failed") sub.failed_items = (sub.failed_items || 0) + 1;
          else if (actualStatus === "passed") sub.passed_items = (sub.passed_items || 0) + 1;
          renderSubExerciseTabs();
        }
        loadModulesList(true);
        window.DuApp.refreshReviewBadge?.();
      } catch (_) {
        if (seq !== attemptSeq) return;
        fb.querySelector(".gl-save-warn")?.remove();
        const warn = document.createElement("div");
        warn.className = "gl-save-warn";
        warn.style.marginTop = "6px";
        warn.style.color = "#a61e1e";
        warn.innerHTML = `⚠️ Не вдалося зберегти прогрес на сервері. <button type="button" class="btn-secondary btn-sm">🔄 Повторити збереження</button>`;
        warn.querySelector("button").addEventListener("click", () => {
          warn.remove();
          evaluate(givenVal, clickedChip, revealOnly, true);
        });
        fb.appendChild(warn);
      } finally {
        if (seq === attemptSeq) {
          isSubmitting = false;
          if (!solved && checkBtn) checkBtn.disabled = false;
        }
      }
    };

    const rawChoices = item.choices || [];
    const shuffled = window.DuApp.deterministicShuffle
      ? window.DuApp.deterministicShuffle(rawChoices, item.item_key || `${gl.activeSlug}:${sub.slug}:${idx}`)
      : rawChoices;

    shuffled.forEach((ch) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "wb-choice-chip";
      chip.textContent = ch;
      chip.addEventListener("click", () => {
        manualInp.value = ch;
        evaluate(ch, chip, false);
      });
      choicesBox.appendChild(chip);
    });

    stage.querySelector("#gl-check-btn").addEventListener("click", () => evaluate(manualInp.value, null, false));
    stage.querySelector("#gl-show-btn").addEventListener("click", () => evaluate("", null, true));
    manualInp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        if (solved && gl.canAdvanceOnEnter) {
          gl.canAdvanceOnEnter = false;
          const nextBtn = stage.querySelector("#gl-next");
          if (nextBtn && !nextBtn.disabled) nextBtn.click();
        } else {
          evaluate(manualInp.value, null, false);
        }
      }
    });
    stage.querySelector("#gl-prev").addEventListener("click", () => {
      if (idx <= 0) return;
      gl.activeItemIdx = idx - 1;
      persistGlPos();
      renderCurrentDrill();
    });
    stage.querySelector("#gl-next").addEventListener("click", () => {
      if (idx >= items.length - 1) return;
      gl.activeItemIdx = idx + 1;
      persistGlPos();
      renderCurrentDrill();
    });
    if (window.DuApp.focusInputSafely) {
      window.DuApp.focusInputSafely(manualInp);
    }
  }

  function renderMatchingUserWords() {
    const titleEl = document.getElementById("gl-vocab-drawer-title");
    const chipsEl = document.getElementById("gl-user-words-chips");
    if (!titleEl || !chipsEl || !gl.detail) return;
    const words = gl.detail.user_words || [];
    titleEl.textContent = `Слова з твого словника у цьому розділі (${words.length})`;
    chipsEl.innerHTML = "";
    words.forEach((w) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "audio-chip";
      chip.title = `${w.translation} (клікни для озвучки)`;
      chip.textContent = `🔊 ${w.display_headword} — ${w.translation}`;
      chip.addEventListener("click", () => {
        window.DuApp.playSingleTTS(w.spoken_lemma, "de", false, true);
      });
      chipsEl.appendChild(chip);
    });
  }

  async function jumpToItem(moduleSlug, subSlug, itemKey) {
    gl.activeSlug = moduleSlug;
    gl.activeSubIdx = 0;
    gl.activeItemIdx = 0;
    await loadModulesList(true);
    await loadModuleDetail(moduleSlug, subSlug, itemKey);
  }

  window.DuApp.grammarLabs = {
    load: loadModulesList,
    jumpToItem,
  };
})();
