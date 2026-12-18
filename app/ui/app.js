"use strict";

const $ = (s) => document.querySelector(s);
const els = {
  input: $("#input"), backdrop: $("#backdrop"), editor: $("#editor"),
  doc: $("#doc"), empty: $("#empty"), emptyText: $("#emptyText"), output: $("#output"),
  status: $("#status"), statusText: $("#statusText"),
  switch: $(".switch"), modeHint: $("#modeHint"),
  inCount: $("#inCount"), summary: $("#summary"),
  key: $("#key"), keyList: $("#keyList"),
  btnCopy: $("#btnCopy"), btnSave: $("#btnSave"), btnKey: $("#btnKey"),
  toast: $("#toast"), fileInput: $("#fileInput"),
};

const IN_BROWSER = new URLSearchParams(location.search).has("browser");

const state = { mode: "total", ready: false, req: 0, result: null, inkNext: false, timer: null,
                slm: { enabled: false }, slmTimer: null };

const HINTS = {
  total: "Cada dado vira um rótulo genérico, como <b>[PESSOA]</b>. Não dá para desfazer.",
  pseudo: "Cada dado vira um apelido fixo, como <b>PESSOA_1</b>, e você recebe uma chave para reverter.",
};

const NAMES = {
  "PESSOA": ["nome", "nomes"], "LOCAL": ["local", "locais"], "CEP": ["CEP", "CEPs"],
  "ENDEREÇO": ["endereço", "endereços"], "PLACA": ["placa", "placas"],
  "ORGANIZAÇÃO": ["organização", "organizações"], "EMAIL": ["e-mail", "e-mails"],
  "TELEFONE": ["telefone", "telefones"], "CPF": ["CPF", "CPFs"], "CNPJ": ["CNPJ", "CNPJs"],
  "RG": ["RG", "RGs"], "CNH": ["CNH", "CNHs"], "PIS": ["PIS", "PIS"], "CNS": ["cartão do SUS", "cartões do SUS"],
  "TÍTULO_ELEITOR": ["título de eleitor", "títulos de eleitor"], "RENAVAM": ["RENAVAM", "RENAVAMs"],
  "PROCESSO": ["processo", "processos"], "PASSAPORTE": ["passaporte", "passaportes"],
  "CONTA_BANCÁRIA": ["dado bancário", "dados bancários"], "CHAVE_PIX": ["chave Pix", "chaves Pix"],
  "DATA": ["data", "datas"], "CARTÃO": ["cartão", "cartões"],
  "IBAN": ["IBAN", "IBANs"], "IP": ["endereço IP", "endereços IP"], "URL": ["link", "links"],
  "CREDENCIAL": ["credencial", "credenciais"], "USUÁRIO": ["usuário", "usuários"], "MAC": ["endereço MAC", "endereços MAC"],
  "CÓDIGO": ["código", "códigos"], "REGISTRO_PROFISSIONAL": ["registro profissional", "registros profissionais"],
  "CHASSI": ["chassi", "chassis"], "DADO_SENSÍVEL": ["dado sensível", "dados sensíveis"],
  "VALOR": ["valor", "valores"], "COORDENADA": ["coordenada", "coordenadas"], "DADO_PESSOAL": ["dado pessoal", "dados pessoais"],
};
const GROUP_OF = {
  PESSOA: "person", LOCAL: "place", "ENDEREÇO": "place", CEP: "place", "ORGANIZAÇÃO": "org",
  EMAIL: "contact", TELEFONE: "contact", CPF: "doc", CNPJ: "doc", RG: "doc", CNH: "doc", PIS: "doc",
  CNS: "doc", "TÍTULO_ELEITOR": "doc", RENAVAM: "doc", PROCESSO: "doc", PLACA: "doc", PASSAPORTE: "doc",
  DATA: "date", "CARTÃO": "money", IBAN: "money", "CONTA_BANCÁRIA": "money", CHAVE_PIX: "money",
  IP: "web", URL: "web",
  CREDENCIAL: "secret", "USUÁRIO": "secret", MAC: "secret", "CÓDIGO": "doc", REGISTRO_PROFISSIONAL: "doc",
  CHASSI: "doc", "DADO_SENSÍVEL": "sensitive", VALOR: "money", COORDENADA: "place", DADO_PESSOAL: "person",
};

