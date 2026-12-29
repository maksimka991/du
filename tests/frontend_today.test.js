const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class Element {
  constructor(id = "") {
    this.id = id;
    this.listeners = new Map();
    this.nodes = new Map();
    this.children = [];
    this.dataset = {};
    this.value = "";
    this.innerHTML = "";
    this.textContent = "";
    this.disabled = false;
    this.selectionStart = 0;
    this.selectionEnd = 0;
    this.classList = {
      add() {},
      remove() {},
      contains() { return false; },
      toggle() {},
    };
    this.style = {};
  }
  addEventListener(name, fn) {
    const list = this.listeners.get(name) || [];
    list.push(fn);
    this.listeners.set(name, list);
  }
  async fire(name, event = {}) {
    for (const fn of this.listeners.get(name) || []) {
      await fn({ currentTarget: this, target: this, preventDefault() {}, ...event });
    }
  }
  querySelector(selector) {
    if (!this.nodes.has(selector)) this.nodes.set(selector, new Element(selector));
    return this.nodes.get(selector);
  }
  querySelectorAll() { return []; }
  setAttribute() {}
  closest() { return new Element("input-row"); }
  insertAdjacentElement() {}
  appendChild(node) { this.children.push(node); return node; }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  focus() {}
  setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; }
}

function makeApp() {
  const elements = new Map();
  const document = {
    body: new Element("body"),
    addEventListener() {},
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, new Element(id));
      return elements.get(id);
    },
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, new Element(selector));
      return elements.get(selector);
    },
    querySelectorAll() { return []; },
    createElement(tag) { return new Element(tag); },
    createTextNode(text) {
      const node = new Element("#text");
      node.textContent = String(text ?? "");
      return node;
    },
  };
  const window = { DuApp: {} };
  const context = {
    document,
    window,
    localStorage: { getItem() { return null; }, setItem() {} },
    fetch: async () => ({ ok: true, json: async () => ({ item_state: {} }) }),
    URL: { createObjectURL() { return "blob:test"; }, revokeObjectURL() {} },
    console,
    setTimeout,
    clearTimeout,
    Date,
    Math,
    Promise,
  };
  vm.createContext(context);
  const appPath = path.join(__dirname, "..", "frontend", "app.js");
  const workbenchPath = path.join(__dirname, "..", "frontend", "modules", "exercises_workbench.js");
  const testExports = `
    renderTodayStep = () => {};
    refreshReviewBadge = () => {};
    stopTodaySpeech = () => {};
    playSentenceAudio = (...args) => { globalThis.__played = args; };
    stopCurrentAudio = () => {};
    hidePopupImmediate = () => {};
    syncDockVisibility = () => {};
    globalThis.__duTodayTest = {
      today,
      state,
      activateTab,
      renderCardStep,
      renderClozeStep,
      renderContextRemixStep,
      renderSynonymNuanceStep,
      submitExerciseAnswer,
      isAnswerCorrect,
      compareGermanDraft,
    };
  `;
  vm.runInContext(fs.readFileSync(appPath, "utf8") + testExports, context, { filename: appPath });
  vm.runInContext(fs.readFileSync(workbenchPath, "utf8"), context, { filename: workbenchPath });
  return { context, document, app: context.__duTodayTest };
}

function resetToday(today, step) {
  Object.assign(today, {
    queue: [step], baseCount: 1, index: 0, current: step,
    request: 1, saving: false, usedHint: false, hintShown: false,
    draft: "", tailSeq: 0,
    stats: { done: 0, advanced: 0, again: 0, hints: 0, wrong: 0 },
  });
}

test("Cloze checks umlaut answers on Enter and sends one clean attempt", async () => {
  const { app, context } = makeApp();
  assert.equal(app.isAnswerCorrect("fuhr", "fuhr / führ"), true);
  assert.equal(app.isAnswerCorrect("ging", "gehen / ging"), true);
  const step = { id: "cloze-1", kind: "exercise", exercise_key: "cloze_grammar", item: { answer: "fühlt", de_template: "Er ___ sich gut." } };
  resetToday(app.today, step);
  const requests = [];
  context.fetch = async (_url, options) => {
    requests.push(JSON.parse(options.body));
    return { ok: true, json: async () => ({ item_state: { status: "passed" } }) };
  };
  const box = new Element("box");
  app.renderClozeStep(box, step);
  const input = box.querySelector("#today-answer-input");
  input.value = "fühlt";
  await input.fire("keydown", { key: "Enter" });
  await new Promise(setImmediate);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].is_correct, true);
  assert.equal(step._done, true);
  assert.equal(app.today.queue.length, 1);
});

test("Cloze umlaut bar inserts the selected character at the cursor", () => {
  const { context } = makeApp();
  const input = new Element("input");
  input.value = "fuhrt";
  input.selectionStart = 1;
  input.selectionEnd = 2;
  const bar = context.window.DuApp.createUmlautBar(input);
  const umlaut = bar.children.find((button) => button.textContent === "ü");
  umlaut.fire("click");
  assert.equal(input.value, "führt");
  assert.equal(input.selectionStart, 2);
});

