// Módulo de Chat Civil Conversacional (Sin Casilleros + Memoria Multi-Turno + RAG + IA opcional)
import { addCitationToTray, apiDelete, apiGet, apiPost, esc, showToast, state } from "./api.js";
import { openDocumentViewer } from "./search.js";

function renderMarkdownLite(raw) {
  const safe = esc(raw || "");
  let html = safe.replace(/```(?:text)?\n([\s\S]*?)```/g, (_, code) => `<pre class="chat-code-block">${code}</pre>`);
  html = html.replace(/^### (.+)$/gm, "<h3>$1</h3>");
  html = html.replace(/^&gt; (.+)$/gm, "<blockquote>$1</blockquote>");
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/^- (.+)$/gm, "<li>$1</li>");
  html = html.replace(/(<li>[\s\S]*?<\/li>)(?=\n(?!<li>)|$)/g, "<ul>$1</ul>");
  html = html.replace(/\n{2,}/g, "<br><br>").replace(/\n/g, "<br>");
  html = html.replace(/<br>(<\/?(?:h3|ul|li|pre|blockquote)>)/g, "$1").replace(/(<\/(?:h3|ul|pre|blockquote)>)<br>/g, "$1");
  return html;
}

function renderMessageBubble(msg) {
  const isUser = msg.role === "user";
  const meta = msg.metadata || {};
  const sources = meta.sources || [];
  const actions = meta.actions || [];
  const timeStr = (msg.created_at || "").slice(11, 16);

  let extras = "";

  if (!isUser && actions.length) {
    extras += `
      <div class="chat-actions-row">
        ${actions
          .map((a, idx) => {
            const payload = esc(JSON.stringify(a));
            const cls = a.type === "export_docx" ? "btn-gold" : "btn-primary";
            return `<button type="button" class="btn btn-sm ${cls} chat-action-btn" data-action='${payload}' data-idx="${idx}">${esc(a.label)}</button>`;
          })
          .join("")}
      </div>
    `;
  }

  if (!isUser && sources.length) {
    extras += `
      <div class="chat-sources-wrap">
        <div class="chat-sources-title">📚 Fuentes verificadas de tu biblioteca (${sources.length}) — clic para abrir el PDF en la página exacta:</div>
        <div class="chat-sources-grid">
          ${sources
            .map(
              (s) => `
            <div class="chat-source-card">
              <div class="chat-source-head">
                <strong class="chat-source-link" data-doc="${s.document_id}" data-page="${s.page_number}">${esc(s.title)}</strong>
                <span class="pill pill-blue">Pág. ${s.page_number}/${s.total_pages || "?"}</span>
              </div>
              <div class="chat-source-snippet">"${esc((s.snippet || "").slice(0, 190))}"</div>
              <div class="chat-source-btns">
                <button type="button" class="btn btn-sm btn-primary chat-open-pdf" data-doc="${s.document_id}" data-page="${s.page_number}">👁 Abrir PDF pág. ${s.page_number}</button>
                <button type="button" class="btn btn-sm btn-gold chat-cite-btn"
                  data-title="${esc(s.title)}"
                  data-page="${s.page_number}"
                  data-path="${esc(s.file_path || "")}"
                  data-excerpt="${esc(s.snippet || "")}">📌 + Citar</button>
              </div>
            </div>
          `
            )
            .join("")}
        </div>
      </div>
    `;
  }

  return `
    <div class="chat-row ${isUser ? "chat-row-user" : "chat-row-assistant"}">
      <div class="chat-avatar">${isUser ? "👤" : "🏛"}</div>
      <div class="chat-bubble">
        <div class="chat-bubble-meta">
          <strong>${isUser ? "Vos" : "LEX CIVIL AR"}</strong>
          ${!isUser && meta.llm_provider && meta.llm_provider !== "offline" ? `<span class="pill pill-purple">IA: ${esc(meta.llm_provider)}</span>` : ""}
          <span>${esc(timeStr)}</span>
        </div>
        <div class="chat-bubble-body">${isUser ? esc(msg.content).replace(/\n/g, "<br>") : renderMarkdownLite(msg.content)}</div>
        ${extras}
      </div>
    </div>
  `;
}

