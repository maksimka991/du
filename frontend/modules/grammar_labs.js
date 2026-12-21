/* ==========================================================================
   МОДУЛЬ 2: ГРАМАТИЧНІ РОЗДІЛИ (9 тем × 5 підвкладок-вправ у кожній)
   ========================================================================== */
window.DuApp = window.DuApp || {};

(function () {
  const gl = {
    modules: [],
    activeSlug: "strong_verbs",
    detail: null,
    activeSubIdx: 0,
    activeItemIdx: 0,
  };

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

  async function loadModulesList() {
    const res = await fetch("/api/grammar/modules");
    const json = await res.json();
    gl.modules = json.modules || [];
    renderModulesSidebar();
    await loadModuleDetail(gl.activeSlug);
  }

  function renderModulesSidebar() {
    const nav = document.getElementById("gl-modules-nav");
    if (!nav) return;
    nav.innerHTML = "";
    gl.modules.forEach((m) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `gl-mod-btn ${gl.activeSlug === m.slug ? "active" : ""}`;
      btn.innerHTML = `
        <div class="gl-mod-title">${esc(m.icon)} ${esc(m.title)}</div>
        <div class="gl-mod-meta">5 підвправ · ${m.matching_user_words_count} твоїх слів</div>
      `;
      btn.addEventListener("click", () => {
        gl.activeSlug = m.slug;
        gl.activeSubIdx = 0;
        gl.activeItemIdx = 0;
        renderModulesSidebar();
        loadModuleDetail(m.slug);
      });
      nav.appendChild(btn);
    });
  }

  async function loadModuleDetail(slug) {
    const res = await fetch(`/api/grammar/modules/${encodeURIComponent(slug)}`);
    if (!res.ok) return;
    gl.detail = await res.json();
    renderModuleHeader();
    renderSubExerciseTabs();
    renderCurrentDrill();
    renderMatchingUserWords();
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
      btn.innerHTML = `${esc(sub.title)} <span class="pill-count">${sub.items.length}</span>`;
      btn.addEventListener("click", () => {
        gl.activeSubIdx = idx;
        gl.activeItemIdx = 0;
        renderSubExerciseTabs();
        renderCurrentDrill();
      });
      strip.appendChild(btn);
    });
  }

  function renderCurrentDrill() {
    const stage = document.getElementById("gl-stage");
    if (!stage || !gl.detail) return;
    const sub = (gl.detail.sub_exercises || [])[gl.activeSubIdx];
    if (!sub || !sub.items.length) {
      stage.innerHTML = `<p class="panel-hint">Немає завдань у цій підвправі.</p>`;
      return;
    }
    const items = sub.items;
    const idx = ((gl.activeItemIdx % items.length) + items.length) % items.length;
    const item = items[idx];

    stage.innerHTML = `
      <div class="wb-ex-header">
        <div>
          <span class="panel-step-badge">${esc(sub.title)}</span>
          <p class="panel-hint" style="margin-top:4px;">${esc(sub.description)}</p>
        </div>
        <div class="wb-ex-nav">
          <button type="button" class="btn-secondary btn-sm" id="gl-prev">←</button>
          <span class="wb-counter-pill">${idx + 1} / ${items.length}</span>
          <button type="button" class="btn-secondary btn-sm" id="gl-next">→</button>
        </div>
      </div>

      <div class="wb-prompt-sentence">${esc(item.prompt)}</div>
      <div class="sentence-uk">🇺🇦 ${esc(item.uk)}</div>

      <div class="wb-choices-row" id="gl-choices"></div>

      <div class="umlaut-bar" id="gl-umlaut-bar"></div>

      <div class="wb-input-inline-row">
        <input type="text" id="gl-manual-input" class="control-input" placeholder="Або впиши відповідь вручну і натисни Enter..." autocomplete="off" />
        <button type="button" class="btn-primary" id="gl-check-btn">Перевірити</button>
        <button type="button" class="btn-secondary" id="gl-show-btn">Показати відповідь</button>
      </div>

      <div id="gl-feedback" class="status-box hidden"></div>
    `;

    const choicesBox = stage.querySelector("#gl-choices");
    const umlautBox = stage.querySelector("#gl-umlaut-bar");
    const manualInp = stage.querySelector("#gl-manual-input");
    const fb = stage.querySelector("#gl-feedback");

    ["ä", "ö", "ü", "ß", "Ä", "Ö", "Ü"].forEach((ch) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "umlaut-btn";
      b.textContent = ch;
      b.addEventListener("mousedown", (e) => e.preventDefault());
      b.addEventListener("click", () => {
        const start = manualInp.selectionStart ?? manualInp.value.length;
        const end = manualInp.selectionEnd ?? manualInp.value.length;
        manualInp.value = manualInp.value.slice(0, start) + ch + manualInp.value.slice(end);
        manualInp.classList.remove("wb-input-ok", "wb-input-err");
        manualInp.focus();
        manualInp.setSelectionRange(start + 1, start + 1);
      });
      umlautBox.appendChild(b);
    });

    manualInp.addEventListener("input", () => {
      manualInp.classList.remove("wb-input-ok", "wb-input-err");
    });

    const buildFullSentence = () => {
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

    const evaluate = (givenVal, clickedChip = null, revealOnly = false) => {
      const ok = !revealOnly && norm(givenVal) === norm(item.answer);
      if (!revealOnly) {
        fetch("/api/exercises/attempt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            exercise_type: `grammar:${gl.activeSlug}:${sub.slug}`,
            is_correct: ok,
            module_slug: gl.activeSlug,
            grammar_tag: sub.title,
          }),
        }).catch(() => {});
      }

      manualInp.classList.toggle("wb-input-ok", ok || revealOnly);
      manualInp.classList.toggle("wb-input-err", !ok && !revealOnly);

      if (clickedChip && !ok && !revealOnly) {
        clickedChip.classList.add("wb-input-err");
      }

      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || revealOnly ? "" : "error"}`;

      if (!ok && !revealOnly) {
        fb.innerHTML = `<div><strong>❌ Не зовсім — спробуй інший варіант або натисни «Показати відповідь».</strong></div>`;
        return;
      }

      manualInp.value = item.answer;
      choicesBox.querySelectorAll(".wb-choice-chip").forEach((b) => {
        b.disabled = true;
        if (norm(b.textContent) === norm(item.answer)) {
          b.classList.remove("wb-input-err");
          b.classList.add("wb-input-ok");
        }
      });

      const spokenFull = buildFullSentence();
      fb.innerHTML = `
        <div><strong>${ok ? "✅ Правильно!" : `👁 Еталон: ${esc(item.answer)}`}</strong></div>
        <div style="margin-top:4px; font-size:16px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="audio-chip" id="gl-speak-ans" title="Озвучити речення">🔊</button>
          <strong>${esc(spokenFull)}</strong>
        </div>
        <div style="margin-top:4px;">💡 ${esc(item.note)}</div>
      `;
      fb.querySelector("#gl-speak-ans").addEventListener("click", () => {
        window.DuApp.playSingleTTS(spokenFull, "de", false, false);
      });
      if (ok && window.DuApp.isAutoSpeakEnabled?.()) {
        window.DuApp.playSingleTTS(spokenFull, "de", false, false);
      }
    };

    const rawChoices = item.choices || [];
    const shuffled = window.DuApp.deterministicShuffle
      ? window.DuApp.deterministicShuffle(rawChoices, `${gl.activeSlug}:${sub.slug}:${idx}`)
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
      if (e.key === "Enter") evaluate(manualInp.value, null, false);
    });
    stage.querySelector("#gl-prev").addEventListener("click", () => {
      gl.activeItemIdx = (idx - 1 + items.length) % items.length;
      renderCurrentDrill();
    });
    stage.querySelector("#gl-next").addEventListener("click", () => {
      gl.activeItemIdx = (idx + 1) % items.length;
      renderCurrentDrill();
    });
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

  window.DuApp.grammarLabs = {
    load: loadModulesList,
  };
})();