test("a hint is recorded as used and schedules a tail retry", async () => {
  const { app, context } = makeApp();
  const step = { id: "cloze-hint", kind: "exercise", exercise_key: "cloze_grammar", item: { answer: "fühlt", de_template: "Er ___ sich gut." } };
  resetToday(app.today, step);
  let payload;
  context.fetch = async (_url, options) => {
    payload = JSON.parse(options.body);
    return { ok: true, json: async () => ({ item_state: { status: "hinted" } }) };
  };
  const box = new Element("box");
  app.renderClozeStep(box, step);
  await box.querySelector("#today-hint-btn").fire("click");
  box.querySelector("#today-answer-input").value = "fühlt";
  await box.querySelector("#today-answer-input").fire("keydown", { key: "Enter" });
  await new Promise(setImmediate);
  assert.equal(payload.used_hint, true);
  assert.equal(payload.is_correct, true);
  assert.equal(app.today.queue.length, 2);
  assert.equal(app.today.queue[1].isTail, true);
});

test("showing the Context Remix answer records a reveal as an incorrect attempt", async () => {
  const { app, context } = makeApp();
  const step = {
    id: "remix-1",
    kind: "exercise",
    exercise_key: "context_remix",
    item: {
      base_de: "Ich gebe dir meinen Schlüssel.",
      base_uk: "Я даю тобі свій ключ.",
      task: "Заміни підмет на «ти»",
      template_tokens: ["Du", "___", "___", "___", "Schlüssel."],
      answers: ["gibst", "mir", "deinen"],
      target_de: "Du gibst mir deinen Schlüssel.",
    },
  };
  resetToday(app.today, step);
  let payload;
  context.fetch = async (_url, options) => {
    payload = JSON.parse(options.body);
    return { ok: true, json: async () => ({ item_state: { status: "failed" } }) };
  };
  const box = new Element("box");
  app.renderContextRemixStep(box, step);
  await box.querySelector("#today-rmx-show").fire("click");
  await new Promise(setImmediate);
  assert.equal(payload.revealed, true);
  assert.equal(payload.is_correct, false);
});

test("UA->DE active card compares draft word-by-word and highlights mismatches", () => {
  const { app } = makeApp();
  const step = {
    id: "card-uk-de",
    kind: "card",
    mode: "uk_to_de",
    direction: "uk_to_de",
    headword: "der Schlüssel",
    translation: "ключ",
    sentence: { de: "Wo ist mein Schlüssel?", uk: "Де мій ключ?" },
    next_intervals: {},
  };
  resetToday(app.today, step);
  app.today.draft = "wo ist meinen Schlüssel";
  app.today.showAnswer = true;
  const box = new Element("box");
  app.renderCardStep(box, step);
  assert.match(box.innerHTML, /Знайдено розбіжності/);
  assert.match(box.innerHTML, /«meinen» замість «mein»/);
  assert.equal(app.compareGermanDraft("Wo ist mein Schlüssel?", "Wo ist mein Schlüssel?").exact, true);
});

test("Synonyms step supports Enter submission and umlaut checking", async () => {
  const { app, context } = makeApp();
  const step = {
    id: "syn-12",
    kind: "exercise",
    exercise_key: "synonyms_nuance",
    item: {
      id: "syn_12",
      cluster_title: "Негайно / Скоро / Пізніше",
      prompt_de: "Ich habe gerade keine Zeit. Ich rufe dich [ ___ ] zurück.",
      full_de: "Ich habe gerade keine Zeit. Ich rufe dich später zurück.",
      uk: "Я зараз не маю часу. Передзвоню тобі пізніше.",
      options: ["später", "sofort", "bald"],
      answer: "später",
    },
  };
  resetToday(app.today, step);
  let payload;
  context.fetch = async (_url, options) => {
    payload = JSON.parse(options.body);
    return { ok: true, json: async () => ({ item_state: { status: "passed" } }) };
  };
  const box = new Element("box");
  app.renderSynonymNuanceStep(box, step);
  const input = box.querySelector("#today-syn-line").children.find((c) => c.id === "input");
  input.value = "später";
  await input.fire("keydown", { key: "Enter" });
  await new Promise(setImmediate);
  assert.equal(payload.is_correct, true);
  assert.equal(payload.revealed, false);
});

test("failed network save restores the submit button and keeps the step retryable", async () => {
  const { app, context, document } = makeApp();
  const step = { id: "cloze-network", kind: "exercise", exercise_key: "cloze_grammar", item: { answer: "fühlt" } };
  resetToday(app.today, step);
  context.fetch = async () => { throw new Error("offline"); };
  const button = new Element("submit");
  button.disabled = true;
  await app.submitExerciseAnswer(step, true, false, button);
  assert.equal(button.disabled, false);
  assert.equal(app.today.saving, false);
  assert.equal(step._done, undefined);
  assert.match(document.getElementById("today-step-feedback").innerHTML, /offline/);
});

test("leaving Today during a save invalidates the response and marks the session for reload", () => {
  const { app } = makeApp();
  app.state.activeTab = "review";
  app.today.request = 9;
  app.today.saving = true;
  app.today.reloadOnReturn = false;
  app.activateTab("workbench");
  assert.equal(app.today.request, 10);
  assert.equal(app.today.reloadOnReturn, true);
  assert.equal(app.state.activeTab, "workbench");
});
