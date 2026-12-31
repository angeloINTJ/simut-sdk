import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const [, , indexPath, serverPath] = process.argv;
if (!indexPath || !serverPath) {
    console.error("Usage: node test_web_contract.mjs <index.html> <SimutLabServer.java>");
    process.exit(2);
}

const html = fs.readFileSync(indexPath, "utf8");
const serverJava = fs.readFileSync(serverPath, "utf8");
const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)].map((m) => m[1]);
assert.ok(scripts.length >= 2, `Expected at least 2 inline <script> blocks, got ${scripts.length}`);

// Verify route patterns from SimutLabServer.java so a drifted path fails here.
assert.ok(serverJava.includes('"/api/lab/overview"'), "SimutLabServer.java must expose /api/lab/overview");
const allowedRoutes = [
    /^\/api\/lab\/overview$/,
    /^\/api\/lab\/devices\/[^/]+\/sync$/,
    /^\/api\/lab\/devices\/[^/]+\/sensors\/\d+\/rename$/,
    /^\/api\/lab\/devices\/[^/]+\/sensors\/\d+\/alarms$/,
    /^\/api\/lab\/devices\/[^/]+\/users$/,
    /^\/api\/lab\/devices\/[^/]+\/users\/\d+\/pin$/,
    /^\/api\/lab\/devices\/[^/]+\/users\/\d+\/reset$/,
    /^\/api\/lab\/devices\/[^/]+\/users\/\d+$/,
    /^\/api\/lab\/devices\/[^/]+\/sim\/panel-edit$/,
    /^\/api\/lab\/devices\/[^/]+\/sim\/touch-test$/,
    /^\/api\/lab\/devices\/[^/]+\/sim\/reset$/,
];

class MockClassList {
    constructor(el) {
        this.el = el;
        this.set = new Set();
    }
    add(...names) {
        for (const n of names) this.set.add(n);
    }
    remove(...names) {
        for (const n of names) this.set.delete(n);
    }
    toggle(name, force) {
        if (force === undefined) {
            if (this.set.has(name)) this.set.delete(name);
            else this.set.add(name);
        } else if (force) {
            this.set.add(name);
        } else {
            this.set.delete(name);
        }
    }
    contains(name) {
        return this.set.has(name);
    }
}

class MockNode {}

class MockElement extends MockNode {
    constructor(tagName = "div", id = "") {
        super();
        this.tagName = tagName.toUpperCase();
        this.id = id;
        this.children = [];
        this.attributes = {};
        this.dataset = {};
        this.classList = new MockClassList(this);
        this.className = "";
        this.hidden = false;
        this.disabled = false;
        this.value = "";
        this.tabIndex = 0;
        this._text = "";
        this.listeners = {};
    }
    get textContent() {
        if (this.children.length === 0) return this._text;
        return this._text + this.children.map((c) => c.textContent).join("");
    }
    set textContent(v) {
        this.children = [];
        this._text = v === undefined || v === null ? "" : String(v);
    }
    replaceChildren(...nodes) {
        this._text = "";
        this.children = nodes.map((n) => (typeof n === "string" ? new MockText(n) : n));
    }
    append(...nodes) {
        for (const n of nodes) this.appendChild(n);
    }
    appendChild(node) {
        this.children.push(typeof node === "string" ? new MockText(node) : node);
        return node;
    }
    insertBefore(node, ref) {
        const idx = ref ? this.children.indexOf(ref) : -1;
        if (idx >= 0) this.children.splice(idx, 0, node);
        else this.children.push(node);
        return node;
    }
    remove() {}
    setAttribute(k, v) {
        this.attributes[k] = String(v);
    }
    getAttribute(k) {
        return this.attributes[k] ?? null;
    }
    removeAttribute(k) {
        delete this.attributes[k];
    }
    addEventListener(type, fn) {
        this.listeners[type] = fn;
    }
    focus() {}
}

class MockText extends MockNode {
    constructor(text) {
        super();
        this.textContent = String(text);
    }
}