const EXAMPLE =
`Olá, meu nome é Maria Fernanda Souza e moro na Rua das Flores, 123, em Fortaleza (CEP 60115-170).

Meu CPF é 529.982.247-25 e o CNPJ da minha empresa, Padaria Bom Pão Ltda, é 11.222.333/0001-81. Pode me ligar no (85) 98765-4321 ou escrever para maria.souza@gmail.com.

Nasci em 14/03/1988. Ontem falei com João Pereira sobre o contrato; a Maria Fernanda Souza assina amanhã.`;

/* ------------------------------------------------------------ Python bridge */
function bridgeReady() {
  if (IN_BROWSER || (window.pywebview && window.pywebview.api)) return Promise.resolve();
  return new Promise((res) => window.addEventListener("pywebviewready", res, { once: true }));
}
async function api(name, ...args) {
  if (!IN_BROWSER) return window.pywebview.api[name](...args);
  const r = await fetch("/api/" + name, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args),
  });
  return r.json();
}

/* ------------------------------------------------------------------ status */
function setStatus(kind, text) {
  els.status.dataset.state = kind;
  els.statusText.textContent = text;
}

async function waitForEngine() {
  setStatus("loading", "Preparando o modelo…");
  els.output.classList.add("loading");
  els.emptyText.textContent = "Preparando o modelo de português. Leva alguns segundos.";
  let s;
  for (;;) {
    s = await api("status");
    if (s.ready) break;
    if (s.error) {
      setStatus("error", "Não foi possível iniciar");
      els.output.classList.remove("loading");
      els.emptyText.textContent =
        "O modelo de português não foi encontrado. Rode o instalador de novo para corrigir. (" + s.error + ")";
      return;
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  state.ready = true;
  updateSlmState(s.slm);
  els.output.classList.remove("loading");
  setStatus("ok", "Pronto. Funciona sem internet");
  showEmpty();
  run();
}

/* ---------------------------------------------------------------- processing */
function schedule(delay = 220) {
  clearTimeout(state.timer);
  state.timer = setTimeout(run, delay);
}

async function run() {
  if (!state.ready) return;
  const text = els.input.value;
  const id = ++state.req;
  if (!text.trim()) {
    state.result = null;
    renderBackdrop(null);
    showEmpty();
    return;
  }
  const res = await api("process", text, state.mode, false);
  if (id !== state.req || !res) return; // a newer request has arrived
  state.result = res;
  render(res);
  scheduleSlm(id, text);
}

/* ------------------------------------------------------- local AI (Ollama) */
// The instant result comes from the fast detectors. When the local AI is on, the text is
// sent to it once typing pauses, and the result is redrawn if it found anything more.
function scheduleSlm(id, text) {
  clearTimeout(state.slmTimer);
  const badge = $("#slmBadge");
  if (!state.slm.enabled) { badge.hidden = true; return; }
  state.slmTimer = setTimeout(async () => {
    if (id !== state.req) return;
    badge.hidden = false;
    badge.dataset.state = "running";
    badge.textContent = "IA local revisando…";
    const res = await api("process", text, state.mode, true);
    if (id !== state.req || !res) return;
    const st = await api("status");
    updateSlmState(st.slm);
    if (state.slm.error) {
      badge.dataset.state = "error";
      badge.textContent = "IA local indisponível";
      badge.title = state.slm.error;
      return;
    }
    badge.dataset.state = "done";
    badge.textContent = "Revisado pela IA local";
    badge.title = "";
    state.result = res;
    render(res);
  }, 900);
}

function updateSlmState(slm) {
  state.slm = slm || { enabled: false };
  if (!state.slm.enabled) $("#slmBadge").hidden = true;
}

/* --------------------------------------------------------------- rendering */
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function render(res) {
  // result
  let html = "", pos = 0;
  res.output_spans.forEach((s, i) => {
    html += esc(res.text.slice(pos, s.start));
    const val = res.text.slice(s.start, s.end);
    if (res.mode === "pseudo") {
      html += `<span class="tag" data-group="${s.group}" data-i="${i}" data-orig="${esc(s.original)}" style="--i:${i}">${esc(val)}</span>`;
    } else {
      html += `<span class="bar" data-i="${i}" style="--i:${i}">${esc(val.replace(/^\[|\]$/g, ""))}</span>`;
    }
    pos = s.end;
  });
  html += esc(res.text.slice(pos));

  els.doc.classList.remove("inking");
  els.doc.innerHTML = html;
  if (state.inkNext) {
    void els.doc.offsetWidth; // restart the animation
    els.doc.classList.add("inking");
    state.inkNext = false;
  }
  els.doc.hidden = false;
  els.empty.hidden = true;
  els.btnCopy.disabled = els.btnSave.disabled = false;

  renderBackdrop(res);
  renderSummary(res.counts);
  renderKey(res);
}

function renderBackdrop(res) {
  const text = els.input.value;
  if (!res || res.source !== text) {
    els.backdrop.textContent = text + "\n";
    return;
  }
  let html = "", pos = 0;
  res.input_spans.forEach((s, i) => {
    html += esc(text.slice(pos, s.start)) + `<mark data-i="${i}">${esc(text.slice(s.start, s.end))}</mark>`;
    pos = s.end;
  });
  els.backdrop.innerHTML = html + esc(text.slice(pos)) + "\n";
  syncScroll();
}

function countsToHtml(counts) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  const items = entries.map(([type, n]) => {
    const [one, many] = NAMES[type] || [type, type];
    return `<span class="summary-item" data-group="${GROUP_OF[type] || "web"}">${n} ${n === 1 ? one : many}</span>`;
  });
  if (items.length <= 1) return items.join("");
  return items.slice(0, -1).join(", ") + " e " + items[items.length - 1];
}

function renderSummary(counts) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  if (!entries.length) {
    els.summary.textContent = "Nenhum dado pessoal encontrado neste texto.";
    return;
  }
  const items = entries.map(([type, n]) => {
    const [one, many] = NAMES[type] || [type, type];
    return `<span class="summary-item" data-group="${GROUP_OF[type] || "web"}">${n} ${n === 1 ? one : many}</span>`;
  });
  const list = items.length === 1 ? items[0]
    : items.slice(0, -1).join(", ") + " e " + items[items.length - 1];
  const total = entries.reduce((a, [, n]) => a + n, 0);
  els.summary.innerHTML = `${total === 1 ? "Substituído" : "Substituídos"}: ${list}.`;
}