function wireMessageInteractions(container) {
  container.querySelectorAll(".chat-open-pdf, .chat-source-link").forEach((el) => {
    el.addEventListener("click", () => openDocumentViewer(Number(el.dataset.doc), Number(el.dataset.page)));
  });

  container.querySelectorAll(".chat-cite-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      addCitationToTray({
        title: btn.dataset.title,
        page_number: Number(btn.dataset.page),
        file_path: btn.dataset.path,
        excerpt: btn.dataset.excerpt,
      });
    });
  });

  container.querySelectorAll(".chat-action-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      let action = {};
      try {
        action = JSON.parse(btn.dataset.action || "{}");
      } catch {
        return;
      }
      if (action.type === "switch_view") {
        window.switchAppView(action.view);
      } else if (action.type === "open_case") {
        state.activeCaseId = action.case_id;
        window.switchAppView("cases");
      } else if (action.type === "open_map") {
        if (action.process_type) state.currentMapId = action.process_type;
        window.switchAppView("map");
      } else if (action.type === "open_draft") {
        window.switchAppView("drafter");
        setTimeout(async () => {
          try {
            const data = await apiGet("/api/drafts");
            const found = (data.drafts || []).find((d) => d.id === Number(action.draft_id));
            if (found) {
              document.getElementById("draft-title").value = found.title;
              document.getElementById("draft-jur").value = found.jurisdiction || "PBA";
              document.getElementById("draft-body").value = found.body_text || "";
              showToast("✍ Borrador cargado en el Taller");
            }
          } catch {}
        }, 200);
      } else if (action.type === "export_docx") {
        try {
          const data = await apiGet("/api/drafts");
          const found = (data.drafts || []).find((d) => d.id === Number(action.draft_id));
          if (!found) {
            showToast("No encontré el borrador guardado");
            return;
          }
          let cites = [];
          try {
            cites = JSON.parse(found.citations_json || "[]");
          } catch {}
          const res = await fetch("/api/drafts/export-docx", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              title: found.title,
              body_text: found.body_text,
              case_id: found.case_id || null,
              citations: cites,
            }),
          });
          if (!res.ok) throw new Error("Error exportando .docx");
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `${found.title.replace(/[^\w\s-]/g, "").slice(0, 60)}.docx`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
          showToast("📄 Escrito exportado a Word (.docx)");
        } catch (err) {
          showToast(`Error: ${err.message}`);
        }
      } else if (action.type === "prompt" && action.text) {
        await sendChatPrompt(action.text);
      }
    });
  });
}

export function syncChatCaseSelector() {
  const sel = document.getElementById("chat-case-select");
  if (!sel) return;
  const prev = sel.value;
  sel.innerHTML = `<option value="">📁 Causa: Automática (detectar del chat)</option>`;
  for (const c of state.cases || []) {
    const opt = document.createElement("option");
    opt.value = String(c.id);
    opt.textContent = `📁 #${c.id} ${c.caratula} (${c.jurisdiction})`;
    sel.appendChild(opt);
  }
  if (prev && [...sel.options].some((o) => o.value === prev)) sel.value = prev;
}

function updateProviderBadge(settings) {
  const badge = document.getElementById("chat-provider-badge");
  if (!badge) return;
  const map = { offline: "Local Offline", gemini: "Gemini API", openai: "OpenAI API", ollama: "Ollama Local" };
  badge.textContent = map[settings?.provider || "offline"] || "Local Offline";
}

export async function loadChatHistory() {
  syncChatCaseSelector();
  const box = document.getElementById("chat-messages");
  if (!box) return;
  try {
    const data = await apiGet("/api/chat/history");
    updateProviderBadge(data.settings);
    const msgs = data.messages || [];
    if (!msgs.length) {
      box.innerHTML = `
        <div class="chat-welcome">
          <div class="chat-welcome-icon">🏛️</div>
          <h2>Hablame directo — Estrategia Civil CABA y PBA</h2>
          <p>Consultame sobre Daños y Perjuicios, Reclamos ante Aseguradoras (art. 56 Ley 17.418), Sucesiones, Familia, Consumidor, Desalojos, Ejecutivos o Amparos de Salud. Ejecuto las 5 calculadoras civiles, busco en tu biblioteca letra por letra y armo borradores listos para exportar a Word (.docx).</p>
          <p class="muted" style="margin-top:8px;">Probá cualquiera de los botones rápidos de arriba o escribí directamente abajo.</p>
        </div>
      `;
      return;
    }
    box.innerHTML = msgs.map(renderMessageBubble).join("");
    wireMessageInteractions(box);
    box.scrollTop = box.scrollHeight;
  } catch (err) {
    box.innerHTML = `<p class="muted">Error cargando chat: ${esc(err.message)}</p>`;
  }
}

