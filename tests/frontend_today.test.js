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
      renderClozeStep,
      renderSkeletonStep,
      renderAudioZoomStep,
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

test("showing the Skeleton answer records a reveal as an incorrect attempt", async () => {
  const { app, context } = makeApp();
  const step = { id: "skeleton-1", kind: "exercise", exercise_key: "skeleton", item: { uk: "Я добре почуваюся.", full_de: "Ich fühle mich gut." } };
  resetToday(app.today, step);
  let payload;
  context.fetch = async (_url, options) => {
    payload = JSON.parse(options.body);
    return { ok: true, json: async () => ({ item_state: { status: "failed" } }) };
  };
  const box = new Element("box");
  app.renderSkeletonStep(box, step);
  await box.querySelector("#today-sk-show").fire("click");
  await new Promise(setImmediate);
  assert.equal(payload.revealed, true);
  assert.equal(payload.is_correct, false);
  assert.match(box.innerHTML, /Показати еталон/);
});

test("Skeleton diff marks changed words and blocks false clean success", async () => {
  const { app, context } = makeApp();
  const step = { id: "skeleton-diff", kind: "exercise", exercise_key: "skeleton", item: { uk: "Я добре почуваюся.", full_de: "Ich fühle mich gut." } };
  resetToday(app.today, step);
  let payload;
  context.fetch = async (_url, options) => {
    payload = JSON.parse(options.body);
    return { ok: true, json: async () => ({ item_state: { status: "failed" } }) };
  };
  const box = new Element("box");
  app.renderSkeletonStep(box, step);
  box.querySelector("#today-sk-draft").value = "Ich fuhle mich gut.";
  await box.querySelector("#today-sk-check").fire("click");
  await new Promise(setImmediate);
  assert.equal(payload.is_correct, false);
  assert.equal(step._skeletonDiff.exact, false);
  assert.equal(app.compareGermanDraft("Ich fühle mich gut.", "Ich fühle mich gut.").exact, true);
});

test("Audio Zoom slow playback advances the displayed step to 0.8x", () => {
  const { app, context } = makeApp();
  const step = { id: "zoom-1", item: { full_de: "Ich fühle mich gut.", audio_de_slow: "/audio/slow.mp3" } };
  resetToday(app.today, step);
  const box = new Element("box");
  app.renderAudioZoomStep(box, step);
  box.querySelector("#today-az-slow").fire("click");
  assert.equal(step._zoomStep, 1);
  assert.match(box.innerHTML, /Крок 1 · Слухай 0\.8x/);
  assert.equal(context.__played[1], "de_slow");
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