function renderKey(res) {
  if (res.mode !== "pseudo" || !res.mapping.length) {
    els.key.hidden = true;
    return;
  }
  els.keyList.innerHTML = res.mapping.map((m) =>
    `<span class="tag" data-group="${m.group}">${esc(m.alias)}</span><span class="orig" title="${esc(m.original)}">${esc(m.original)}</span>`
  ).join("");
  els.key.hidden = false;
}

function showEmpty() {
  els.doc.hidden = true;
  els.doc.innerHTML = "";
  els.empty.hidden = false;
  els.emptyText.textContent = "O resultado aparece aqui enquanto você digita.";
  els.summary.textContent = "Nenhum texto ainda.";
  els.key.hidden = true;
  els.btnCopy.disabled = els.btnSave.disabled = true;
}

function syncScroll() { els.backdrop.scrollTop = els.input.scrollTop; }

function updateCount() {
  const n = els.input.value.length;
  els.inCount.textContent = n
    ? `${n.toLocaleString("pt-BR")} caractere${n === 1 ? "" : "s"}`
    : "Você também pode arrastar um arquivo .txt ou .pdf para cá.";
}

/* ------------------------------------------------------------------ modes */
function setMode(mode) {
  if (mode === state.mode) return;
  state.mode = mode;
  els.switch.dataset.mode = mode;
  els.switch.querySelectorAll("button").forEach((b) =>
    b.setAttribute("aria-checked", String(b.dataset.mode === mode)));
  els.modeHint.innerHTML = HINTS[mode];
  state.inkNext = true;
  schedule(0);
}

/* ----------------------------------------------------------------- actions */
function setInput(text) {
  els.input.value = text;
  els.input.scrollTop = 0;
  updateCount();
  renderBackdrop(null);
  state.inkNext = true;
  schedule(0);
  els.input.focus();
}

function toast(msg) {
  els.toast.textContent = msg;
  els.toast.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => els.toast.classList.remove("show"), 1600);
}

async function copyResult() {
  if (!state.result) return;
  const text = state.result.text;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
  els.btnCopy.textContent = "Copiado";
  setTimeout(() => (els.btnCopy.textContent = "Copiar"), 1400);
}

