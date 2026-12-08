/* HAXAGON Control Tower — vanilla JS, no dependencies, offline-safe. */
(() => {
  "use strict";

  const STAGES = [
    { key: "evidence", label: "근거 수집" },
    { key: "plan", label: "계획" },
    { key: "proposal", label: "생성" },
    { key: "verification", label: "검증" },
    { key: "scenario_analysis", label: "산업 분석" },
    { key: "future_impact", label: "장기 영향" },
    { key: "final_verification", label: "최종 검증" },
    { key: "approval", label: "승인" },
  ];

  const STAGE_LABEL = Object.fromEntries(STAGES.map((s) => [s.key, s.label]));
  STAGE_LABEL.intake = "접수";
  STAGE_LABEL.done = "완료";

  const STATUS_LABEL = {
    pending: "대기",
    running: "실행 중",
    awaiting_approval: "승인 대기",
    approved: "승인됨",
    rejected: "거절됨",
    revision_requested: "수정 요청",
    failed: "실패",
  };

  const DOMAIN_LABEL = {
    general: "일반",
    backend: "백엔드",
    frontend: "프런트엔드",
    security: "보안",
    data: "데이터",
    automation: "자동화",
    platform: "플랫폼",
  };

  const TYPE_LABEL = {
    feature: "기능 개발",
    bugfix: "버그 수정",
    architecture: "아키텍처 결정",
    migration: "마이그레이션",
    research: "리서치",
    audit: "감사",
    automation: "자동화",
  };

  const IMPACT_LABEL = { positive: "긍정", negative: "부정", neutral: "중립" };
  const HORIZON_LABEL = { near_term: "단기", mid_term: "중기", long_term: "장기" };
  const REC_LABEL = { adopt: "채택", consider: "검토", avoid: "회피" };

  const state = {
    meta: null,
    stats: null,
    modules: [],
    tasks: [],
    filter: "",
    currentTask: null,
    artifacts: [],
    activeArtifact: 0,
    sovereignty: null,
    todoConfirm: null,
    decision: null,
    homeExpanded: false,
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const ICON = (name, extra = "") =>
    `<svg class="ico ${extra}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;

  // ---------------------------------------------------------------- utils
  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function parseDate(value) {
    if (!value) return null;
    const text = String(value);
    const normalized = /Z$|[+-]\d{2}:?\d{2}$/.test(text) ? text : `${text}Z`;
    const date = new Date(normalized);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function fmtDate(value) {
    const date = parseDate(value);
    if (!date) return "–";
    const now = new Date();
    const sameDay = (a, b) =>
      a.getFullYear() === b.getFullYear() &&
      a.getMonth() === b.getMonth() &&
      a.getDate() === b.getDate();
    const time = date.toLocaleTimeString("ko-KR", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    const yesterday = new Date(now);
    yesterday.setDate(now.getDate() - 1);
    if (sameDay(date, now)) return `오늘 ${time}`;
    if (sameDay(date, yesterday)) return `어제 ${time}`;
    if (date.getFullYear() === now.getFullYear()) {
      return `${date.getMonth() + 1}. ${date.getDate()}. ${time}`;
    }
    return `${date.getFullYear()}. ${date.getMonth() + 1}. ${date.getDate()}.`;
  }

  function fmtDuration(ms) {
    if (ms === null || ms === undefined) return "";
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(1)}s`;
  }

  function pct(value) {
    const number = Number(value || 0);
    return `${Math.round(number * 100)}%`;
  }

  function bar(value, tone = "") {
    const width = Math.max(0, Math.min(100, Math.round(Number(value || 0) * 100)));
    return `<span class="bar ${tone}" aria-hidden="true"><span style="width:${width}%"></span></span>`;
  }

  function toast(message, tone = "") {
    const stack = $("#toast-stack");
    if (!stack) return;
    const node = document.createElement("div");
    node.className = `toast is-entering ${tone}`.trim();
    node.textContent = message;
    stack.append(node);
    // Two frames so the entering class is painted before it is removed:
    // the transition runs from it instead of being skipped.
    requestAnimationFrame(() =>
      requestAnimationFrame(() => node.classList.remove("is-entering"))
    );
    setTimeout(() => {
      node.classList.add("is-leaving");
      node.addEventListener("transitionend", () => node.remove(), { once: true });
      setTimeout(() => node.remove(), 500);
    }, 4200);
  }

  const auth = window.HaxagonAuth || null;

  /**
   * API call with the access token attached when the server needs one.
   *
   * On 401 we ask for the token once (a single dialog even when several calls
   * fail together) and retry the same request. With no token configured on the
   * server this is invisible: no header, no prompt, same requests as before.
   */
  async function api(path, options = {}, allowRetry = true) {
    let response;
    const headers = auth
      ? auth.headers({ "Content-Type": "application/json", ...(options.headers || {}) })
      : { "Content-Type": "application/json", ...(options.headers || {}) };
    try {
      response = await fetch(path, { ...options, headers });
    } catch {
      throw new Error("서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
    if (response.status === 401 && allowRetry && auth) {
      const token = await auth.promptToken(
        "이 서버는 접근 토큰을 요구합니다. 서버에 설정한 HAXAGON_AUTH_TOKEN 값을 입력해 주세요."
      );
      if (token) return api(path, options, false);
      throw new Error("접근 토큰이 없어 요청을 보내지 못했어요.");
    }
    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = { detail: text };
      }
    }
    if (!response.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) {
        detail = detail.map((item) => item.msg || JSON.stringify(item)).join(" / ");
      }
      if (!detail && response.status >= 500) {
        detail = "에이전트가 요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.";
      }
      throw new Error(detail || `요청 실패 (${response.status})`);
    }
    return data;
  }

  function statusBadge(status) {
    return `<span class="badge badge-${escapeHtml(status)}">${escapeHtml(STATUS_LABEL[status] || status)}</span>`;
  }

  function confidenceCell(value) {
    return `<span class="confidence">${bar(value, "green")}${pct(value)}</span>`;
  }

  function stageOwner(stage) {
    const module = state.modules.find((item) => item.stages.includes(stage));
    if (module) return module.name;
    return "퍼스널 에이전트";
  }

  // ------------------------------------------------------------- citations
  function citationBadges(indices) {
    const list = (indices || []).filter((value) => Number(value) > 0);
    return list
      .map(
        (value) =>
          `<a class="cite" href="#source-${value}" title="출처 ${value}로 이동" aria-label="출처 ${value}">[${value}]</a>`
      )
      .join(" ");
  }

  function citationMap(analysis) {
    const map = Object.create(null);
    (analysis && analysis.sources ? analysis.sources : []).forEach((source) => {
      map[source.evidence_id] = source.citation_index;
    });
    return map;
  }

  function badgesForEvidence(ids, map) {
    return citationBadges((ids || []).map((id) => map[id]).filter(Boolean));
  }

  // ---------------------------------------------------------------- boot
  async function boot() {
    try {
      const [meta, modules, sovereignty] = await Promise.all([
        api("/api/meta"),
        api("/api/asi-modules"),
        api("/api/sovereignty"),
      ]);
      state.meta = meta;
      state.modules = modules.modules;
      state.sovereignty = sovereignty;
      renderAsiFlow();
      renderAsiPage(modules);
      renderEngine(meta);
      renderAccess();
      renderSovereignty();
      $("#orchestrator-name").textContent = modules.orchestrator.name;
      $("#orchestrator-desc").textContent = modules.orchestrator.description;
      $("#principle-list").innerHTML = modules.principles
        .map((principle) => `<li>${escapeHtml(principle)}</li>`)
        .join("");
    } catch (error) {
      toast(`초기화 실패: ${error.message}`, "error");
    }
    await refresh();
  }

  function renderAccess() {
    const badge = $("#auth-badge");
    const stateBadge = $("#auth-state");
    const note = $("#auth-note");
    const info = (state.meta && state.meta.auth) || { required: false, configured: false };
    const token = auth ? auth.getToken() : "";
    if (badge) {
      badge.textContent = info.required ? "토큰 필요" : "열린 로컬 모드";
      badge.className = info.required ? "badge badge-awaiting_approval" : "badge badge-approved";
    }
    if (stateBadge) {
      stateBadge.textContent = token
        ? auth && auth.isPersistent()
          ? "저장됨 · 이 기기"
          : "저장됨 · 이 탭"
        : "없음";
      stateBadge.className = token ? "badge badge-approved" : "badge";
    }
    if (note) {
      if (!info.required) {
        note.textContent = "이 서버는 토큰 없이 동작합니다. 토큰을 넣어 두어도 무해합니다.";
      } else if (token) {
        note.textContent = "토큰이 저장되어 있어요. 모든 API 요청에 자동으로 붙습니다.";
      } else {
        note.textContent = "이 서버는 토큰을 요구합니다. 아래에 입력하고 저장해 주세요.";
      }
    }
  }

  function saveTokenFromPanel() {
    if (!auth) return;
    const input = $("#auth-token-input");
    const remember = $("#auth-token-remember");
    try {
      const saved = auth.setToken(input.value, remember ? remember.checked : false);
      input.value = "";
      toast(saved ? "토큰을 저장했습니다." : "토큰을 비웠습니다.", "ok");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function clearSavedToken() {
    if (!auth) return;
    auth.clearToken();
    const input = $("#auth-token-input");
    if (input) input.value = "";
    toast("저장한 토큰을 지웠습니다.", "ok");
  }

  function renderEngine(meta) {
    const badge = $("#engine-text");
    const env = $("#env-badge");
    const note = $("#engine-note");
    if (meta.llm_enabled) {
      if (badge) badge.textContent = "LLM 연결됨";
      if (env) env.textContent = "hybrid · sqlite";
      if (note) note.textContent = "외부 LLM을 연결해 쓰고 있고, 기록은 이 기기에 남습니다.";
    } else {
      if (badge) badge.textContent = "오프라인 엔진";
      if (env) env.textContent = "offline · sqlite";
      if (note) note.textContent = "외부 API 없이 이 기기에서만 동작합니다.";
    }
  }

  function renderSovereignty() {
    const state_ = state.sovereignty;
    if (!state_) return;
    const contribution = state_.data_contribution || {};
    const toggle = $("#contribution-toggle");
    if (toggle) toggle.checked = Boolean(contribution.enabled);
    const note = $("#contribution-note");
    if (note) {
      note.textContent = contribution.enabled
        ? "익명 검증 트레이스만 기여 대상 · 이 버전은 로컬 기록만 남기고 전송하지 않습니다."
        : "기본값 꺼짐 · 이 버전은 어떤 데이터도 외부로 전송하지 않습니다.";
    }
    const badge = $("#sovereign-badge");
    if (badge) {
      badge.textContent = contribution.enabled
        ? "sovereign · opt-in flywheel"
        : "sovereign · local-first";
    }

    const autonomy = state_.autonomy || {};
    const policy = autonomy.approval_policy || "ask_when_needed";
    $$("input[name='approval-policy']").forEach((input) => {
      input.checked = input.value === policy;
    });
    const policyPill = $("#autonomy-pill");
    if (policyPill) {
      policyPill.textContent = policy === "always_confirm" ? "항상 확인" : "필요할 때만";
    }
  }

  async function setApprovalPolicy(policy) {
    try {
      const updated = await api("/api/sovereignty", {
        method: "PUT",
        body: JSON.stringify({ approval_policy: policy }),
      });
      state.sovereignty = updated;
      renderSovereignty();
      toast(
        policy === "always_confirm"
          ? "이제 일을 시작하기 전에 먼저 물어봅니다."
          : "이제 필요한 순간에만 물어봅니다.",
        "ok"
      );
    } catch (error) {
      toast(error.message, "error");
      renderSovereignty();
    }
  }

  async function toggleContribution(enabled) {
    try {
      const updated = await api("/api/sovereignty", {
        method: "PUT",
        body: JSON.stringify({ contribution_enabled: enabled }),
      });
      state.sovereignty = updated;
      renderSovereignty();
      toast(
        enabled
          ? "익명 검증 트레이스 기여를 켰습니다. (로컬 기록만 남으며 전송은 없습니다)"
          : "데이터 기여를 껐습니다. 모든 기록은 이 기기에만 남습니다.",
        "ok"
      );
    } catch (error) {
      toast(error.message, "error");
      renderSovereignty();
    }
  }

  async function refresh() {
    try {
      const [stats, tasks] = await Promise.all([api("/api/stats"), api("/api/tasks?limit=100")]);
      state.stats = stats;
      state.tasks = tasks;
      renderStats();
      renderTasks();
      renderAsiFlow();
    } catch (error) {
      toast(`데이터 로드 실패: ${error.message}`, "error");
    }
  }

  function renderStats() {
    const stats = state.stats || {};
    $("#kpi-pending").textContent = stats.pending_approvals ?? 0;
    $("#kpi-active").textContent = stats.active_tasks ?? 0;
    $("#kpi-proposals").textContent = stats.generated_proposals ?? 0;
    $("#kpi-reliability").textContent = `${Math.round(stats.reliability_score ?? 0)}`;
    $("#kpi-reliability-hint").textContent = `승인률 × 검증 점수 · 평균 ${pct(
      stats.average_verification_score ?? 0
    )}`;

    const decided = $("#compound-decided");
    const reused = $("#compound-reused");
    const score = $("#compound-score");
    if (decided) decided.textContent = stats.decided_tasks ?? 0;
    if (reused) reused.textContent = stats.reused_evidence_count ?? 0;
    if (score) score.textContent = pct(stats.average_verification_score ?? 0);
    const cacheHits = $("#compound-cache");
    if (cacheHits) cacheHits.textContent = stats.cache_hits ?? 0;
  }

  function moduleCount(moduleId) {
    const stats = state.stats || {};
    switch (moduleId) {
      case "coding":
        return `${stats.generated_proposals ?? 0} proposals`;
      case "verification":
        return `${stats.evidence_count ?? 0} evidence`;
      case "industry":
        return `${stats.analysis_count ?? 0} analyses`;
      case "future":
        return `${stats.analysis_count ?? 0} impacts`;
      case "governance":
        return `${stats.pending_approvals ?? 0} pending`;
      default:
        return "";
    }
  }

  function renderAsiFlow() {
    const container = $("#asi-flow");
    if (!state.modules.length) return;
    container.innerHTML = state.modules
      .map((module) => {
        const stages = module.stages
          .map((stage) => {
            const done = (state.tasks || []).some((task) => (task.completed_stages || []).includes(stage));
            return `<span class="stage-chip ${done ? "is-done" : ""}">${escapeHtml(STAGE_LABEL[stage] || stage)}</span>`;
          })
          .join("");
        return `
          <article class="asi-module" style="--module-accent:${escapeHtml(module.accent)}">
            <div class="asi-module-top">
              <span class="asi-glyph" aria-hidden="true">${escapeHtml(module.role.slice(0, 1))}</span>
              <span class="asi-role">${escapeHtml(module.role)}</span>
            </div>
            <h3 class="asi-name">${escapeHtml(module.name)}</h3>
            <p class="asi-desc">${escapeHtml(module.description)}</p>
            <div class="asi-stages">${stages}</div>
            <span class="asi-count">${escapeHtml(moduleCount(module.id))}</span>
          </article>`;
      })
      .join("");
    $("#asi-summary-pill").textContent = `${state.modules.length} modules`;
  }

  function renderAsiPage(payload) {
    $("#asi-grid").innerHTML = payload.modules
      .map(
        (module) => `
        <article class="asi-detail" style="--module-accent:${escapeHtml(module.accent)}">
          <div class="asi-module-top">
            <span class="asi-glyph" aria-hidden="true">${escapeHtml(module.role.slice(0, 1))}</span>
            <span class="asi-role">${escapeHtml(module.english_name)}</span>
          </div>
          <h3>${escapeHtml(module.name)}</h3>
          <p>${escapeHtml(module.description)}</p>
          <div class="asi-stages">${module.stages
            .map((stage) => `<span class="stage-chip">${escapeHtml(STAGE_LABEL[stage] || stage)}</span>`)
            .join("")}</div>
          <div class="cap-list">${module.capabilities
            .map((capability) => `<span class="tag">${escapeHtml(capability)}</span>`)
            .join("")}</div>
        </article>`
      )
      .join("");
  }

  // ---------------------------------------------------------------- lists
  function taskRow(task) {
    const friendly = FRIENDLY_STATUS[task.status] || "진행 중이에요";
    const domain = DOMAIN_LABEL[task.domain] || task.domain;
    return `<button class="task-item" type="button" data-task-id="${escapeHtml(task.id)}">
      <span class="task-main">
        <span class="task-title">${escapeHtml(task.title)}</span>
        <span class="task-sub">${escapeHtml(domain)} · ${escapeHtml(friendly)}</span>
      </span>
      <span class="task-meta">
        ${statusBadge(task.status)}
        <span class="task-date">${escapeHtml(fmtDate(task.updated_at))}</span>
        <span class="task-chevron" aria-hidden="true">${ICON("chevron-right")}</span>
      </span>
    </button>`;
  }

  function renderTasks() {
    const tasks = state.tasks || [];
    renderTodo(tasks);

    const filtered = state.filter ? tasks.filter((task) => task.status === state.filter) : tasks;
    const body = $("#all-tasks");
    if (body) {
      body.innerHTML = filtered.length
        ? filtered.map((task) => taskRow(task)).join("")
        : `<p class="empty">${tasks.length ? "조건에 맞는 작업이 없어요." : "아직 맡긴 일이 없어요. 홈에서 하고 싶은 일을 적어 첫 작업을 시작해 보세요."}</p>`;
    }
  }

  function renderTodo(tasks) {
    const panel = $("#todo-panel");
    const list = $("#todo-list");
    if (!panel || !list) return;
    const awaiting = tasks.filter((task) => task.status === "awaiting_approval");

    // The first screen carries one line of state, and only when the agent
    // actually needs the person. The list stays folded behind it.
    if (!awaiting.length) state.homeExpanded = false;
    const chip = $("#home-status");
    const chipText = $("#home-status-text");
    const chipBtn = $("#home-status-btn");
    if (chip) chip.hidden = awaiting.length === 0;
    if (chipText) chipText.textContent = `확인할 일 ${awaiting.length}건`;
    if (chipBtn) {
      chipBtn.setAttribute("aria-expanded", state.homeExpanded ? "true" : "false");
    }
    panel.hidden = !(awaiting.length && state.homeExpanded);

    list.innerHTML = awaiting
      .map((task) => {
        const confirming = state.todoConfirm === task.id;
        const actions = confirming
          ? `<span class="todo-confirm">이 결과를 승인할까요?</span>
             <button class="btn btn-sm btn-primary" data-action="quick-approve-confirm" data-id="${escapeHtml(task.id)}" type="button">승인</button>
             <button class="btn btn-sm btn-ghost" data-action="quick-approve-cancel" data-id="${escapeHtml(task.id)}" type="button">취소</button>`
          : `<button class="btn btn-sm btn-ghost" data-action="quick-review" data-id="${escapeHtml(task.id)}" type="button">다시 검토</button>
             <button class="btn btn-sm btn-tonal" data-action="quick-approve" data-id="${escapeHtml(task.id)}" type="button">승인하기</button>`;
        return `<div class="todo-item">
          <div class="todo-main">
            <p class="todo-title">${escapeHtml(task.title)}</p>
            <p class="todo-sub">에이전트가 준비를 마쳤어요 · ${escapeHtml(fmtDate(task.updated_at))}</p>
          </div>
          <div class="todo-actions">${actions}</div>
        </div>`;
      })
      .join("");
  }

  // ------------------------------------------------------------- clarify
  // The server refuses to start on a request it cannot act on, and answers
  // with questions. They are shown here, and a chosen option is folded into
  // the description so the next submit carries the answer.
  const CLARIFY_LABEL = {
    brief: "결과물",
    destination: "대상",
    budget: "예산",
    deletion_scope: "범위",
    scope: "기준",
  };
  const clarify = { base: "", answers: {} };

  function resetClarify() {
    clarify.base = "";
    clarify.answers = {};
    const box = $("#clarify-box");
    const list = $("#clarify-list");
    if (box) box.hidden = true;
    if (list) list.textContent = "";
  }

  function applyClarifyAnswers() {
    const field = $("#field-description");
    if (!field) return;
    const answers = Object.keys(clarify.answers).map(
      (id) => (CLARIFY_LABEL[id] || id) + ": " + clarify.answers[id]
    );
    const parts = [clarify.base];
    if (answers.length) parts.push("확인한 내용 — " + answers.join(" / "));
    field.value = parts.filter(Boolean).join("\n");
  }

  function renderClarify(questions) {
    const box = $("#clarify-box");
    const list = $("#clarify-list");
    if (!box || !list) return;
    list.textContent = "";
    (questions || []).forEach((question) => {
      const item = document.createElement("li");
      item.className = "clarify-item";
      const text = document.createElement("p");
      text.className = "clarify-question";
      text.textContent = question.question;
      const why = document.createElement("p");
      why.className = "clarify-why";
      why.textContent = question.why;
      item.appendChild(text);
      item.appendChild(why);
      const options = question.options || [];
      if (options.length) {
        const row = document.createElement("div");
        row.className = "clarify-options";
        options.forEach((option) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "example clarify-option";
          button.textContent = option;
          button.setAttribute("aria-pressed", "false");
          button.addEventListener("click", () => {
            clarify.answers[question.id] = option;
            row.querySelectorAll("button").forEach((node) => {
              node.setAttribute("aria-pressed", String(node === button));
            });
            applyClarifyAnswers();
          });
          row.appendChild(button);
        });
        item.appendChild(row);
      }
      list.appendChild(item);
    });
    box.hidden = !(questions || []).length;
  }

  function openForClarification(title, description, questions) {
    const dialog = $("#task-dialog");
    const titleField = $("#field-title");
    const descField = $("#field-description");
    if (titleField && !titleField.value.trim()) titleField.value = title || "";
    clarify.base = description || "";
    clarify.answers = {};
    if (descField) descField.value = clarify.base;
    renderClarify(questions);
    if (dialog && !dialog.open) dialog.showModal();
    setTimeout(() => $("#field-description")?.focus(), 40);
  }

  async function quickCreate() {
    const input = $("#quick-task-input");
    const button = $("#quick-submit");
    if (!input || !button) return;
    const title = input.value.trim();
    if (title.length < 3) {
      toast("하고 싶은 일을 3글자 이상 적어 주세요.", "error");
      input.focus();
      return;
    }
    button.disabled = true;
    button.textContent = "준비 중…";
    try {
      const result = await api("/api/tasks", {
        method: "POST",
        body: JSON.stringify({
          title: title.slice(0, 240),
          description: title,
          domain: "general",
          task_type: "feature",
          auto_run: true,
        }),
      });
      if (result.status === "needs_clarification") {
        const questions = (result.clarification || {}).questions || [];
        input.value = "";
        openForClarification(title.slice(0, 240), title, questions);
        toast(result.message || "몇 가지만 확인하면 시작할 수 있어요.", "ok");
        return;
      }
      input.value = "";
      resetClarify();
      toast(result.message || "준비를 시작했어요.", result.ok ? "ok" : "error");
      await refresh();
      if (result.task) openTask(result.task.id);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      button.disabled = false;
      button.textContent = "시작하기";
    }
  }

  function quickApprove(taskId) {
    state.todoConfirm = taskId;
    renderTasks();
  }

  function cancelQuickApprove() {
    state.todoConfirm = null;
    renderTasks();
  }

  async function confirmQuickApprove(taskId) {
    try {
      const result = await api(`/api/tasks/${taskId}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision: "approve", note: "간편 승인", approver: "operator" }),
      });
      state.todoConfirm = null;
      toast("승인했어요. 수고하셨습니다!", "ok");
      await refresh();
      if (state.currentTask && state.currentTask.id === taskId) {
        state.currentTask = result.task;
        renderDrawer(result.task);
      }
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function quickReview(taskId) {
    openTask(taskId).then(() => {
      toast("상세 화면에서 “다시 검토”를 눌러 이유를 적어 주세요.");
    });
  }

  // ---------------------------------------------------------------- drawer
  let returnFocusTo = null;

  function openDrawer() {
    returnFocusTo = document.activeElement;
    const backdrop = $("#drawer-backdrop");
    backdrop.hidden = false;
    requestAnimationFrame(() => backdrop.classList.add("is-visible"));
    const drawer = $("#task-drawer");
    drawer.inert = false;
    drawer.classList.add("is-open");
    drawer.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    setTimeout(() => $("#drawer-close")?.focus({ preventScroll: true }), 80);
  }

  function closeDrawer() {
    const backdrop = $("#drawer-backdrop");
    backdrop.classList.remove("is-visible");
    setTimeout(() => {
      if (!backdrop.classList.contains("is-visible")) backdrop.hidden = true;
    }, 200);
    const drawer = $("#task-drawer");
    drawer.classList.remove("is-open");
    document.body.style.overflow = "";
    state.currentTask = null;
    state.decision = null;
    // Move focus out before the panel leaves the tab order.
    if (returnFocusTo && document.contains(returnFocusTo)) {
      returnFocusTo.focus({ preventScroll: true });
    }
    returnFocusTo = null;
    drawer.inert = true;
    drawer.setAttribute("aria-hidden", "true");
  }

  async function openTask(taskId) {
    openDrawer();
    const body = $("#drawer-body");
    body.innerHTML = `<p class="muted">파이프라인을 불러오는 중…</p>`;
    try {
      const task = await api(`/api/tasks/${encodeURIComponent(taskId)}`);
      state.currentTask = task;
      state.decision = null;
      state.artifacts = (task.proposals && task.proposals.length
        ? task.proposals[task.proposals.length - 1].artifacts
        : []) || [];
      state.activeArtifact = 0;
      renderDrawer(task);
    } catch (error) {
      body.innerHTML = `<p class="muted">과업을 불러오지 못했습니다: ${escapeHtml(error.message)}</p>`;
    }
  }

  function pipelineStrip(task) {
    const completed = task.completed_stages || [];
    return `<div class="pipeline">${STAGES.map((stage) => {
      let cls = "";
      if (task.current_stage === stage.key && task.status !== "approved") cls = "is-current";
      else if (completed.includes(stage.key)) cls = "is-done";
      if (task.status === "failed" && task.current_stage === stage.key) cls = "is-failed";
      if (task.status === "approved" && stage.key === "approval") cls = "is-done";
      return `<div class="pipe-step ${cls}">
        <strong>${escapeHtml(stage.label)}</strong>
        <span class="pipe-asi">${escapeHtml(stageOwner(stage.key))}</span>
      </div>`;
    }).join("")}</div>`;
  }

  function renderTimeline(task) {
    const log = task.stage_log || [];
    if (!log.length) return `<p class="muted">기록이 없습니다.</p>`;
    return `<div class="timeline">${log
      .map((entry, index) => {
        const tone =
          entry.status === "failed"
            ? "failed"
            : entry.status === "awaiting" || entry.status === "revision_requested"
            ? "awaiting"
            : "done";
        return `<div class="tl-row">
          <div class="tl-mark"><span class="tl-dot ${tone}"></span>${index < log.length - 1 ? '<span class="tl-line"></span>' : ""}</div>
          <div>
            <div class="tl-main">
              <span class="tl-stage">${escapeHtml(entry.label || STAGE_LABEL[entry.stage] || entry.stage)}</span>
              <span class="tl-asi">${escapeHtml(entry.asi_name || stageOwner(entry.stage))}</span>
              <span class="tl-time">${escapeHtml(fmtDate(entry.at))}${entry.duration_ms !== null && entry.duration_ms !== undefined ? ` · ${escapeHtml(fmtDuration(entry.duration_ms))}` : ""}</span>
            </div>
            <p class="tl-detail">${escapeHtml(entry.detail || "")}</p>
          </div>
        </div>`;
      })
      .join("")}</div>`;
  }

  function evidenceSection(task) {
    const evidence = task.evidence || [];
    return `<div class="drawer-section">
      <div class="section-head">
        <h3>근거 <span class="muted">${evidence.length}건</span></h3>
        <span class="section-kicker">VERIFICATION ASI</span>
      </div>
      <div class="evidence-grid">
        ${evidence
          .map(
            (item) => `<article class="evidence-card" id="evidence-${escapeHtml(item.id)}">
              <div class="evidence-top">
                <span class="evidence-title">${item.citation_index ? `<a class="cite" href="#source-${item.citation_index}">[${item.citation_index}]</a> ` : ""}${escapeHtml(item.title)}</span>
                <span class="${item.is_simulated ? "sim-badge" : "real-badge"}">${item.is_simulated ? "휴리스틱" : "실측"}</span>
              </div>
              <span class="evidence-source">${escapeHtml(item.source)} · ${escapeHtml(item.source_type)}</span>
              <p class="evidence-excerpt">${escapeHtml(item.excerpt || item.content || "")}</p>
              ${item.source_reference ? `<code class="source-ref">${escapeHtml(item.source_reference)}</code>` : ""}
              <div class="evidence-foot">
                <span class="confidence">${bar(item.confidence, "green")}${pct(item.confidence)}</span>
                <span class="evidence-id">${escapeHtml(fmtDate(item.observed_at || item.created_at))}</span>
              </div>
            </article>`
          )
          .join("") || `<p class="muted">아직 수집된 근거가 없습니다.</p>`}
      </div>
    </div>`;
  }

  function planSection(task) {
    const steps = task.plan_steps || [];
    if (!steps.length) return "";
    return `<div class="drawer-section">
      <div class="section-head"><h3>계획</h3><span class="section-kicker">CODING ASI</span></div>
      <ol class="plan-list">
        ${steps
          .map(
            (step, index) => `<li class="plan-item">
              <span class="plan-index">${String(index + 1).padStart(2, "0")}</span>
              <div>
                <p class="plan-title">${escapeHtml(step.title)} <span class="tag">${escapeHtml(step.estimated_effort)}</span></p>
                <p class="plan-detail">${escapeHtml(step.detail)}</p>
              </div>
            </li>`
          )
          .join("")}
      </ol>
    </div>`;
  }

  function proposalSection(task) {
    const proposals = task.proposals || [];
    if (!proposals.length) return "";
    const proposal = proposals[proposals.length - 1];
    const artifacts = proposal.artifacts || [];
    const active = artifacts[state.activeArtifact] || artifacts[0];
    return `<div class="drawer-section">
      <div class="section-head">
        <h3>제안 v${proposal.version}</h3>
        <span class="section-kicker">CODING ASI · ${escapeHtml(proposal.engine)}</span>
      </div>
      <p class="muted">${escapeHtml(proposal.summary)}</p>
      <p class="muted small pre-line" style="margin-top:8px">${escapeHtml(proposal.approach)}</p>
      ${
        artifacts.length
          ? `<div class="artifact-tabs" role="tablist">
              ${artifacts
                .map(
                  (artifact, index) =>
                    `<button class="artifact-tab ${index === state.activeArtifact ? "is-active" : ""}" role="tab" data-action="artifact" data-index="${index}" type="button">${escapeHtml(artifact.path)}</button>`
                )
                .join("")}
            </div>
            <p class="artifact-purpose">${escapeHtml(active.purpose || "")}</p>
            <div style="position:relative">
              <pre class="code-block"><code>${escapeHtml(active.code || "")}</code></pre>
              <button class="btn btn-sm copy-btn" data-action="copy" type="button">${ICON("copy")}복사</button>
            </div>`
          : `<p class="muted">산출물이 없습니다.</p>`
      }
      ${
        (proposal.risks || []).length
          ? `<div style="margin-top:12px"><p class="section-kicker">RISKS</p>${(proposal.risks || [])
              .map(
                (risk) =>
                  `<p class="muted small" style="margin-top:6px">· <strong style="color:var(--text-strong)">${escapeHtml(risk.title)}</strong> (${escapeHtml(risk.severity)}) — ${escapeHtml(risk.mitigation)}</p>`
              )
              .join("")}</div>`
          : ""
      }
    </div>`;
  }

  function verificationBlock(record, title) {
    if (!record) return "";
    const passed = record.verdict === "pass";
    return `<div style="margin-top:10px">
      <div class="verdict-row">
        <span class="verdict-score ${passed ? "is-pass" : record.verdict === "warn" ? "is-warn" : "is-fail"}">${pct(record.score)}</span>
        <span class="badge badge-${passed ? "approved" : record.verdict === "warn" ? "awaiting_approval" : "failed"}">${escapeHtml(title)} · ${escapeHtml(record.verdict)}</span>
        <span class="muted small">${escapeHtml(record.notes)}</span>
      </div>
      <div class="check-list">
        ${(record.checks || [])
          .map(
            (check) => `<div class="check-row">
              <span class="check-mark ${check.passed ? "pass" : "fail"}">${ICON(check.passed ? "check" : "close")}</span>
              <span>${escapeHtml(check.label)} <span class="check-detail">${escapeHtml(check.detail || "")}</span></span>
              <span class="muted small">${check.weight}</span>
            </div>`
          )
          .join("")}
      </div>
    </div>`;
  }

  function verificationSection(task) {
    const records = task.verifications || [];
    if (!records.length) return "";
    const proposalRecord = [...records].reverse().find((item) => item.stage === "proposal");
    const finalRecord = [...records].reverse().find((item) => item.stage === "final");
    return `<div class="drawer-section">
      <div class="section-head"><h3>검증</h3><span class="section-kicker">VERIFICATION ASI</span></div>
      ${verificationBlock(proposalRecord, "생성 검증")}
      ${verificationBlock(finalRecord, "최종 검증")}
    </div>`;
  }

  function scenarioSection(task) {
    const analysis = task.scenario_analysis;
    if (!analysis) return "";
    const citeMap = citationMap(analysis);
    return `<div class="drawer-section">
      <div class="section-head">
        <h3>산업·시나리오 분석</h3>
        <span class="section-kicker">INDUSTRY ASI · 신뢰도 ${pct(analysis.confidence)}</span>
      </div>
      <p class="muted">${escapeHtml(analysis.summary)}</p>
      <div class="scenario-grid" style="margin-top:12px">
        ${(analysis.scenarios || [])
          .map(
            (scenario) => `<article class="scenario-card ${escapeHtml(scenario.impact_type)}">
              <div class="scenario-head">
                <span class="scenario-title">${escapeHtml(scenario.title)}</span>
                <span class="scenario-prob">${pct(scenario.probability)}</span>
              </div>
              <div class="scenario-meta">
                <span class="impact-tag impact-${escapeHtml(scenario.impact_type)}">${escapeHtml(IMPACT_LABEL[scenario.impact_type] || scenario.impact_type)}</span>
                <span class="tag">${escapeHtml(HORIZON_LABEL[scenario.horizon] || scenario.horizon)}</span>
              </div>
              <p class="scenario-desc">${escapeHtml(scenario.description)}</p>
              <div class="scenario-meta">${citationBadges(scenario.citation_indices)}</div>
            </article>`
          )
          .join("")}
      </div>
      <div style="margin-top:16px">
        <p class="section-kicker">RECOMMENDATIONS</p>
        <div class="rec-list" style="margin-top:8px">
          ${(analysis.recommendations || [])
            .map(
              (rec) => `<article class="rec-card ${escapeHtml(rec.recommendation_type)}">
                <div class="rec-head">
                  <span class="rec-type ${escapeHtml(rec.recommendation_type)}">${escapeHtml(REC_LABEL[rec.recommendation_type] || rec.recommendation_type)}</span>
                  <span class="rec-title">${escapeHtml(rec.title)}</span>
                  <span class="scenario-prob" style="margin-left:auto">${pct(rec.confidence)}</span>
                </div>
                <p class="rec-rationale">${escapeHtml(rec.rationale)}</p>
                ${(rec.next_actions || []).length ? `<ul class="rec-actions">${rec.next_actions
                  .map((action) => `<li>${escapeHtml(action)}</li>`)
                  .join("")}</ul>` : ""}
                <div class="rec-refs">
                  ${citationBadges(rec.citation_indices)}
                  ${(rec.scenario_ids || [])
                    .map((id) => `<span class="tag">시나리오 ${escapeHtml(id.slice(-10))}</span>`)
                    .join(" ")}
                </div>
              </article>`
            )
            .join("")}
        </div>
      </div>
      ${
        (analysis.industry_analysis || []).length
          ? `<table class="industry-table">
              <thead><tr><th>섹터</th><th>방향</th><th>근거</th><th>신뢰도</th></tr></thead>
              <tbody>${analysis.industry_analysis
                .map(
                  (row) => `<tr>
                    <td>${escapeHtml(row.sector)}</td>
                    <td>${escapeHtml(row.direction)}<br /><span class="small">${escapeHtml(row.reason)}</span></td>
                    <td>${badgesForEvidence(row.evidence_ids, citeMap)}</td>
                    <td>${pct(row.confidence)}</td>
                  </tr>`
                )
                .join("")}</tbody>
            </table>`
          : ""
      }
      ${sourcesSection(analysis)}
    </div>`;
  }

  function sourcesSection(analysis) {
    const sources = analysis.sources || [];
    if (!sources.length) return "";
    return `<div id="sources" style="margin-top:18px">
      <div class="section-head">
        <h3>출처와 근거 추적 <span class="muted">${sources.length}건</span></h3>
        <span class="section-kicker">SOURCES &amp; PROVENANCE</span>
      </div>
      <p class="muted small">모든 시나리오·추천·영향 점수는 아래 출처로 역추적됩니다. 내장 휴리스틱은 “휴리스틱”으로 표시됩니다.</p>
      <div class="source-list">
        ${sources
          .map(
            (source) => `<div class="source-row" id="source-${source.citation_index}">
              <a class="cite" href="#source-${source.citation_index}" aria-label="출처 ${source.citation_index}">[${source.citation_index}]</a>
              <div>
                <span class="source-title">${escapeHtml(source.title)}
                  <span class="${source.simulated ? "sim-badge" : "real-badge"}">${source.simulated ? "휴리스틱" : "실측"}</span>
                </span>
                <span class="source-meta">${escapeHtml(source.source)} · ${escapeHtml(source.source_type)} · 신뢰도 ${pct(source.confidence)} · ${escapeHtml(fmtDate(source.observed_at))}</span>
                ${source.source_reference ? `<code class="source-ref">${escapeHtml(source.source_reference)}</code>` : ""}
                ${source.excerpt ? `<p class="source-excerpt">${escapeHtml(source.excerpt)}</p>` : ""}
              </div>
            </div>`
          )
          .join("")}
      </div>
    </div>`;
  }

  function impactSection(task) {
    const impact = task.future_impact;
    if (!impact) return "";
    const metrics = [
      ["경제", impact.economic_score],
      ["기술", impact.technical_score],
      ["사회", impact.social_score],
      ["규제", impact.regulatory_score],
    ];
    return `<div class="drawer-section">
      <div class="section-head"><h3>장기 영향</h3><span class="section-kicker">FUTURE IMPACT ASI</span></div>
      <div class="impact-hero">
        <div class="gauge" style="--pct:${Math.round(Number(impact.overall_score || 0))}">
          <div class="gauge-inner">
            <div>
              <div class="gauge-value">${Math.round(Number(impact.overall_score || 0))}</div>
              <div class="gauge-label">/ 100 · ${escapeHtml(IMPACT_LABEL[impact.impact_type] || impact.impact_type)}</div>
            </div>
          </div>
        </div>
        <div class="impact-metrics">
          ${metrics
            .map(
              ([label, value]) => `<div class="metric">
                <div class="metric-label">${label}</div>
                <div class="metric-value">${Math.round(Number(value || 0))}</div>
              </div>`
            )
            .join("")}
        </div>
      </div>
      <p class="muted small" style="margin-top:12px">${citationBadges(impact.citation_indices)} ${escapeHtml(impact.narrative)}</p>
      <div class="horizon-list">
        <div class="horizon-row horizon-head" aria-hidden="true">
          <span></span>
          <div class="horizon-bars"><span>경제</span><span>기술</span><span>사회</span><span>규제</span></div>
        </div>
        ${(impact.horizons || [])
          .map(
            (horizon) => `<div class="horizon-row">
              <span class="horizon-label">${escapeHtml(horizon.label)}</span>
              <div>
                <div class="horizon-bars">
                  ${[
                    horizon.economic,
                    horizon.technical,
                    horizon.social,
                    horizon.regulatory,
                  ]
                    .map((value) => `<span class="bar green" aria-hidden="true"><span style="width:${Math.max(0, Math.min(100, Number(value || 0)))}%"></span></span>`)
                    .join("")}
                </div>
                <p class="small muted" style="margin-top:4px">${escapeHtml(horizon.summary)}</p>
              </div>
            </div>`
          )
          .join("")}
      </div>
    </div>`;
  }

  function decisionRecord(task) {
    if (!task.approved_by) return "";
    return `<div class="drawer-section">
      <div class="section-head"><h3>결정 기록</h3><span class="section-kicker">GOVERNANCE ASI</span></div>
      <p class="decision-record">${statusBadge(task.status)} · ${escapeHtml(task.approved_by)} · ${escapeHtml(fmtDate(task.decided_at))}</p>
      ${task.approval_note ? `<p class="muted small" style="margin-top:6px">${escapeHtml(task.approval_note)}</p>` : ""}
    </div>`;
  }

  const FRIENDLY_STATUS = {
    pending: "아직 시작 전이에요",
    running: "지금 일하고 있어요",
    awaiting_approval: "확인만 하면 돼요",
    approved: "완료했어요",
    rejected: "하지 않기로 했어요",
    revision_requested: "다시 준비하고 있어요",
    failed: "문제가 생겼어요",
  };

  function summaryActions(task) {
    const canRun = !["awaiting_approval", "approved", "rejected", "running"].includes(task.status);
    if (task.status === "awaiting_approval") {
      return `<div class="big-actions">
        <button class="btn btn-approve" data-action="open-decision" data-decision="approve" type="button">승인하기</button>
        <button class="btn btn-revision" data-action="open-decision" data-decision="revision" type="button">다시 검토</button>
        <button class="btn btn-reject" data-action="open-decision" data-decision="reject" type="button">그만두기</button>
      </div>`;
    }
    if (canRun) {
      return `<div class="big-actions">
        <button class="btn btn-primary" data-action="run" type="button">${task.status === "failed" ? "다시 해보기" : "계속하기"}</button>
      </div>`;
    }
    return "";
  }

  const DECISION_COPY = {
    approve: { question: "이 결과를 승인할까요?", noteLabel: "메모 (선택)", placeholder: "남길 말이 있으면 적어 주세요.", confirm: "승인" },
    revision: { question: "어디를 다시 해볼까요? 이유를 한 줄로 적어 주세요.", noteLabel: "이유", placeholder: "예: 로그인 실패 화면 안내가 빠졌어요", confirm: "수정 요청" },
    reject: { question: "왜 그만둘까요? 이유를 한 줄로 적어 주세요.", noteLabel: "이유", placeholder: "예: 이번 분기에는 하지 않기로 했어요", confirm: "그만두기" },
  };

  function decisionPanel(decision) {
    const copy = DECISION_COPY[decision.kind] || DECISION_COPY.approve;
    const rejecting = decision.kind === "reject";
    return `<div class="decision-panel ${rejecting ? "reject" : ""}">
      <p>${escapeHtml(copy.question)}</p>
      <label class="field">
        <span>${escapeHtml(copy.noteLabel)}</span>
        <textarea id="approval-note" rows="2" maxlength="500" placeholder="${escapeHtml(copy.placeholder)}"></textarea>
      </label>
      <div class="decision-actions">
        <button class="btn btn-ghost" data-action="decision-cancel" type="button">취소</button>
        <button class="btn ${rejecting ? "btn-danger" : "btn-primary"}" data-action="decision-confirm" data-decision="${escapeHtml(decision.kind)}" type="button">${escapeHtml(copy.confirm)}</button>
      </div>
    </div>`;
  }

  function simpleSummary(task) {
    const analysis = task.scenario_analysis;
    const adopt = analysis
      ? (analysis.recommendations || []).find((rec) => rec.recommendation_type === "adopt")
      : null;
    const friendly = FRIENDLY_STATUS[task.status] || "진행 중이에요";
    const openDecision = state.decision && state.decision.id === task.id ? state.decision : null;

    let line;
    if (task.status === "awaiting_approval") line = "에이전트가 결과를 준비했어요. 맞는지 보고 정해 주세요.";
    else if (task.status === "approved") line = "승인되어 마무리됐어요. 기록은 이 기기에 남아 있어요.";
    else if (task.status === "rejected") line = "이번에는 하지 않기로 했어요. 이유도 함께 저장했어요.";
    else if (task.status === "failed") line = "중간에 문제가 생겼어요. 다시 시도할 수 있어요.";
    else if (task.status === "running") line = "자료를 모으고 검토하는 중이에요. 잠시만 기다려 주세요.";
    else line = "아직 시작하지 않았어요. 버튼을 누르면 에이전트가 시작해요.";

    const sourceCount = analysis && analysis.sources ? analysis.sources.length : (task.evidence || []).length;
    const checkCount = (task.verifications || []).length;

    return `<div class="simple-summary">
      <div class="simple-status">
        ${statusBadge(task.status)}
        <span class="simple-status-text">${escapeHtml(friendly)}</span>
      </div>
      <p class="simple-line">${escapeHtml(line)}</p>
      ${adopt ? `<p class="simple-line muted">에이전트 추천: ${escapeHtml(adopt.title)}</p>` : ""}
      <p class="simple-line muted">확인한 자료 ${sourceCount}개 · 검토 ${checkCount}번 · 지금 단계: ${escapeHtml(task.stage_label || task.current_stage)}</p>
      ${openDecision ? decisionPanel(openDecision) : summaryActions(task)}
    </div>`;
  }

  function renderSummary() {
    const task = state.currentTask;
    const node = $("#drawer-summary");
    if (task && node) node.innerHTML = simpleSummary(task);
  }

  function renderDrawer(task) {
    const briefBtn = $("#brief-btn");
    if (briefBtn) briefBtn.hidden = !("speechSynthesis" in window);
    $("#drawer-eyebrow").textContent = `${escapeHtml(task.id)} · ${escapeHtml(task.orchestrator || "personal-agent-orchestrator")}`;
    $("#drawer-title").textContent = task.title;
    const body = $("#drawer-body");
    body.innerHTML = `
      <div id="drawer-summary">${simpleSummary(task)}</div>
      ${task.error ? `<div class="error-section"><p>${escapeHtml(task.error)}</p></div>` : ""}
      <details class="tech-view" id="tech-view">
        <summary>상세 기술 보기 (Technical View) — 근거·점수·파이프라인</summary>
        <div class="tech-body">
          <div class="drawer-meta">
            <span class="domain-chip">${escapeHtml(DOMAIN_LABEL[task.domain] || task.domain)}</span>
            <span class="domain-chip">${escapeHtml(TYPE_LABEL[task.task_type] || task.task_type)}</span>
            <span class="domain-chip">${escapeHtml(task.priority)}</span>
            <span class="domain-chip">${escapeHtml(task.engine)} engine</span>
            <span class="muted small">확신도 ${pct(task.confidence)} · 갱신 ${escapeHtml(fmtDate(task.updated_at))}</span>
          </div>
          <div class="drawer-section">
            <div class="section-head"><h3>파이프라인</h3><span class="section-kicker">${escapeHtml(task.stage_label || "")} · 확신도 ${pct(task.confidence)}</span></div>
            ${pipelineStrip(task)}
            <div style="margin-top:14px">${renderTimeline(task)}</div>
          </div>
          ${evidenceSection(task)}
          ${planSection(task)}
          ${proposalSection(task)}
          ${verificationSection(task)}
          ${scenarioSection(task)}
          ${impactSection(task)}
          ${decisionRecord(task)}
        </div>
      </details>
    `;
  }

  // ---------------------------------------------------------------- actions
  async function runCurrent() {
    const task = state.currentTask;
    if (!task) return;
    toast("에이전트가 파이프라인을 실행하는 중…");
    try {
      const result = await api(`/api/tasks/${task.id}/run`, { method: "POST" });
      toast(result.message || "실행 완료", result.ok ? "ok" : "error");
      await refresh();
      await openTask(task.id);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function decide(decision) {
    const task = state.currentTask;
    if (!task) return;
    const note = (($("#approval-note") || {}).value || "").trim();
    if ((decision === "reject" || decision === "revision") && note.length < 2) {
      toast("이유를 2자 이상 적어 주세요.", "error");
      $("#approval-note")?.focus();
      return;
    }
    const labels = { approve: "승인", reject: "거절", revision: "수정 요청" };
    try {
      const result = await api(`/api/tasks/${task.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision, note, approver: "operator" }),
      });
      state.decision = null;
      toast(result.message || `${labels[decision]}했어요.`, "ok");
      await refresh();
      if (result.task) {
        state.currentTask = result.task;
        state.artifacts = result.task.proposals?.length
          ? result.task.proposals[result.task.proposals.length - 1].artifacts
          : [];
        state.activeArtifact = 0;
        renderDrawer(result.task);
      }
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function copyActiveArtifact() {
    const artifact = state.artifacts[state.activeArtifact];
    if (!artifact) return;
    try {
      await navigator.clipboard.writeText(artifact.code || "");
      toast("코드를 복사했습니다.", "ok");
    } catch {
      toast("복사 권한이 없습니다. 코드 블록을 직접 선택해 주세요.", "error");
    }
  }

  // ---------------------------------------------------------------- voice
  const voice = { recognition: null, listening: false, target: "dialog" };

  function setupVoice() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const buttons = [$("#quick-voice-btn"), $("#voice-task-btn")].filter(Boolean);
    if (!SpeechRecognition) {
      buttons.forEach((button) => {
        button.hidden = true;
        button.title = "이 브라우저는 음성 입력을 지원하지 않습니다. 직접 입력해 주세요.";
      });
      return;
    }
    const recognition = new SpeechRecognition();
    recognition.lang = "ko-KR";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.addEventListener("start", () => {
      voice.listening = true;
      buttons.forEach((button) => {
        button.classList.add("is-listening");
        button.setAttribute("aria-label", "듣는 중… 다시 누르면 멈춥니다");
      });
    });
    recognition.addEventListener("end", () => {
      voice.listening = false;
      buttons.forEach((button) => {
        button.classList.remove("is-listening");
        button.setAttribute("aria-label", "말로 입력하기");
      });
    });
    recognition.addEventListener("result", (event) => {
      const transcript = Array.from(event.results || [])
        .map((result) => result[0]?.transcript || "")
        .join(" ")
        .trim();
      if (!transcript) return;
      if (voice.target === "quick") {
        const quick = $("#quick-task-input");
        if (quick) quick.value = transcript.slice(0, 240);
        toast("말한 내용을 적었어요. “시작하기”를 눌러 주세요.", "ok");
        return;
      }
      const title = $("#field-title");
      const description = $("#field-description");
      if (title && !title.value.trim()) {
        title.value = transcript.slice(0, 80);
      } else if (description) {
        description.value = `${description.value ? `${description.value} ` : ""}${transcript}`;
      }
      toast("음성 입력을 반영했습니다. 필요하면 다듬어 주세요.", "ok");
    });
    recognition.addEventListener("error", (event) => {
      const messages = {
        "not-allowed": "마이크 권한이 거부되었습니다. 브라우저 설정에서 허용해 주세요.",
        "no-speech": "음성이 감지되지 않았습니다. 다시 시도해 주세요.",
        network: "음성 인식 네트워크가 없습니다. 오프라인에서는 직접 입력해 주세요.",
        aborted: "",
      };
      const message = messages[event.error];
      if (message) toast(message, "error");
    });
    voice.recognition = recognition;
    buttons.forEach((button) => {
      button.hidden = false;
    });
  }

  function startVoiceTask(target = "quick") {
    voice.target = target;
    if (!voice.recognition) {
      toast("이 브라우저는 음성 입력을 지원하지 않습니다. 직접 입력해 주세요.", "error");
      return;
    }
    if (target === "dialog") {
      const dialog = $("#task-dialog");
      if (!dialog.open) dialog.showModal();
    }
    try {
      voice.recognition.start();
      setTimeout(() => {
        if (target === "quick") $("#quick-task-input")?.focus();
        else $("#field-description")?.focus();
      }, 120);
    } catch {
      toast("이미 음성을 듣고 있습니다.", "error");
    }
  }

  function buildBriefing(task) {
    const verifications = task.verifications || [];
    const proposalCheck = [...verifications].reverse().find((item) => item.stage === "proposal");
    const finalCheck = [...verifications].reverse().find((item) => item.stage === "final");
    const analysis = task.scenario_analysis;
    const impact = task.future_impact;
    const parts = [
      `${task.title}.`,
      `현재 상태는 ${STATUS_LABEL[task.status] || task.status}, ${task.stage_label || task.current_stage} 단계입니다.`,
    ];
    if (task.confidence) parts.push(`전체 확신도 ${pct(task.confidence)}.`);
    if (proposalCheck) parts.push(`생성 검증 ${pct(proposalCheck.score)}, ${proposalCheck.verdict === "pass" ? "통과" : proposalCheck.verdict}.`);
    if (finalCheck) parts.push(`최종 검증 ${pct(finalCheck.score)}.`);
    if (analysis && analysis.recommendations && analysis.recommendations.length) {
      const adopt = analysis.recommendations.find((rec) => rec.recommendation_type === "adopt");
      if (adopt) parts.push(`권고는 ${adopt.title}입니다.`);
    }
    if (impact) {
      parts.push(
        `장기 영향은 100점 만점에 ${Math.round(Number(impact.overall_score || 0))}점, ${IMPACT_LABEL[impact.impact_type] || impact.impact_type}입니다.`
      );
    }
    if (task.status === "awaiting_approval") {
      parts.push("사람의 승인을 기다리고 있습니다. 승인, 수정 요청, 거절 중에서 선택해 주세요.");
    }
    if (task.status === "failed" && task.error) parts.push(`실패 사유는 ${task.error}입니다.`);
    const sourceCount = analysis && analysis.sources ? analysis.sources.length : (task.evidence || []).length;
    parts.push(`인용된 출처는 ${sourceCount}건이며, 출처와 근거 추적 목록에서 확인할 수 있습니다.`);
    return parts.join(" ");
  }

  function speakBriefing(task) {
    if (!task) return;
    if (!("speechSynthesis" in window)) {
      toast("이 브라우저는 음성 합성을 지원하지 않습니다.", "error");
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(buildBriefing(task));
    utterance.lang = "ko-KR";
    utterance.rate = 1.02;
    utterance.pitch = 1;
    window.speechSynthesis.speak(utterance);
    toast("음성 브리핑을 재생합니다.", "ok");
  }

  // ---------------------------------------------------------------- events
  function switchView(name) {
    $$(".view").forEach((view) => view.classList.add("is-hidden"));
    const view = $(`#view-${name}`);
    if (view) view.classList.remove("is-hidden");
    $$(".tab").forEach((item) => {
      const active = item.dataset.nav === name;
      item.classList.toggle("is-active", active);
      if (active) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    });
    if (name === "tasks") renderTasks();
    window.scrollTo({ top: 0 });
  }

  function bind() {
    $$("[data-nav]").forEach((node) =>
      node.addEventListener("click", (event) => {
        if (node.tagName === "A") event.preventDefault();
        switchView(node.dataset.nav);
      })
    );

    $("#new-task-btn").addEventListener("click", () => {
      resetClarify();
      $("#task-dialog").showModal();
      setTimeout(() => $("#field-title").focus(), 30);
    });

    $("#voice-task-btn")?.addEventListener("click", () => startVoiceTask("dialog"));
    $("#brief-btn")?.addEventListener("click", () => speakBriefing(state.currentTask));
    $("#quick-voice-btn")?.addEventListener("click", () => startVoiceTask("quick"));
    $("#quick-submit")?.addEventListener("click", quickCreate);
    $("#home-status-btn")?.addEventListener("click", () => {
      state.homeExpanded = !state.homeExpanded;
      renderTodo(state.tasks || []);
    });
    $("#quick-task-input")?.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        quickCreate();
      }
    });
    $$("[data-example]").forEach((chip) =>
      chip.addEventListener("click", () => {
        const input = $("#quick-task-input");
        if (!input) return;
        input.value = chip.dataset.example || "";
        input.focus();
      })
    );
    setupVoice();

    $$("[data-close-dialog]").forEach((node) =>
      node.addEventListener("click", () => $("#task-dialog").close())
    );

    $("#task-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const submitBtn = $("#task-submit");
      const split = (value) =>
        String(value || "")
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean);
      const payload = {
        title: $("#field-title").value.trim(),
        description: $("#field-description").value.trim(),
        domain: $("#field-domain").value,
        task_type: $("#field-task-type").value,
        priority: $("#field-priority").value,
        constraints: split($("#field-constraints").value),
        success_criteria: split($("#field-criteria").value),
        auto_run: $("#field-auto-run").checked,
      };
      submitBtn.disabled = true;
      submitBtn.textContent = payload.auto_run ? "에이전트 실행 중…" : "접수 중…";
      try {
        const result = await api("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        if (result.status === "needs_clarification") {
          // Keep what was typed, ask, and let the next submit carry the answers.
          const questions = (result.clarification || {}).questions || [];
          clarify.base = payload.description;
          renderClarify(questions);
          toast(result.message || "몇 가지만 확인하면 시작할 수 있어요.", "ok");
          return;
        }
        $("#task-dialog").close();
        resetClarify();
        form.reset();
        $("#field-auto-run").checked = true;
        toast(result.message || "접수되었습니다.", result.ok ? "ok" : "error");
        await refresh();
        if (result.task) openTask(result.task.id);
      } catch (error) {
        toast(error.message, "error");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "맡기기";
      }
    });

    $("#drawer-close").addEventListener("click", closeDrawer);
    const tokenSave = $("#auth-token-save");
    if (tokenSave) tokenSave.addEventListener("click", saveTokenFromPanel);
    const tokenClear = $("#auth-token-clear");
    if (tokenClear) tokenClear.addEventListener("click", clearSavedToken);
    if (auth) auth.onChange(renderAccess);

    const contributionToggle = $("#contribution-toggle");
    if (contributionToggle) {
      contributionToggle.addEventListener("change", (event) =>
        toggleContribution(event.currentTarget.checked)
      );
    }
    $$("input[name='approval-policy']").forEach((input) =>
      input.addEventListener("change", (event) => setApprovalPolicy(event.currentTarget.value))
    );
    $("#drawer-backdrop").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", (event) => {
      const drawer = $("#task-drawer");
      if (!drawer.classList.contains("is-open")) return;
      if (event.key === "Escape") {
        closeDrawer();
        return;
      }
      if (event.key !== "Tab") return;
      // Keep keyboard focus inside the open drawer.
      const focusables = $$(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])',
        drawer
      ).filter((node) => node.offsetParent !== null);
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });

    // Delegated clicks: rows, drawer actions, filters.
    document.addEventListener("click", (event) => {
      const row = event.target.closest("[data-task-id]");
      if (row) {
        openTask(row.dataset.taskId);
        return;
      }
      const nav = event.target.closest("[data-nav]");
      if (nav && nav.classList.contains("btn")) {
        switchView(nav.dataset.nav);
        return;
      }
      const action = event.target.closest("[data-action]");
      if (action) {
        const kind = action.dataset.action;
        if (kind === "run") runCurrent();
        if (kind === "open-decision") {
          state.decision = { id: state.currentTask?.id, kind: action.dataset.decision };
          renderSummary();
          setTimeout(() => $("#approval-note")?.focus({ preventScroll: true }), 20);
        }
        if (kind === "decision-cancel") {
          state.decision = null;
          renderSummary();
        }
        if (kind === "decision-confirm") decide(action.dataset.decision);
        if (kind === "copy") copyActiveArtifact();
        if (kind === "brief") speakBriefing(state.currentTask);
        if (kind === "quick-approve") quickApprove(action.dataset.id);
        if (kind === "quick-approve-confirm") confirmQuickApprove(action.dataset.id);
        if (kind === "quick-approve-cancel") cancelQuickApprove();
        if (kind === "quick-review") quickReview(action.dataset.id);
        if (kind === "artifact") {
          state.activeArtifact = Number(action.dataset.index);
          if (state.currentTask) renderDrawer(state.currentTask);
        }
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      const row = event.target.closest("[data-task-id]");
      if (row) openTask(row.dataset.taskId);
    });

    $$("[data-filter]").forEach((chip) =>
      chip.addEventListener("click", () => {
        state.filter = chip.dataset.filter;
        $$("[data-filter]").forEach((item) => {
          const active = item === chip;
          item.classList.toggle("is-active", active);
          item.setAttribute("aria-pressed", active ? "true" : "false");
        });
        renderTasks();
      })
    );
  }

  document.addEventListener("DOMContentLoaded", () => {
    bind();
    boot();
  });
})();
