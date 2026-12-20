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

      <div class="wb-input-inline-row">
        <input type="text" id="gl-manual-input" class="control-input" placeholder="Або впиши відповідь вручну і натисни Enter..." autocomplete="off" />
        <button type="button" class="btn-primary" id="gl-check-btn">Перевірити</button>
        <button type="button" class="btn-secondary" id="gl-speak-btn">🔊 Озвучити речення</button>
      </div>

      <div id="gl-feedback" class="status-box hidden"></div>
    `;

    const choicesBox = stage.querySelector("#gl-choices");
    const manualInp = stage.querySelector("#gl-manual-input");
    const fb = stage.querySelector("#gl-feedback");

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

    const evaluate = (givenVal) => {
      const ok = norm(givenVal) === norm(item.answer);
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

      const spokenFull = buildFullSentence();
      fb.classList.remove("hidden");
      fb.className = `status-box ${ok ? "" : "error"}`;
      fb.innerHTML = `
        <div><strong>${ok ? "✅ Правильно!" : `❌ Правильна відповідь: ${esc(item.answer)}`}</strong></div>
        <div style="margin-top:4px; font-size:16px;">🇩🇪 <strong>${esc(spokenFull)}</strong></div>
        <div style="margin-top:4px;">💡 ${esc(item.note)}</div>
      `;
      if (ok) {
        window.DuApp.playSingleTTS(spokenFull, "de", false, false);
      }
    };

    (item.choices || []).forEach((ch) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "wb-choice-chip";
      chip.textContent = ch;
      chip.addEventListener("click", () => {
        manualInp.value = ch;
        evaluate(ch);
      });
      choicesBox.appendChild(chip);
    });

    stage.querySelector("#gl-check-btn").addEventListener("click", () => evaluate(manualInp.value));
    manualInp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") evaluate(manualInp.value);
    });
    stage.querySelector("#gl-speak-btn").addEventListener("click", () => {
      window.DuApp.playSingleTTS(buildFullSentence(), "de", false, false);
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