async function saveText(content, filename, okMsg) {
  if (IN_BROWSER) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([content], { type: "text/plain;charset=utf-8" }));
    a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    toast(okMsg);
    return;
  }
  if (await api("save_file", content, filename)) toast(okMsg);
}

async function openFile() {
  if (IN_BROWSER) return els.fileInput.click();
  const f = await api("open_file");
  if (f) { setInput(f.text); toast(`${f.name} aberto`); }
}

function readDroppedFile(file) {
  if (/\.pdf$/i.test(file.name) || file.type === "application/pdf") return startPdfFromFile(file);
  const reader = new FileReader();
  reader.onload = () => { setInput(String(reader.result)); toast(`${file.name} aberto`); };
  reader.readAsText(file, "utf-8");
}

/* ------------------------------------------------------------------ events */
els.input.addEventListener("input", (e) => {
  updateCount();
  renderBackdrop(state.result && state.result.source === els.input.value ? state.result : null);
  if (e.inputType === "insertFromPaste" || e.inputType === "insertFromDrop") state.inkNext = true;
  schedule();
});
els.input.addEventListener("scroll", syncScroll);
els.switch.addEventListener("click", (e) => {
  const b = e.target.closest("button[data-mode]");
  if (b) setMode(b.dataset.mode);
});
els.switch.addEventListener("keydown", (e) => {
  if (e.key === "ArrowLeft") setMode("total");
  if (e.key === "ArrowRight") setMode("pseudo");
});

$("#btnExample").addEventListener("click", () => setInput(EXAMPLE));
$("#btnClear").addEventListener("click", () => setInput(""));
$("#btnOpen").addEventListener("click", openFile);
els.btnCopy.addEventListener("click", copyResult);
els.btnSave.addEventListener("click", () =>
  state.result && saveText(state.result.text, "texto-anonimizado.txt", "Arquivo salvo"));
els.btnKey.addEventListener("click", () => {
  if (!state.result) return;
  const key = Object.fromEntries(state.result.mapping.map((m) => [m.alias, m.original]));
  saveText(JSON.stringify(key, null, 2), "chave-pseudonimos.json", "Chave exportada");
});
els.fileInput.addEventListener("change", () => {
  const f = els.fileInput.files[0];
  if (f) readDroppedFile(f);
  els.fileInput.value = "";
});

// drag and drop a file
["dragenter", "dragover"].forEach((t) => els.editor.addEventListener(t, (e) => {
  if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); els.editor.classList.add("dragging"); }
}));
["dragleave", "drop"].forEach((t) => els.editor.addEventListener(t, () => els.editor.classList.remove("dragging")));
els.editor.addEventListener("drop", (e) => {
  const f = e.dataTransfer.files[0];
  if (f) { e.preventDefault(); readDroppedFile(f); }
});

// hovering a replaced item highlights its original on the other side
els.doc.addEventListener("mouseover", (e) => {
  const s = e.target.closest("[data-i]");
  document.querySelectorAll(".lit").forEach((x) => x.classList.remove("lit"));
  if (s) els.backdrop.querySelector(`mark[data-i="${s.dataset.i}"]`)?.classList.add("lit");
});
els.doc.addEventListener("mouseleave", () =>
  document.querySelectorAll(".lit").forEach((x) => x.classList.remove("lit")));

/* -------------------------------------------------------------------- PDF */
const pdf = {
  panel: $("#pdfPanel"), title: $("#pdfTitle"), message: $("#pdfMessage"), bar: $("#pdfBar"),
  stats: $("#pdfStats"), warn: $("#pdfWarn"), actions: $("#pdfActions"),
  save: $("#btnPdfSave"), key: $("#btnPdfKey"), close: $("#btnPdfClose"), input: $("#pdfInput"),
  job: null, report: null, timer: null,
};

function pdfShow(name) {
  pdf.panel.hidden = false;
  pdf.panel.dataset.state = "running";
  pdf.title.textContent = name;
  pdf.message.textContent = "Abrindo o PDF…";
  pdf.bar.style.width = "0";
  pdf.bar.classList.add("indeterminate");
  pdf.stats.hidden = pdf.warn.hidden = pdf.actions.hidden = true;
}