export async function sendChatPrompt(textOverride = null) {
  const input = document.getElementById("chat-input");
  const msg = (textOverride !== null ? textOverride : input.value).trim();
  if (!msg) return;

  if (textOverride === null) input.value = "";
  const box = document.getElementById("chat-messages");
  const sendBtn = document.getElementById("btn-chat-send");
  const caseVal = document.getElementById("chat-case-select")?.value;
  const caseId = caseVal ? Number(caseVal) : null;

  const welcome = box.querySelector(".chat-welcome");
  if (welcome) welcome.remove();

  const tempUserHtml = renderMessageBubble({ role: "user", content: msg, created_at: new Date().toISOString() });
  const typingId = `typing-${Date.now()}`;
  box.insertAdjacentHTML(
    "beforeend",
    tempUserHtml +
      `<div class="chat-row chat-row-assistant" id="${typingId}"><div class="chat-avatar">🏛</div><div class="chat-bubble"><div class="muted">Analizando CPCCN / CPCCBA / CCCN, buscando en tu biblioteca civil y cruzando fallos...</div></div></div>`
  );
  box.scrollTop = box.scrollHeight;
  sendBtn.disabled = true;

  try {
    const res = await apiPost("/api/chat/send", { message: msg, case_id: caseId });
    document.getElementById(typingId)?.remove();

    const wrapper = document.createElement("div");
    wrapper.innerHTML = renderMessageBubble(res.assistant_message);
    const node = wrapper.firstElementChild;
    box.appendChild(node);
    wireMessageInteractions(node);
    box.scrollTop = box.scrollHeight;

    if (res.assistant_message?.metadata?.created_case_id) {
      const cdata = await apiGet("/api/cases");
      state.cases = cdata.cases || [];
      syncChatCaseSelector();
      const sel = document.getElementById("chat-case-select");
      if (sel) sel.value = String(res.assistant_message.metadata.created_case_id);
      document.getElementById("badge-cases").textContent = String(state.cases.length);
    }
  } catch (err) {
    document.getElementById(typingId)?.remove();
    showToast(`Error en chat: ${err.message}`);
  } finally {
    sendBtn.disabled = false;
    input.focus();
  }
}

export function initChatModule() {
  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");

  form?.addEventListener("submit", (e) => {
    e.preventDefault();
    sendChatPrompt();
  });

  input?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChatPrompt();
    }
  });

  document.querySelectorAll("#chat-quick-chips .chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => sendChatPrompt(btn.dataset.prompt));
  });

  document.getElementById("btn-chat-clear")?.addEventListener("click", async () => {
    await apiDelete("/api/chat/history");
    await loadChatHistory();
    showToast("💬 Nueva conversación iniciada");
  });

  const openSettings = async () => {
    try {
      const s = await apiGet("/api/chat/settings");
      document.getElementById("cs-provider").value = s.provider || "offline";
      document.getElementById("cs-model").value = s.model || "gemini-2.5-flash";
      document.getElementById("cs-apikey").value = s.api_key_masked || "";
      document.getElementById("cs-ollama-model").value = s.ollama_model || "llama3.1:8b";
    } catch {}
    document.getElementById("chat-settings-modal").classList.remove("hidden");
  };

  document.getElementById("btn-chat-settings")?.addEventListener("click", openSettings);
  document.getElementById("chat-settings-close")?.addEventListener("click", () => {
    document.getElementById("chat-settings-modal").classList.add("hidden");
  });
  document.getElementById("chat-settings-cancel")?.addEventListener("click", () => {
    document.getElementById("chat-settings-modal").classList.add("hidden");
  });

  document.getElementById("chat-settings-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const saved = await apiPost("/api/chat/settings", {
        provider: document.getElementById("cs-provider").value,
        model: document.getElementById("cs-model").value.trim(),
        api_key: document.getElementById("cs-apikey").value.trim(),
        ollama_model: document.getElementById("cs-ollama-model").value.trim(),
      });
      updateProviderBadge(saved);
      document.getElementById("chat-settings-modal").classList.add("hidden");
      showToast("⚙️ Configuración del Chat guardada");
    } catch (err) {
      showToast(`Error: ${err.message}`);
    }
  });

  window.sendToChat = (promptText) => {
    window.switchAppView("chat");
    const ta = document.getElementById("chat-input");
    if (ta) {
      ta.value = promptText;
      ta.focus();
    }
  };
}
