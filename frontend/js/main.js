// Orquestador principal de LEX CIVIL AR
import {
  apiGet,
  clearTray,
  esc,
  fmtNum,
  removeCitationFromTray,
  state,
  updateTrayBadge,
} from "./api.js";
import { initAuditModule, loadAuditDashboard } from "./audit.js";
import { initCalculatorsModule } from "./calculators.js";
import { initCasesModule, loadCasesList } from "./cases.js";
import { initChatModule, loadChatHistory, syncChatCaseSelector } from "./chat.js";
import { initDrafterModule, loadDraftsList, loadTemplatesList } from "./drafter.js";
import { initFlowchartModule, loadProcessMap } from "./flowchart.js";
import { initOnlineModule, loadOnlinePortals } from "./online.js";
import { initPrecedentsModule, loadPrecedentsView } from "./precedents.js";
import { initSearchAndViewer, loadSearchFacets, runLibrarySearch } from "./search.js";

function switchView(viewId) {
  state.currentView = viewId;
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${viewId}`));
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === viewId));

  if (viewId === "chat") {
    loadChatHistory();
  } else if (viewId === "map") {
    loadProcessMap(state.currentMapId);
  } else if (viewId === "cases") {
    loadCasesList(state.activeCaseId);
  } else if (viewId === "search") {
    loadSearchFacets();
    runLibrarySearch();
  } else if (viewId === "drafter") {
    loadTemplatesList();
    loadDraftsList();
  } else if (viewId === "precedents") {
    loadPrecedentsView();
  } else if (viewId === "online") {
    loadOnlinePortals();
  } else if (viewId === "audit") {
    loadAuditDashboard();
  }
}

window.switchAppView = switchView;

async function refreshSidebarStats() {
  try {
    const h = await apiGet("/api/health");
    const uniqueTotal = (h.docs_done || 0) + (h.docs_pending || 0);
    document.getElementById("stat-docs").textContent = `${fmtNum(h.docs_done)} / ${fmtNum(uniqueTotal || h.docs_total)}`;
    document.getElementById("stat-pages").textContent = `${fmtNum(h.total_pages)} (${fmtNum(h.pages_ocr)} OCR${h.pages_needs_ocr ? ` · ${fmtNum(h.pages_needs_ocr)} pend.` : ""})`;
    document.getElementById("stat-words").textContent = fmtNum(h.total_words);
    document.getElementById("stat-sem").textContent = h.semantic_available ? "Activa (ONNX)" : "Pendiente";
    document.getElementById("badge-cases").textContent = String(h.cases_count || 0);
  } catch {}
}

function renderTrayModal() {
  const list = document.getElementById("tray-list");
  if (!state.citationsTray.length) {
    list.innerHTML = `<p class="muted">Todavía no recolectaste citas. Tocá <strong>📌 + Citar</strong> en cualquier libro, fallo o etapa procesal.</p>`;
    return;
  }
  list.innerHTML = state.citationsTray
    .map(
      (c, idx) => `
    <div class="lib-mini-card" style="display:flex;justify-content:space-between;gap:10px;align-items:flex-start;">
      <div>
        <strong>${esc(c.title)} ${c.page_number ? `<span class="pill pill-blue">Pág. ${c.page_number}</span>` : ""} ${c.citation ? `<span class="pill pill-gold">${esc(c.citation)}</span>` : ""}</strong>
        <div class="muted" style="font-size:0.78rem;margin-top:4px;">"${esc((c.excerpt || "").slice(0, 260))}"</div>
      </div>
      <button class="btn btn-sm btn-danger tray-del" data-idx="${idx}">✕</button>
    </div>
  `
    )
    .join("");

  list.querySelectorAll(".tray-del").forEach((btn) => {
    btn.addEventListener("click", () => {
      removeCitationFromTray(Number(btn.dataset.idx));
      renderTrayModal();
    });
  });
}

async function bootstrap() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  const savedTheme = localStorage.getItem("lex_civil_theme") || "dark";
  document.documentElement.dataset.theme = savedTheme;
  document.getElementById("btn-toggle-theme").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("lex_civil_theme", next);
  });

  updateTrayBadge();
  document.getElementById("btn-open-tray").addEventListener("click", () => {
    renderTrayModal();
    document.getElementById("tray-modal").classList.remove("hidden");
  });
  document.getElementById("tray-close").addEventListener("click", () => {
    document.getElementById("tray-modal").classList.add("hidden");
  });
  document.getElementById("tray-clear").addEventListener("click", () => {
    clearTray();
    renderTrayModal();
  });
  document.getElementById("tray-go-drafter").addEventListener("click", () => {
    document.getElementById("tray-modal").classList.add("hidden");
    switchView("drafter");
  });

  initChatModule();
  initFlowchartModule();
  initCalculatorsModule();
  initCasesModule();
  initSearchAndViewer();
  initDrafterModule();
  initPrecedentsModule();
  initOnlineModule();
  initAuditModule();

  try {
    const authSt = await apiGet("/api/auth/status");
    if (authSt.auth_enabled) {
      const logoutBtn = document.getElementById("btn-logout");
      logoutBtn?.classList.remove("hidden");
      logoutBtn?.addEventListener("click", async () => {
        await fetch("/api/auth/logout", { method: "POST" });
        window.location.href = "/login";
      });
    }
  } catch {}

  await refreshSidebarStats();
  await loadCasesList();
  syncChatCaseSelector();
  await loadChatHistory();
  await loadProcessMap("danos_perjuicios");

  setInterval(refreshSidebarStats, 15000);
}

bootstrap();
