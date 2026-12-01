// The Internet Health card's module, run against a stub of the page (docs/DASHBOARD_CARD.md § Verification).
//
// Node's built-in test runner, no dependencies. `localize` is built from the real
// translation files, so a key the module looks up must exist in them.
// tests/components/test_card_frontend.py runs this with the suite.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { beforeEach, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const COMPONENT = join(ROOT, "custom_components", "internet_health_monitor");
const MODULE = join(COMPONENT, "card", "frontend", "internet-health-card.js");
const TAG = "internet-health-card";
const COMMAND = "internet_health_monitor/card_config";
const PREFIX = "component.internet_health_monitor.";

const STRINGS = JSON.parse(readFileSync(join(COMPONENT, "strings.json"), "utf8"));
const GERMAN = JSON.parse(readFileSync(join(COMPONENT, "translations", "de.json"), "utf8"));
const FIELDS = Object.keys(STRINGS.services.generate_dashboard_card.fields);

// ┌──────────────────────────────────────────┬──────────────────────────────────────────────┐
// │ the page                                 │ the form's hop layout choices                │
// ├──────────────────────────────────────────┼──────────────────────────────────────────────┤
// │ no home-assistant element                │ English                                      │
// │ element without hass                     │ English                                      │
// │ hass without loadBackendTranslation      │ English                                      │
// │ loading translations fails               │ English                                      │
// │ loaded, but the key is missing           │ English                                      │
// └──────────────────────────────────────────┴──────────────────────────────────────────────┘
const FALLBACK_PAGES = [
  ["no home-assistant element", () => null],
  ["element without hass", () => ({})],
  ["hass without loadBackendTranslation", () => ({ hass: { language: "de" } })],
  ["loading translations fails", () => ({ hass: hassFor("de", { loadFails: true }) })],
  ["loaded, but the key is missing", () => ({ hass: hassFor("de", { strings: {} }) })],
];

// ┌──────────────────────────────────┬───────────────────────────────────────────────┐
// │ config                           │ why setConfig refuses it                      │
// ├──────────────────────────────────┼───────────────────────────────────────────────┤
// │ null, a string                   │ not an object                                 │
// │ graph_hours 0, 169, 1.5, "24"    │ not a whole number from 1 to 168              │
// └──────────────────────────────────┴───────────────────────────────────────────────┘
const INVALID_CONFIGS = [null, "cards", { graph_hours: 0 }, { graph_hours: 169 }, { graph_hours: 1.5 }, { graph_hours: "24" }];

/** Every string in a translation tree, keyed as HA's frontend keys an integration's strings. */
function flatten(tree, prefix = PREFIX) {
  return Object.entries(tree).reduce((flat, [key, value]) => {
    if (typeof value === "object") {
      return { ...flat, ...flatten(value, `${prefix}${key}.`) };
    }
    return { ...flat, [`${prefix}${key}`]: value };
  }, {});
}

/** A localize over *strings*: a missing key reads "", as HA's does. */
function localizeOver(strings) {
  return (key) => strings[key] || "";
}

/** A hass double in *language*, recording translation loads and commands. */
function hassFor(language, { strings, loadFails = false, callWS } = {}) {
  const known = strings ?? flatten(language === "de" ? GERMAN : STRINGS);
  const hass = {
    language,
    localize: localizeOver(known),
    loads: [],
    calls: [],
    async loadBackendTranslation(category, domain) {
      hass.loads.push([category, domain]);
      if (loadFails) {
        throw new Error("no translations");
      }
      return localizeOver(known);
    },
    async callWS(message) {
      hass.calls.push(message);
      return callWS ? callWS(message) : { card: { type: "vertical-stack", cards: [] } };
    },
  };
  return hass;
}

/** Let pending promises settle. */
async function settle() {
  for (let i = 0; i < 5; i += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
}

/** A promise with its resolve and reject in hand. */
function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

// The page the module runs in: an element registry, a document, timers and HA's card helpers.
class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.style = {};
    this.children = [];
    this.textContent = "";
  }

  appendChild(child) {
    this.children.push(child);
  }
}

class FakeRegistry {
  constructor() {
    this.elements = new Map();
  }

  get(tag) {
    return this.elements.get(tag);
  }

  define(tag, element) {
    if (this.elements.has(tag)) {
      throw new Error(`${tag} already defined`);
    }
    this.elements.set(tag, element);
  }
}

const page = { element: null };
const timer = { tick: null, cleared: false };
let now = 1_000_000;