const elements = new Map();
function getEl(id) {
    if (!elements.has(id)) elements.set(id, new MockElement("div", id));
    return elements.get(id);
}

const sampleOverview = {
    labServiceUser: "servidor",
    traces: [],
    devices: [
        {
            uid: "SIMU000000000001",
            name: "Camara-Fria-01",
            status: "ONLINE",
            cfgCrc: "AAAAAAAA",
            sensors: [
                { slot: 0, active: true, name: "Camara 1", type: "DS18B20", limits: { temp: { min: 2.0, max: 8.0 } }, alarmsActive: true },
            ],
            users: [{ id: 0, name: "admin", perms: 65535, pin: true }],
        },
        {
            uid: "SIMU000000000002",
            name: "Sala-Vacinas-02",
            status: "ONLINE",
            cfgCrc: "BBBBBBBB",
            sensors: [
                { slot: 0, active: true, name: "Ambiente", type: "DHT22", limits: { temp: { min: 18.0, max: 26.0 } }, alarmsActive: true },
            ],
            users: [{ id: 0, name: "admin", perms: 65535, pin: true }],
        },
    ],
};

let overviewState = JSON.parse(JSON.stringify(sampleOverview));
const calls = [];
const contractErrors = [];
let onFetchHook = null;

async function fakeFetch(url, opts = {}) {
    const method = opts.method || "GET";
    const headers = opts.headers || {};
    calls.push({ url, method, headers, body: opts.body });

    try {
        if (!allowedRoutes.some((re) => re.test(url))) {
            throw new Error(`Unexpected route not matched in SimutLabServer.java: ${method} ${url}`);
        }
        if (method !== "GET") {
            assert.equal(headers["X-Requested-With"], "SimutLab", `Missing/wrong X-Requested-With on ${method} ${url}`);
            if (opts.body !== undefined) {
                assert.equal(headers["Content-Type"], "application/json", `Missing Content-Type on ${method} ${url}`);
                JSON.parse(opts.body);
            }
        }
    } catch (err) {
        contractErrors.push(err.message);
        throw err;
    }
    if (onFetchHook) {
        await onFetchHook(url, method, opts);
    }

    let respBody = { ok: true, cfgCrc: "CCCCCCCC", username: "joao", temporaryPassword: "TMP12345", crcChanged: true, equalizedCfg: "CCCCCCCC", busyObserved: true, elapsedMs: 5100 };
    if (url === "/api/lab/overview") {
        respBody = overviewState;
    }
    return {
        ok: true,
        status: 200,
        async text() {
            return JSON.stringify(respBody);
        },
    };
}

const document = {
    documentElement: new MockElement("html"),
    activeElement: null,
    getElementById: (id) => getEl(id),
    createElement: (tag) => new MockElement(tag),
    createTextNode: (t) => new MockText(t),
    querySelectorAll: () => [],
};

const storage = new Map();
getEl("traceList").parentElement = { scrollTop: 0 };
const renderErrors = [];
const context = vm.createContext({
    document,
    window: {
        matchMedia: () => ({ matches: false, addEventListener: () => {} }),
        addEventListener: () => {},
    },
    localStorage: {
        getItem: (k) => (storage.has(k) ? storage.get(k) : null),
        setItem: (k, v) => storage.set(k, String(v)),
    },
    location: { origin: "http://127.0.0.1:8090", host: "127.0.0.1:8090" },
    fetch: fakeFetch,
    AbortController: class {
        constructor() { this.signal = {}; }
        abort() {}
    },
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    console: { ...console, error: (...args) => renderErrors.push(args.join(" ")) },
    Number,
    String,
    Boolean,
    Array,
    Object,
    Map,
    Set,
    JSON,
    Error,
    RegExp,
    Date,
    Node: MockNode,
});

for (const script of scripts) {
    vm.runInContext(script, context);
}

// Wait for initial refreshOverview() from iniciar()
await context.refreshOverview();
assert.ok(calls.some((c) => c.method === "GET" && c.url === "/api/lab/overview"), "Initial overview fetch missing");