async function startPdf() {
  if (!state.ready) return toast("O programa ainda está carregando.");
  if (IN_BROWSER) return pdf.input.click();
  const res = await api("pick_pdf", state.mode);
  if (res) handleStart(res, "");
}

function startPdfFromFile(file) {
  if (!state.ready) return toast("O programa ainda está carregando.");
  pdfShow(file.name);
  const reader = new FileReader();
  reader.onload = async () => {
    const b64 = String(reader.result).split(",")[1] || "";
    handleStart(await api("start_pdf_bytes", file.name, b64, state.mode), file.name);
  };
  reader.readAsDataURL(file);
}

function handleStart(res, name) {
  if (res.error) { pdf.panel.hidden = true; return toast(res.error); }
  pdf.job = res.job;
  pdfShow(name || "PDF");
  pollPdf();
}

async function pollPdf() {
  const st = await api("pdf_status", pdf.job);
  if (st.name) pdf.title.textContent = st.name;
  if (st.state === "running") {
    pdf.message.textContent = st.message;
    if (st.total) {
      pdf.bar.classList.remove("indeterminate");
      pdf.bar.style.width = `${Math.round((st.page / st.total) * 100)}%`;
    }
    pdf.timer = setTimeout(pollPdf, 350);
    return;
  }
  pdf.panel.dataset.state = st.state;
  pdf.bar.classList.remove("indeterminate");
  if (st.state === "error") {
    pdf.message.textContent = "Não foi possível anonimizar este PDF: " + st.message;
    pdf.actions.hidden = false;
    pdf.save.hidden = true;
    pdf.key.hidden = true;
    return;
  }
  const r = (pdf.report = st.report);
  pdf.bar.style.width = "100%";
  const total = Object.values(r.counts).reduce((a, b) => a + b, 0);
  pdf.message.innerHTML = total
    ? `Substituídos: ${countsToHtml(r.counts)}.`
    : "Nenhum dado pessoal encontrado. O arquivo foi limpo de metadados mesmo assim.";
  pdf.stats.innerHTML = [
    `<li>${r.pages} página${r.pages === 1 ? "" : "s"}</li>`,
    r.ocr_pages ? `<li>${r.ocr_pages} lida${r.ocr_pages === 1 ? "" : "s"} por OCR</li>` : "",
    `<li>${String(r.seconds).replace(".", ",")} s</li>`,
  ].join("");
  pdf.stats.hidden = false;
  if (r.unprocessed_pages.length) {
    const pages = r.unprocessed_pages.join(", ");
    pdf.warn.textContent = r.ocr_missing
      ? `Atenção: a(s) página(s) ${pages} são imagens (documento escaneado) e não foram anonimizadas. ` +
        "Instale o leitor de PDFs escaneados (veja o LEIA-ME) e tente de novo."
      : `Atenção: não foi possível ler o texto da(s) página(s) ${pages}. Elas não foram anonimizadas.`;
    pdf.warn.hidden = false;
  }
  pdf.save.hidden = false;
  pdf.key.hidden = !(r.mapping && r.mapping.length);
  pdf.actions.hidden = false;
}

async function savePdf() {
  if (IN_BROWSER) {
    const a = document.createElement("a");
    a.href = `/api/pdf_download/${pdf.job}`;
    a.click();
    return toast("PDF baixado");
  }
  if (await api("save_pdf", pdf.job)) toast("PDF salvo");
}

pdf.save.addEventListener("click", savePdf);
pdf.key.addEventListener("click", () => {
  const key = Object.fromEntries(pdf.report.mapping.map((m) => [m.alias, m.original]));
  saveText(JSON.stringify(key, null, 2), "chave-pseudonimos.json", "Chave exportada");
});
pdf.close.addEventListener("click", () => { clearTimeout(pdf.timer); pdf.panel.hidden = true; });
pdf.input.addEventListener("change", () => {
  const f = pdf.input.files[0];
  if (f) startPdfFromFile(f);
  pdf.input.value = "";
});
$("#btnPdf").addEventListener("click", startPdf);

/* --------------------------------------------------------------- settings */
const set = {
  modal: $("#settings"), url: $("#slmUrl"), model: $("#slmModel"), list: $("#slmModelList"),
  enabled: $("#slmEnabled"), result: $("#slmResult"), remote: $("#slmRemote"), fast: $("#pdfFast"),
};

