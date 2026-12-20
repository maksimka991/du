/* ==========================================================================
   МОДУЛЬ 1: КОМБАЙН КОНТЕКСТНИХ ВПРАВ (13 окремих підвкладок + Драбинка)
   ========================================================================== */
window.DuApp = window.DuApp || {};

(function () {
  const EXERCISE_TABS = [
    { key: "cloze_grammar", label: "1 · Cloze: Граматика", desc: "Впиши або обери правильний артикль, займенник або форму дієслова в реченні." },
    { key: "cloze_audio", label: "2 · Аудіо-Cloze", desc: "Прослухай речення і впиши на слух пропущену форму ключового слова." },
    { key: "cloze_collocation", label: "3 · Колокації", desc: "Стійкі пари іменник + дієслово (einen Fehler machen, Pech haben, Bescheid sagen...)." },
    { key: "triple_context", label: "4 · Вгадай за 3 реченнями", desc: "Усі 3 речення без перекладу з прихованим словом у різних формах — виведи слово з контексту!" },
    { key: "order_full", label: "5 · Конструктор Satzklammer", desc: "Збери німецьке речення зі смислових блоків (слідкуй за 2-м місцем і рамкою в кінці)." },
    { key: "order_clause", label: "6 · Хвіст після сполучника", desc: "Перша частина й сполучник (weil, damit, obwohl, dass, wenn) вже є — збери другу частину!" },
    { key: "vanishing", label: "7 · Розчинення речення", desc: "4 кроки запам'ятовування конструкції: Повне → Без рамки → Якорі → По пам'яті." },
    { key: "skeleton", label: "8 · Кістяк речення", desc: "Переклад з української за допомогою словникових початкових форм (усно або чернеткою)." },
    { key: "audio_zoom", label: "9 · Аудіо-зум", desc: "Розуміння на слух сходинками: 1.0x без тексту → 0.8x → Німецький текст → Переклад і розбір." },
    { key: "mini_dialogue", label: "10 · Міні-діалог ⭐", desc: "Жива реакція німецькою на німецьке питання співрозмовника за опорними словами (без УКР!)." },
    { key: "context_remix", label: "11 · Перебудова (Remix)", desc: "Зміни один параметр (множина, особа, час, Wo↔Wohin) і заповни слова, які зазнали змін." },
    { key: "minimal_pairs", label: "12 · Речення-близнюки", desc: "Два схожі речення поруч для розрізнення пар-пасток (liegen/legen, in die/in den, günstig/billig)." },
    { key: "story_pack", label: "13 · Мікро-історії тижня", desc: "Зв'язний сюжет із 8–10 слів разом: режим читання/прослуховування та сюжетні пропуски." },
  ];

  const wb = {
    data: null,
    activeKey: "cloze_grammar",
    idxByKey: {},
    ladder: false,
    category: "all",
    vanishingStep: 0,
    zoomStep: 0,
    storyMode: "read", // "read" | "cloze"
    orderPicked: [],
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

  async function logAttempt(exerciseType, isCorrect, wordLemma, grammarTag) {
    try {
      await fetch("/api/exercises/attempt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          exercise_type: exerciseType,
          is_correct: Boolean(isCorrect),
          word_lemma: wordLemma || "",
          grammar_tag: grammarTag || "",
        }),
      });
    } catch (_) {}
  }

  function createUmlautBar(targetInput) {
    const bar = document.createElement("div");
    bar.className = "umlaut-bar";
    ["ä", "ö", "ü", "ß", "Ä", "Ö", "Ü"].forEach((ch) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "umlaut-btn";
      b.textContent = ch;
      b.addEventListener("click", () => {
        const start = targetInput.selectionStart ?? targetInput.value.length;
        const end = targetInput.selectionEnd ?? targetInput.value.length;
        targetInput.value =
          targetInput.value.slice(0, start) + ch + targetInput.value.slice(end);
        targetInput.focus();
        targetInput.setSelectionRange(start + 1, start + 1);
      });
      bar.appendChild(b);
    });
    return bar;
  }

  async function loadWorkbenchData() {
    const params = new URLSearchParams();
    if (wb.category && wb.category !== "all") params.set("category", wb.category);
    if (wb.ladder) params.set("ladder", "true");
    const res = await fetch(`/api/exercises/context?${params.toString()}`);
    const json = await res.json();
    wb.data = json.exercises || {};
    renderSubtabs();
    renderActiveExercise();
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
    EXERCISE_TABS.forEach((t) => {
      const count = (wb.data?.[t.key] || []).length;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `subtab-pill ${wb.activeKey === t.key ? "active" : ""}`;
      btn.innerHTML = `${esc(t.label)} <span class="pill-count">${count}</span>`;
      btn.addEventListener("click", () => {
        wb.activeKey = t.key;
        wb.vanishingStep = 0;
        wb.zoomStep = 0;
        wb.orderPicked = [];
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
    return items.length ? ((idx % items.length) + items.length) % items.length : 0;
  }

  function stepItem(delta) {
    const items = currentItems();
    if (!items.length) return;
    wb.idxByKey[wb.activeKey] = (currentIndex() + delta + items.length) % items.length;
    wb.vanishingStep = 0;
    wb.zoomStep = 0;
    wb.orderPicked = [];
    renderActiveExercise();
  }

  function renderNavHeader(stage, tabMeta, idx, total, extraMetaHtml) {
    const head = document.createElement("div");
    head.className = "wb-ex-header";
    head.innerHTML = `
      <div>
        <div class="panel-step-badge">${esc(tabMeta.label)}</div>
        <p class="panel-hint" style="margin-top:4px;">${esc(tabMeta.desc)}</p>
      </div>
      <div class="wb-ex-nav">
        ${extraMetaHtml || ""}
        <button type="button" class="btn-secondary btn-sm" id="wb-prev-item">← Попереднє</button>
        <span class="wb-counter-pill">${idx + 1} / ${total}</span>
        <button type="button" class="btn-secondary btn-sm" id="wb-next-item">Наступне →</button>
      </div>
    `;
    stage.appendChild(head);
    head.querySelector("#wb-prev-item").addEventListener("click", () => stepItem(-1));
    head.querySelector("#wb-next-item").addEventListener("click", () => stepItem(1));
  }

  function renderActiveExercise() {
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
    const badgeHtml = item.level ? `<span class="level-pill">${esc(item.level)}</span>` : "";
    renderNavHeader(stage, tabMeta, idx, items.length, badgeHtml);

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
    }
  }

  // 1–3. Smart Cloze (Граматика / Аудіо / Колокації)
  function renderClozeExercise(body, item, modeKey) {
    const isAudio = modeKey === "cloze_audio";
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
      // Авто-програвання в Аудіо-Cloze
      window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
    }

    const parts = item.de_template.split("___");
    const sentBox = document.createElement("div");
    sentBox.className = "wb-prompt-sentence";
    sentBox.appendChild(document.createTextNode(parts[0] || ""));

    const inp = document.createElement("input");
    inp.type = "text";
    inp.className = "wb-inline-input";
    inp.placeholder = hintText || "впиши форму...";
    inp.autocomplete = "off";
    sentBox.appendChild(inp);
    sentBox.appendChild(document.createTextNode(parts.slice(1).join("___") || ""));
    body.appendChild(sentBox);

    const ukEl = document.createElement("div");
    ukEl.className = "sentence-uk";
    ukEl.textContent = `${item.uk}${hintText ? " · Підказка: " + hintText : ""}`;
    body.appendChild(ukEl);

    body.appendChild(createUmlautBar(inp));

    if (item.choices && item.choices.length) {
      const choicesWrap = document.createElement("div");
      choicesWrap.className = "wb-choices-row";
      item.choices.forEach((ch) => {
        const cb = document.createElement("button");
        cb.type = "button";
        cb.className = "wb-choice-chip";
        cb.textContent = ch;
        cb.addEventListener("click", () => {
          inp.value = ch;
          checkBtn.click();
        });
        choicesWrap.appendChild(cb);
      });
      body.appendChild(choicesWrap);
    }

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="wb-check-btn">Перевірити</button>
      <button type="button" class="btn-secondary" id="wb-hint-letter">💡 Перша літера</button>
      <button type="button" class="btn-secondary" id="wb-show-ans">Показати відповідь</button>
    `;
    body.appendChild(actions);

    const feedback = document.createElement("div");
    feedback.className = "status-box hidden";
    body.appendChild(feedback);

    const checkBtn = actions.querySelector("#wb-check-btn");
    const check = (revealOnly = false) => {
      const ok = !revealOnly && norm(inp.value) === norm(item.answer);
      if (!revealOnly) {
        logAttempt(modeKey, ok, item.word_lemma || item.headword, item.grammar_tag);
      }
      feedback.classList.remove("hidden");
      feedback.className = `status-box ${ok || revealOnly ? "" : "error"}`;
      const fullDe = item.full_de || item.de_template.replace("___", item.answer);
      const extraNote = item.note || (item.notes || []).join(" ");
      feedback.innerHTML = `
        <div><strong>${ok ? "✅ Правильно!" : revealOnly ? "👁 Еталон:" : `❌ Правильна форма: ${esc(item.answer)}`}</strong></div>
        <div style="margin-top:4px; font-size:16px;">🇩🇪 <strong>${esc(fullDe)}</strong></div>
        ${extraNote ? `<div style="margin-top:4px;">💡 ${esc(extraNote)}</div>` : ""}
      `;
      if (ok || revealOnly) {
        inp.value = item.answer;
        window.DuApp.playUrlOrTts(item.audio_de_normal, fullDe, "de", false);
      }
    };

    checkBtn.addEventListener("click", () => check(false));
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") check(false);
    });
    actions.querySelector("#wb-hint-letter").addEventListener("click", () => {
      const nextLen = Math.min(item.answer.length, inp.value.length + 1);
      inp.value = item.answer.slice(0, Math.max(1, nextLen));
      inp.focus();
    });
    actions.querySelector("#wb-show-ans").addEventListener("click", () => check(true));
    setTimeout(() => inp.focus(), 30);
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
      <button type="button" class="btn-primary" id="tc-check">Перевірити слово</button>
      <button type="button" class="btn-secondary" id="tc-reveal">Відкрити слово і всі форми</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const verify = (reveal = false) => {
      const val = norm(inp.value);
      const ok = !reveal && (val === norm(item.answer_headword) || val === norm(item.bare_answer));
      if (!reveal) logAttempt("triple_context", ok, item.answer_headword, "Вгадай за 3 контекстами");
      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || reveal ? "" : "error"}`;
      fb.innerHTML = `
        <div><strong>${ok ? "✅ Точно!" : "🔑 Слово:"} ${esc(item.answer_headword)} — ${esc(item.translation)}</strong></div>
        <div style="margin-top:6px;">Форми у цих 3 реченнях: <b>${esc(item.forms_found.join(" · "))}</b></div>
        <ul style="margin-top:8px; margin-left:18px;">
          ${item.sentences.map((s) => `<li><b>${esc(s.full_de)}</b> — ${esc(s.uk)}</li>`).join("")}
        </ul>
      `;
      window.DuApp.playSingleTTS(item.answer_headword, "de", false, true);
    };
    actions.querySelector("#tc-check").addEventListener("click", () => verify(false));
    actions.querySelector("#tc-reveal").addEventListener("click", () => verify(true));
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") verify(false); });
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
      ph.textContent = "Клікайте на блоки нижче у правильному порядку...";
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
      <button type="button" class="btn-primary" id="ord-check">Перевірити порядок</button>
      <button type="button" class="btn-secondary" id="ord-reset">Скинути</button>
      <button type="button" class="btn-secondary" id="ord-show">Показати еталон</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const checkOrder = (reveal = false) => {
      const built = isClauseTail
        ? `${item.fixed_prefix} ${wb.orderPicked.map((x) => x.text).join(" ")}`
        : wb.orderPicked.map((x) => x.text).join(" ");
      const ok = !reveal && norm(built) === norm(item.full_de);
      if (!reveal) logAttempt(isClauseTail ? "order_clause" : "order_full", ok, item.headword, item.grammar_tag);
      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || reveal ? "" : "error"}`;
      fb.innerHTML = `
        <div><strong>${ok ? "✅ Бездоганний порядок слів!" : "📌 Правильний порядок:"}</strong></div>
        <div style="margin-top:4px; font-size:17px;">🇩🇪 <strong>${esc(item.full_de)}</strong></div>
        ${(item.notes || []).length ? `<div style="margin-top:6px;">💡 ${esc(item.notes[0])}</div>` : ""}
      `;
      if (ok || reveal) {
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
          ${wb.vanishingStep < 3 ? "Далі: сховати більше слів →" : "👁 Перевірити себе (показати оригінал)"}
        </button>
      </div>
      <div id="van-reveal" class="status-box hidden">
        🇩🇪 <strong>${esc(item.step1_full)}</strong>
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
    body.querySelector("#van-next-step").addEventListener("click", () => {
      if (wb.vanishingStep < 3) {
        wb.vanishingStep++;
        renderActiveExercise();
      } else {
        body.querySelector("#van-reveal").classList.remove("hidden");
        window.DuApp.playUrlOrTts(item.audio_de_normal, item.step1_full, "de", false);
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
        <textarea id="sk-draft" class="control-textarea" rows="2" placeholder="Промов уголос або накидай свій варіант тут перед відкриттям еталона..."></textarea>
      </div>
      <div class="form-actions">
        <button type="button" class="btn-primary" id="sk-reveal">👁 Відкрити еталон і прослухати</button>
      </div>
      <div id="sk-answer-wrap" class="hidden">
        <div class="status-box" id="sk-sent-mount"></div>
        <div class="form-actions" style="margin-top:10px;">
          <button type="button" class="btn-secondary" id="sk-rate-err">❌ Помилився у формах</button>
          <button type="button" class="btn-primary" id="sk-rate-ok">✅ Сказав правильно → Далі</button>
        </div>
      </div>
    `;

    body.querySelector("#sk-reveal").addEventListener("click", () => {
      const wrap = body.querySelector("#sk-answer-wrap");
      wrap.classList.remove("hidden");
      const mount = body.querySelector("#sk-sent-mount");
      mount.innerHTML = `<div class="sentence-de" id="sk-interactive-de"></div>`;
      window.DuApp.renderInteractiveSentence(
        mount.querySelector("#sk-interactive-de"),
        item.full_de,
        item.tokens || []
      );
      window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
    });
    body.querySelector("#sk-rate-err").addEventListener("click", () => {
      logAttempt("skeleton", false, item.headword, item.grammar_tag);
      stepItem(1);
    });
    body.querySelector("#sk-rate-ok").addEventListener("click", () => {
      logAttempt("skeleton", true, item.headword, item.grammar_tag);
      stepItem(1);
    });
  }

  // 9. Аудіо-зум
  function renderAudioZoom(body, item) {
    body.innerHTML = `
      <div class="wb-audio-bar">
        <button type="button" class="btn-primary" id="az-play-1x">🔊 Крок 0: Слухати 1.0x</button>
        <button type="button" class="btn-secondary" id="az-step-slow">🐢 Крок 1: Повільно 0.8x</button>
        <button type="button" class="btn-secondary" id="az-step-de">🇩🇪 Крок 2: Німецький текст</button>
        <button type="button" class="btn-secondary" id="az-step-uk">🇺🇦 Крок 3: Переклад + Розбір</button>
      </div>
      <div id="az-de-box" class="wb-prompt-sentence ${wb.zoomStep >= 2 ? "" : "hidden"}"></div>
      <div id="az-uk-box" class="status-box ${wb.zoomStep >= 3 ? "" : "hidden"}">
        <div><strong>🇺🇦 ${esc(item.uk)}</strong></div>
        <ul style="margin-top:6px; margin-left:18px;">
          ${(item.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}
        </ul>
      </div>
    `;
    if (wb.zoomStep >= 2) {
      window.DuApp.renderInteractiveSentence(body.querySelector("#az-de-box"), item.full_de, item.tokens || []);
    }
    if (wb.zoomStep === 0) {
      window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
    }
    body.querySelector("#az-play-1x").addEventListener("click", () => {
      window.DuApp.playUrlOrTts(item.audio_de_normal, item.full_de, "de", false);
    });
    body.querySelector("#az-step-slow").addEventListener("click", () => {
      wb.zoomStep = Math.max(wb.zoomStep, 1);
      window.DuApp.playUrlOrTts(item.audio_de_slow, item.full_de, "de", true);
    });
    body.querySelector("#az-step-de").addEventListener("click", () => {
      wb.zoomStep = Math.max(wb.zoomStep, 2);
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
        <textarea id="dlg-draft" class="control-textarea" rows="2" placeholder="Дай відповідь німецькою вголос (або напиши свій варіант)..."></textarea>
      </div>
      <div class="form-actions">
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
    window.DuApp.playSingleTTS(item.question_de, "de", false, false);
    body.querySelector("#dlg-speak-q").addEventListener("click", () => window.DuApp.playSingleTTS(item.question_de, "de", false, false));
    body.querySelector("#dlg-reveal").addEventListener("click", () => {
      body.querySelector("#dlg-feedback").classList.remove("hidden");
      window.DuApp.playSingleTTS(item.model_reply_de, "de", false, false);
    });
    body.querySelector("#dlg-speak-a").addEventListener("click", () => window.DuApp.playSingleTTS(item.model_reply_de, "de", false, false));
    body.querySelector("#dlg-err").addEventListener("click", () => {
      logAttempt("mini_dialogue", false, item.word_lemma, item.grammar_tag);
      stepItem(1);
    });
    body.querySelector("#dlg-ok").addEventListener("click", () => {
      logAttempt("mini_dialogue", true, item.word_lemma, item.grammar_tag);
      stepItem(1);
    });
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
    let ansIdx = 0;
    item.template_tokens.forEach((tok) => {
      if (tok.startsWith("___")) {
        const punct = tok.slice(3);
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "wb-inline-input";
        inp.dataset.expected = item.answers[ansIdx++] || "";
        inp.placeholder = "...";
        inputs.push(inp);
        line.appendChild(inp);
        if (punct) line.appendChild(document.createTextNode(punct));
        line.appendChild(document.createTextNode(" "));
      } else {
        line.appendChild(document.createTextNode(tok + " "));
      }
    });
    body.appendChild(line);
    if (inputs[0]) body.appendChild(createUmlautBar(inputs[0]));

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="rmx-check">Перевірити перебудову</button>
      <button type="button" class="btn-secondary" id="rmx-show">Показати відповідь</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const verify = (reveal = false) => {
      const allOk = !reveal && inputs.every((inp) => norm(inp.value) === norm(inp.dataset.expected));
      if (!reveal) logAttempt("context_remix", allOk, item.word_lemma, item.grammar_tag);
      if (reveal || allOk) {
        inputs.forEach((inp) => { inp.value = inp.dataset.expected; });
      }
      fb.classList.remove("hidden");
      fb.className = `status-box ${allOk || reveal ? "" : "error"}`;
      fb.innerHTML = `
        <div><strong>${allOk ? "✅ Чудова трансформація!" : "🔑 Результат перебудови:"}</strong></div>
        <div style="margin-top:4px; font-size:17px;">🇩🇪 <strong>${esc(item.target_de)}</strong></div>
        <div style="margin-top:4px;">💡 ${esc(item.explanation)}</div>
      `;
      window.DuApp.playSingleTTS(item.target_de, "de", false, false);
    };
    actions.querySelector("#rmx-check").addEventListener("click", () => verify(false));
    actions.querySelector("#rmx-show").addEventListener("click", () => verify(true));
  }

  // 12. Речення-близнюки (Minimal Pairs)
  function renderMinimalPairs(body, item) {
    const titleEl = document.createElement("h3");
    titleEl.textContent = item.title;
    body.appendChild(titleEl);

    const inputs = [];
    const buildPairCard = (label, sObj) => {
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
          inp.placeholder = "...";
          inputs.push(inp);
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
    grid.appendChild(buildPairCard("Ситуація А", item.sent_a));
    grid.appendChild(buildPairCard("Ситуація Б", item.sent_b));
    body.appendChild(grid);

    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.innerHTML = `
      <button type="button" class="btn-primary" id="mp-check">Перевірити обидва речення</button>
      <button type="button" class="btn-secondary" id="mp-show">Показати відповіді</button>
    `;
    body.appendChild(actions);

    const fb = document.createElement("div");
    fb.className = "status-box hidden";
    body.appendChild(fb);

    const verify = (reveal = false) => {
      const ok = !reveal && inputs.every((i) => norm(i.value) === norm(i.dataset.expected));
      if (!reveal) logAttempt("minimal_pairs", ok, item.word_lemma, item.grammar_tag);
      if (ok || reveal) inputs.forEach((i) => { i.value = i.dataset.expected; });
      fb.classList.remove("hidden");
      fb.className = `status-box ${ok || reveal ? "" : "error"}`;
      fb.innerHTML = `
        <div><strong>${ok ? "✅ Обидва речення правильні!" : "🔑 Порівняй контраст:"}</strong></div>
        <div style="margin-top:4px;">🅰 <b>${esc(item.sent_a.full_de)}</b></div>
        <div>🅱 <b>${esc(item.sent_b.full_de)}</b></div>
        <div style="margin-top:6px;">💡 ${esc(item.note)}</div>
      `;
    };
    actions.querySelector("#mp-check").addEventListener("click", () => verify(false));
    actions.querySelector("#mp-show").addEventListener("click", () => verify(true));
  }

  // 13. Мікро-історії тижня (Story Pack)
  function renderStoryPack(body, item) {
    body.innerHTML = `
      <div class="wb-header-bar">
        <div>
          <h3>📖 ${esc(item.title)}</h3>
          <div style="margin-top:6px;">Слова сюжету: ${item.target_words.map((w) => `<span class="grammar-tag-pill">${esc(w)}</span>`).join(" ")}</div>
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
        inp.placeholder = s.gap_lemma;
        inp.dataset.expected = s.gap_word;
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
      const checkBtn = document.createElement("button");
      checkBtn.type = "button";
      checkBtn.className = "btn-primary";
      checkBtn.textContent = "Перевірити всі пропуски в сюжеті";
      const fb = document.createElement("div");
      fb.className = "status-box hidden";
      checkBtn.addEventListener("click", () => {
        let correct = 0;
        inputs.forEach((inp) => {
          const ok = norm(inp.value) === norm(inp.dataset.expected);
          if (ok) correct++;
          inp.style.borderColor = ok ? "#2d8a56" : "#c94a4a";
          if (!ok) inp.value = `${inp.value} → ${inp.dataset.expected}`;
        });
        logAttempt("story_pack", correct === inputs.length, "", "Мікро-історія");
        fb.classList.remove("hidden");
        fb.textContent = `Результат: ${correct} із ${inputs.length} слів у сюжеті правильно!`;
      });
      body.appendChild(checkBtn);
      body.appendChild(fb);
    }
  }

  function initWorkbenchEvents() {
    const catSel = document.getElementById("wb-category-filter");
    const ladChk = document.getElementById("wb-ladder-check");
    if (catSel) {
      catSel.addEventListener("change", () => {
        wb.category = catSel.value;
        wb.idxByKey = {};
        loadWorkbenchData();
      });
    }
    if (ladChk) {
      ladChk.addEventListener("change", () => {
        wb.ladder = ladChk.checked;
        wb.idxByKey = {};
        loadWorkbenchData();
      });
    }
  }

  window.DuApp.workbench = {
    init: initWorkbenchEvents,
    load: loadWorkbenchData,
    syncCategories: syncCategoriesDropdown,
  };
})();