globalThis.window = globalThis;
window.customElements = new FakeRegistry();
globalThis.HTMLElement = class {
  attachShadow() {
    this.shadow = new FakeElement("#shadow-root");
    this.shadow.replaceChildren = (...children) => {
      this.shadow.children = children;
    };
    return this.shadow;
  }
};
globalThis.document = {
  createElement: (tag) => new FakeElement(tag),
  querySelector: (selector) => (selector === "home-assistant" ? page.element : null),
};
globalThis.setInterval = (tick) => {
  timer.tick = tick;
  return 1;
};
globalThis.clearInterval = () => {
  timer.cleared = true;
};
Date.now = () => now;
window.loadCardHelpers = async () => ({ createCardElement: (card) => ({ card, hass: null }) });

await import(pathToFileURL(MODULE).href);
const Card = window.customElements.get(TAG);
const registered = { registry: window.customElements };

/** The text a card shows in place of its layout. */
function message(card) {
  const [haCard] = card.shadow.children;
  assert.equal(haCard.tag, "ha-card");
  return haCard.children[0].textContent;
}

/** A card with *config* and *hass*, loaded. */
async function cardWith(hass, config = { type: `custom:${TAG}` }) {
  const card = new Card();
  card.setConfig(config);
  card.hass = hass;
  await settle();
  return card;
}

beforeEach(() => {
  page.element = null;
  now = 1_000_000;
});

describe("registration", () => {
  test("the element is defined and listed in Add card once", () => {
    assert.equal(typeof Card, "function");
    assert.deepEqual(
      window.customCards.filter((card) => card.type === TAG).map((card) => card.name),
      ["Internet Health"],
    );
  });

  test("a registry swapped in later gets the element on the next check", () => {
    window.customElements = new FakeRegistry();
    timer.tick();
    assert.equal(window.customElements.get(TAG), Card);
    timer.tick();
    assert.equal(window.customElements.get(TAG), Card);
  });

  test("a failed check is logged, and checking stops after 15 s", () => {
    window.customElements = {
      get: () => undefined,
      define: () => {
        throw new Error("scoped registry");
      },
    };
    const warnings = [];
    const warn = console.warn;
    console.warn = (...args) => warnings.push(args);
    try {
      timer.tick();
    } finally {
      console.warn = warn;
      window.customElements = registered.registry;
    }
    assert.equal(warnings.length, 1);
    assert.equal(timer.cleared, false);
    now += 15_000;
    timer.tick();
    assert.equal(timer.cleared, true);
  });
});

describe("the form", () => {
  test("lists every option the action has, with a stub config of none", async () => {
    const form = await Card.getConfigForm();
    assert.deepEqual(
      form.schema.map((field) => field.name),
      FIELDS,
    );
    assert.deepEqual(Card.getStubConfig(), {});
  });

  test("labels and choices are in the viewer's language", async () => {
    const hass = hassFor("de");
    page.element = { hass };
    const form = await Card.getConfigForm();
    const choices = form.schema.find((field) => field.name === "hop_layout").selector.select.options;
    assert.deepEqual(choices, Object.entries(GERMAN.selector.hop_layout.options).map(([value, label]) => ({ value, label })));
    assert.deepEqual(hass.loads, [
      ["services", "internet_health_monitor"],
      ["selector", "internet_health_monitor"],
    ]);
    const german = GERMAN.services.generate_dashboard_card.fields;
    for (const field of form.schema) {
      assert.equal(form.computeLabel(field, hass.localize), german[field.name].name, field.name);
    }
  });

  test("labels fall back to English without a localize, or when it lacks a key", async () => {
    const form = await Card.getConfigForm();
    const english = STRINGS.services.generate_dashboard_card.fields;
    for (const field of form.schema) {
      assert.equal(form.computeLabel(field, undefined), english[field.name].name, field.name);
      assert.equal(form.computeLabel(field, localizeOver({})), english[field.name].name, field.name);
    }
  });

  for (const [desc, makePage] of FALLBACK_PAGES) {
    test(`choices fall back to English: ${desc}`, async () => {
      page.element = makePage();
      const form = await Card.getConfigForm();
      const choices = form.schema.find((field) => field.name === "hop_layout").selector.select.options;
      assert.deepEqual(choices, Object.entries(STRINGS.selector.hop_layout.options).map(([value, label]) => ({ value, label })));
    });
  }
});