function isLocalUrl(u) {
  try {
    const h = new URL(u).hostname.toLowerCase();
    return ["localhost", "127.0.0.1", "::1", "[::1]"].includes(h) || h.endsWith(".localhost");
  } catch { return true; }
}

function setResult(text, kind) {
  set.result.className = "muted small" + (kind ? ` ${kind}-line` : "");
  set.result.textContent = text;
}

async function openSettings() {
  const cfg = await api("get_settings");
  document.querySelectorAll("[data-hide]").forEach((cb) => (cb.checked = cfg.hide[cb.dataset.hide] !== false));
  set.enabled.checked = !!cfg.slm.enabled;
  set.url.value = cfg.slm.url || "http://localhost:11434";
  set.model.value = cfg.slm.model || "";
  set.list.innerHTML = cfg.suggested_models.map((m) => `<option value="${esc(m)}">`).join("");
  set.fast.checked = !!cfg.pdf.fast_mode;
  set.remote.hidden = isLocalUrl(set.url.value);
  set.result.className = "muted small";
  set.result.innerHTML = 'Sem o Ollama? Instale em ollama.com e rode no terminal: <code>ollama pull qwen2.5:3b</code>';
  set.modal.hidden = false;
  set.modal.querySelector("input").focus();
}

function closeSettings() { set.modal.hidden = true; }

async function findModels() {
  setResult("Procurando modelos…");
  const r = await api("slm_models", set.url.value.trim());
  if (!r.ok) return setResult(r.error, "err");
  if (!r.models.length) return setResult("O Ollama está rodando, mas não tem modelos. Rode: ollama pull qwen2.5:3b", "err");
  set.list.innerHTML = r.models.map((m) => `<option value="${esc(m)}">`).join("");
  if (!set.model.value) set.model.value = r.models[0];
  setResult(`Modelos instalados: ${r.models.join(", ")}`, "ok");
}

async function testModel() {
  if (!set.model.value.trim()) return setResult("Escolha um modelo primeiro.", "err");
  setResult("Testando… a primeira resposta pode levar alguns segundos.");
  const r = await api("slm_test", set.url.value.trim(), set.model.value.trim());
  if (!r.ok) return setResult(r.error, "err");
  const found = (r.sample || []).map((x) => x.text).join(", ");
  setResult(found ? `Funcionando. No texto de teste, a IA encontrou: ${found}.` : "Conectou, mas a IA não encontrou nada no texto de teste. Tente outro modelo.", found ? "ok" : "err");
}

async function saveSettings() {
  const hide = {};
  document.querySelectorAll("[data-hide]").forEach((cb) => (hide[cb.dataset.hide] = cb.checked));
  const res = await api("save_settings", {
    hide,
    slm: { enabled: set.enabled.checked, url: set.url.value, model: set.model.value },
    pdf: { fast_mode: set.fast.checked },
  });
  updateSlmState(res.slm);
  closeSettings();
  if (res.slm.enabled && res.slm.error) toast("IA local: " + res.slm.error);
  else toast("Configurações salvas");
  state.inkNext = true;
  schedule(0);
}

$("#btnSettings").addEventListener("click", openSettings);
$("#btnSettingsClose").addEventListener("click", closeSettings);
$("#btnSettingsCancel").addEventListener("click", closeSettings);
$("#btnSettingsSave").addEventListener("click", saveSettings);
$("#btnSlmModels").addEventListener("click", findModels);
$("#btnSlmTest").addEventListener("click", testModel);
set.url.addEventListener("input", () => (set.remote.hidden = isLocalUrl(set.url.value)));
set.modal.addEventListener("click", (e) => { if (e.target === set.modal) closeSettings(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !set.modal.hidden) closeSettings(); });

// keyboard shortcuts
document.addEventListener("keydown", (e) => {
  const mod = e.ctrlKey || e.metaKey;
  if (!mod) return;
  const k = e.key.toLowerCase();
  if (k === "o") { e.preventDefault(); openFile(); }
  else if (k === "p") { e.preventDefault(); startPdf(); }
  else if (k === "s") { e.preventDefault(); els.btnSave.click(); }
  else if (k === "c" && e.shiftKey) { e.preventDefault(); copyResult(); }
});

/* ------------------------------------------------------------------- startup */
updateCount();
bridgeReady().then(waitForEngine);