// A missing reading alone does not establish that the calibration file is incomplete.
const sampleSensor = sampleOverview.devices[0].sensors[0];
const sensorCard = context.criarSensor(sampleSensor);
context.atualizarSensor(sensorCard, { ...sampleSensor, live: { tempVal: "--", calibrationBlocked: true } });
assert.equal(sensorCard._refs.leitura.textContent, "Sem calibração");
context.atualizarSensor(sensorCard, { ...sampleSensor, live: { tempVal: "--" } });
assert.doesNotMatch(sensorCard._refs.leitura.textContent, /Sem calibração/);
context.atualizarSensor(sensorCard, { ...sampleSensor, live: { tempVal: 4.25, calibrationBlocked: false } });
assert.equal(sensorCard._refs.leitura.textContent, "4.25 °C");

// Exercise all mutating API functions
getEl("rename_0").value = "Sensor Novo";
await context.renameSensor(0, getEl("renameBtn0"));

getEl("tmin_0").value = "2.5";
getEl("tmax_0").value = "7.5";
await context.saveTempLimits(0, getEl("saveLimBtn0"));

await context.toggleAlarm(0, false, getEl("toggleBtn0"));
await context.setMaint(0, 300, getEl("maintBtn0"));

getEl("newUserName").value = "joao";
getEl("newUserPerms").value = "6144";
getEl("newUserPin").value = "4829";
await context.createUser(getEl("newUserBtn"));

getEl("pin_3").value = "1234";
await context.updatePin(3, getEl("pinBtn3"));
await context.resetPassword(3, getEl("resetBtn3"));
await context.deleteUser(3, getEl("delBtn3"));
await context.syncActiveDevice(getEl("syncBtn"));
await context.runPanelEditExperiment(getEl("panelEditBtn"));
await context.runTouchExperiment(getEl("touchTestBtn"));
await context.resetActiveSimulator(getEl("resetSimBtn"));

const mutating = calls.filter((c) => c.method !== "GET");
assert.ok(mutating.length >= 12, `Expected at least 12 mutating requests, got ${mutating.length}`);

// Verify #21 fix 1: switching device while renameSensor is in flight checks captured uid (no false mismatch).
context.selectDevice("SIMU000000000001");
getEl("rename_0").value = "Camara 1B";
onFetchHook = async (url, method) => {
    if (method === "POST" && url.endsWith("/sensors/0/rename")) {
        overviewState.devices[0].sensors[0].name = "Camara 1B";
        context.selectDevice("SIMU000000000002");
    }
};
await context.renameSensor(0, getEl("renameBtn0"));
onFetchHook = null;
assert.ok(!getEl("statusArea").textContent.includes("diferente do nome enviado"), "False mismatch warning after tab switch!");

// Verify #21 fix 2: DbStateWriteFailed does not say "Não foi possível ..."
const parts = context.falha("criar o usuário", {
    status: 500,
    type: "DbStateWriteFailed",
    message: "O usuário 'joao' foi criado no aparelho, mas falhou ao gravar db_state.json",
});
const msgText = parts.map((p) => (typeof p === "string" ? p : p.textContent)).join("");
assert.ok(!msgText.includes("Não foi possível"), `Contradictory DbStateWriteFailed title: ${msgText}`);
assert.ok(msgText.includes("Ação aplicada no aparelho"), `Expected clear DbStateWriteFailed title: ${msgText}`);

// Verify #21 fix 3: selectDevice hides and clears #oneTimePassBanner
context.mostrarSenha("Senha temporária: ", "ABCD1234");
assert.equal(getEl("oneTimePassBanner").hidden, false);
context.selectDevice("SIMU000000000001");
assert.equal(getEl("oneTimePassBanner").hidden, true);
assert.equal(getEl("oneTimePassBanner").textContent, "");

assert.deepEqual(renderErrors, [], "The lab must render the complete overview");
assert.deepEqual(contractErrors, [], `Contract errors: ${contractErrors.join("; ")}`);
console.log(`OK: lab JS contract verified (${calls.length} fetch calls, ${mutating.length} mutating, 3 #21 UI behaviors)`);