describe("rendering", () => {
  test("asks for the layout with the options and the viewer's language, and shows it", async () => {
    const hass = hassFor("de");
    const card = await cardWith(hass, { type: `custom:${TAG}`, graph_hours: 48 });
    assert.deepEqual(hass.calls, [{ type: COMMAND, options: { graph_hours: 48 }, language: "de" }]);
    const [child] = card.shadow.children;
    assert.deepEqual(child.card, { type: "vertical-stack", cards: [] });
    assert.equal(child.hass, hass);
    assert.equal(card.getCardSize(), 8);
  });

  test("loads the form's and the message's translations once", async () => {
    const hass = hassFor("de");
    const card = await cardWith(hass);
    card.hass = hass;
    await settle();
    assert.deepEqual(hass.loads, [
      ["services", "internet_health_monitor"],
      ["common", "internet_health_monitor"],
    ]);
  });

  test("failing to load translations still renders, in English where they are missing", async () => {
    const hass = hassFor("de", { loadFails: true });
    const card = await cardWith(hass);
    assert.equal(hass.loads.length, 2);
    assert.equal(card.shadow.children[0].card.type, "vertical-stack");
  });

  test("a hass without translation loading still renders", async () => {
    const hass = hassFor("en");
    delete hass.loadBackendTranslation;
    const card = await cardWith(hass);
    assert.equal(card.shadow.children.length, 1);
    assert.equal(hass.calls.length, 1);
  });

  test("a hass update in the same language passes hass on and fetches nothing", async () => {
    const card = await cardWith(hassFor("de"));
    const update = hassFor("de");
    card.hass = update;
    await settle();
    assert.equal(card.shadow.children[0].hass, update);
    assert.equal(update.calls.length, 0);
  });

  test("a language change fetches the layout in the new language", async () => {
    const card = await cardWith(hassFor("de"));
    const english = hassFor("en");
    card.hass = english;
    await settle();
    assert.deepEqual(english.calls.map((call) => call.language), ["en"]);
  });

  test("a config change fetches again", async () => {
    const hass = hassFor("en");
    const card = await cardWith(hass);
    card.setConfig({ type: `custom:${TAG}`, include_jitter: false });
    await settle();
    assert.deepEqual(hass.calls.at(-1).options, { include_jitter: false });
    assert.equal(hass.calls.length, 2);
  });

  test("a change while loading fetches once more after the load", async () => {
    const pending = deferred();
    let first = true;
    const hass = hassFor("en", {
      callWS: () => {
        if (first) {
          first = false;
          return pending.promise;
        }
        return { card: { type: "markdown" } };
      },
    });
    const card = new Card();
    card.setConfig({ type: `custom:${TAG}` });
    card.hass = hass;
    card.setConfig({ type: `custom:${TAG}`, graph_hours: 12 });
    pending.resolve({ card: { type: "vertical-stack", cards: [] } });
    await settle();
    assert.equal(hass.calls.length, 2);
    assert.deepEqual(hass.calls[1].options, { graph_hours: 12 });
    assert.deepEqual(card.shadow.children[0].card, { type: "markdown" });
  });

  test("nothing is fetched before both config and hass are set", async () => {
    const card = new Card();
    card.setConfig({ type: `custom:${TAG}` });
    await settle();
    assert.equal(card.shadow.children.length, 0);
  });

  test("an unavailable card shows the command's message, and retries only after 30 s", async () => {
    const hass = hassFor("de", {
      callWS: () => Promise.reject({ code: "card_unavailable", message: GERMAN.exceptions.nothing_to_show.message }),
    });
    const card = await cardWith(hass);
    assert.equal(message(card), GERMAN.exceptions.nothing_to_show.message);
    card.hass = hass;
    await settle();
    assert.equal(hass.calls.length, 1);
    now += 30_000;
    card.hass = hass;
    await settle();
    assert.equal(hass.calls.length, 2);
  });

  test("any other failure shows the load-failure message in the viewer's language", async () => {
    const card = await cardWith(hassFor("de", { callWS: () => Promise.reject(new Error("socket closed")) }));
    assert.equal(message(card), GERMAN.common.card_load_failed);
  });

  test("the load-failure message is English without a localize", async () => {
    const hass = hassFor("de", { callWS: () => Promise.reject(null) });
    delete hass.localize;
    const card = await cardWith(hass);
    assert.equal(message(card), STRINGS.common.card_load_failed);
  });

  for (const config of INVALID_CONFIGS) {
    test(`setConfig refuses ${JSON.stringify(config)}`, () => {
      assert.throws(() => new Card().setConfig(config), Error);
    });
  }
});
