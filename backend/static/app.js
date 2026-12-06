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
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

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
    return date.toLocaleString("ko-KR", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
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
    const node = document.createElement("div");
    node.className = `toast ${tone}`;
    node.textContent = message;
    stack.append(node);
    setTimeout(() => {
      node.style.opacity = "0";
      setTimeout(() => node.remove(), 240);
    }, 4200);
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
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

  function renderEngine(meta) {
    const badge = $("#engine-text");
    const env = $("#env-badge");
    if (meta.llm_enabled) {
      badge.textContent = "하이브리드 엔진 · LLM 연결됨";
      env.textContent = "hybrid · sqlite";
    } else {
      badge.textContent = "오프라인 엔진 · 외부 의존 없음";
      env.textContent = "offline · sqlite";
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
            <span class="asi-count">${escapeHtml(moduleCount(module.id))}</span>
            <div class="asi-module-top">
              <span class="asi-glyph" aria-hidden="true">${escapeHtml(module.role.slice(0, 1))}</span>
              <span class="asi-role">${escapeHtml(module.role)}</span>
            </div>
            <h3 class="asi-name">${escapeHtml(module.name)}</h3>
            <p class="asi-desc">${escapeHtml(module.description)}</p>
            <div class="asi-stages">${stages}</div>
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
  function taskRow(task, columns) {
    return `<tr data-task-id="${escapeHtml(task.id)}" tabindex="0">
      <td><span class="task-title">${escapeHtml(task.title)}</span>
        <span class="task-sub">${escapeHtml(TYPE_LABEL[task.task_type] || task.task_type)} · ${escapeHtml(task.id)}</span></td>
      ${columns.includes("domain") ? `<td><span class="domain-chip">${escapeHtml(DOMAIN_LABEL[task.domain] || task.domain)}</span></td>` : ""}
      <td>${statusBadge(task.status)}</td>
      <td><span class="stage-chip">${escapeHtml(task.stage_label || STAGE_LABEL[task.current_stage] || task.current_stage)}</span></td>
      <td>${confidenceCell(task.confidence)}</td>
      <td class="muted small">${escapeHtml(columns.includes("domain") ? fmtDate(task.created_at) : fmtDate(task.updated_at))}</td>
    </tr>`;
  }

  function renderTasks() {
    const tasks = state.tasks || [];
    const recent = tasks.slice(0, 6);
    const recentBody = $("#recent-tasks");
    recentBody.innerHTML = recent.length
      ? recent.map((task) => taskRow(task, [])).join("")
      : `<tr><td colspan="5" class="empty-cell">아직 과업이 없습니다. “새 과업”으로 첫 과업을 맡겨 보세요.</td></tr>`;

    const filtered = state.filter ? tasks.filter((task) => task.status === state.filter) : tasks;
    const body = $("#all-tasks");
    body.innerHTML = filtered.length
      ? filtered.map((task) => taskRow(task, ["domain"])).join("")
      : `<tr><td colspan="6" class="empty-cell">조건에 맞는 과업이 없습니다.</td></tr>`;
  }

  // ---------------------------------------------------------------- drawer
  function openDrawer() {
    $("#drawer-backdrop").hidden = false;
    const drawer = $("#task-drawer");
    drawer.classList.add("is-open");
    drawer.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
  }

  function closeDrawer() {
    $("#drawer-backdrop").hidden = true;
    const drawer = $("#task-drawer");
    drawer.classList.remove("is-open");
    drawer.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    state.currentTask = null;
  }

  async function openTask(taskId) {
    openDrawer();
    const body = $("#drawer-body");
    body.innerHTML = `<p class="muted">파이프라인을 불러오는 중…</p>`;
    try {
      const task = await api(`/api/tasks/${encodeURIComponent(taskId)}`);
      state.currentTask = task;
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
            (item) => `<article class="evidence-card">
              <div class="evidence-top">
                <span class="evidence-title">${escapeHtml(item.title)}</span>
                <span class="${item.is_simulated ? "sim-badge" : "real-badge"}">${item.is_simulated ? "휴리스틱" : "실측"}</span>
              </div>
              <span class="evidence-source">${escapeHtml(item.source)}</span>
              <p class="evidence-excerpt">${escapeHtml(item.excerpt || item.content || "")}</p>
              <div class="evidence-foot">
                <span class="confidence">${bar(item.confidence, "green")}${pct(item.confidence)}</span>
                <span class="evidence-id">${escapeHtml(item.id)}</span>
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
      <p class="muted small" style="margin-top:8px; white-space:pre-line">${escapeHtml(proposal.approach)}</p>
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
              <button class="btn btn-sm copy-btn" data-action="copy" type="button">복사</button>
            </div>`
          : `<p class="muted">산출물이 없습니다.</p>`
      }
      ${
        (proposal.risks || []).length
          ? `<div style="margin-top:12px"><p class="section-kicker">RISKS</p>${(proposal.risks || [])
              .map(
                (risk) =>
                  `<p class="muted small" style="margin-top:6px">· <strong style="color:#c3cbe0">${escapeHtml(risk.title)}</strong> (${escapeHtml(risk.severity)}) — ${escapeHtml(risk.mitigation)}</p>`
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
        <span class="verdict-score" style="color:${passed ? "var(--green)" : record.verdict === "warn" ? "var(--amber)" : "var(--red)"}">${pct(record.score)}</span>
        <span class="badge badge-${passed ? "approved" : record.verdict === "warn" ? "awaiting_approval" : "failed"}">${escapeHtml(title)} · ${escapeHtml(record.verdict)}</span>
        <span class="muted small">${escapeHtml(record.notes)}</span>
      </div>
      <div class="check-list">
        ${(record.checks || [])
          .map(
            (check) => `<div class="check-row">
              <span class="check-mark ${check.passed ? "pass" : "fail"}">${check.passed ? "✓" : "✕"}</span>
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
    const evidenceById = Object.fromEntries((task.evidence || []).map((item) => [item.id, item]));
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
              <div class="scenario-meta">${(scenario.evidence_ids || [])
                .map(
                  (id) =>
                    `<span class="tag evidence" title="${escapeHtml(evidenceById[id] ? evidenceById[id].title : id)}">${escapeHtml(id.slice(-8))}</span>`
                )
                .join("")}</div>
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
                  ${(rec.scenario_ids || [])
                    .map((id) => `<span class="tag">시나리오 ${escapeHtml(id.slice(-10))}</span>`)
                    .join("")}
                  ${(rec.evidence_ids || [])
                    .map((id) => `<span class="tag evidence">근거 ${escapeHtml(id.slice(-8))}</span>`)
                    .join("")}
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
                    <td>${(row.evidence_ids || []).map((id) => `<span class="tag evidence">${escapeHtml(id.slice(-8))}</span>`).join(" ")}</td>
                    <td>${pct(row.confidence)}</td>
                  </tr>`
                )
                .join("")}</tbody>
            </table>`
          : ""
      }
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
      <p class="muted small" style="margin-top:12px">${escapeHtml(impact.narrative)}</p>
      <div class="horizon-list">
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

  function approvalSection(task) {
    if (task.status === "awaiting_approval") {
      return `<div class="approval-box">
        <h3>거버넌스 ASI · 사람의 결정이 필요합니다</h3>
        <p class="muted small">검증을 통과한 결과입니다. 승인 전에는 어떤 부작용 있는 동작도 실행되지 않습니다.</p>
        <textarea class="approval-note" id="approval-note" rows="2" placeholder="승인·거절·수정 요청 사유 (거절/수정은 필수)"></textarea>
        <div class="approval-actions">
          <button class="btn btn-approve" data-action="decide" data-decision="approve" type="button">승인</button>
          <button class="btn btn-revision" data-action="decide" data-decision="revision" type="button">수정 요청</button>
          <button class="btn btn-reject" data-action="decide" data-decision="reject" type="button">거절</button>
        </div>
      </div>`;
    }
    if (task.approved_by) {
      return `<div class="drawer-section">
        <div class="section-head"><h3>결정 기록</h3><span class="section-kicker">GOVERNANCE ASI</span></div>
        <p class="decision-record">${statusBadge(task.status)} · ${escapeHtml(task.approved_by)} · ${escapeHtml(fmtDate(task.decided_at))}</p>
        ${task.approval_note ? `<p class="muted small" style="margin-top:6px">${escapeHtml(task.approval_note)}</p>` : ""}
      </div>`;
    }
    return "";
  }

  function renderDrawer(task) {
    $("#drawer-eyebrow").textContent = `${escapeHtml(task.id)} · ${escapeHtml(task.orchestrator || "personal-agent-orchestrator")}`;
    $("#drawer-title").textContent = task.title;
    const canRun = !["awaiting_approval", "approved", "rejected", "running"].includes(task.status);
    const body = $("#drawer-body");
    body.innerHTML = `
      <div class="drawer-meta">
        ${statusBadge(task.status)}
        <span class="domain-chip">${escapeHtml(DOMAIN_LABEL[task.domain] || task.domain)}</span>
        <span class="domain-chip">${escapeHtml(TYPE_LABEL[task.task_type] || task.task_type)}</span>
        <span class="domain-chip">${escapeHtml(task.priority)}</span>
        <span class="domain-chip">${escapeHtml(task.engine)} engine</span>
        <span class="muted small">갱신 ${escapeHtml(fmtDate(task.updated_at))}</span>
        ${canRun ? `<button class="btn btn-sm" data-action="run" type="button" style="margin-left:auto">${task.status === "failed" ? "실패 지점부터 재개" : "파이프라인 실행"}</button>` : ""}
      </div>
      ${task.error ? `<div class="drawer-section" style="border-color:rgba(255,127,143,.35)"><p class="muted small" style="color:var(--red)">${escapeHtml(task.error)}</p></div>` : ""}
      <div class="drawer-section">
        <div class="section-head"><h3>파이프라인</h3><span class="section-kicker">${escapeHtml(task.stage_label || "")} · 확신도 ${pct(task.confidence)}</span></div>
        ${pipelineStrip(task)}
        <div style="margin-top:14px">${renderTimeline(task)}</div>
      </div>
      ${approvalSection(task)}
      ${evidenceSection(task)}
      ${planSection(task)}
      ${proposalSection(task)}
      ${verificationSection(task)}
      ${scenarioSection(task)}
      ${impactSection(task)}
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
    const note = ($("#approval-note") || {}).value || "";
    if ((decision === "reject" || decision === "revision") && note.trim().length < 2) {
      toast("거절 또는 수정 요청에는 사유를 2자 이상 적어 주세요.", "error");
      $("#approval-note")?.focus();
      return;
    }
    const labels = { approve: "승인", reject: "거절", revision: "수정 요청" };
    if (!window.confirm(`이 과업을 ${labels[decision]}할까요?`)) return;
    try {
      const result = await api(`/api/tasks/${task.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision, note, approver: "operator" }),
      });
      toast(result.message, "ok");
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

  // ---------------------------------------------------------------- events
  function switchView(name) {
    $$(".view").forEach((view) => view.classList.add("is-hidden"));
    const view = $(`#view-${name}`);
    if (view) view.classList.remove("is-hidden");
    $$(".nav-item").forEach((item) => item.classList.toggle("is-active", item.dataset.nav === name));
    $("#page-title").textContent =
      name === "dashboard" ? "Control Tower" : name === "tasks" ? "과업" : "특화 ASI";
    if (name === "tasks") renderTasks();
  }

  function bind() {
    $$("[data-nav]").forEach((node) =>
      node.addEventListener("click", () => switchView(node.dataset.nav))
    );

    $("#new-task-btn").addEventListener("click", () => {
      $("#task-dialog").showModal();
      setTimeout(() => $("#field-title").focus(), 30);
    });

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
        $("#task-dialog").close();
        form.reset();
        $("#field-auto-run").checked = true;
        toast(result.message || "접수되었습니다.", result.ok ? "ok" : "error");
        await refresh();
        if (result.task) openTask(result.task.id);
      } catch (error) {
        toast(error.message, "error");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "에이전트에 맡기기";
      }
    });

    $("#drawer-close").addEventListener("click", closeDrawer);
    const contributionToggle = $("#contribution-toggle");
    if (contributionToggle) {
      contributionToggle.addEventListener("change", (event) =>
        toggleContribution(event.currentTarget.checked)
      );
    }
    $("#drawer-backdrop").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && $("#task-drawer").classList.contains("is-open")) closeDrawer();
    });

    // Delegated clicks: rows, drawer actions, filters.
    document.addEventListener("click", (event) => {
      const row = event.target.closest("tr[data-task-id]");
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
        if (kind === "decide") decide(action.dataset.decision);
        if (kind === "copy") copyActiveArtifact();
        if (kind === "artifact") {
          state.activeArtifact = Number(action.dataset.index);
          if (state.currentTask) renderDrawer(state.currentTask);
        }
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      const row = event.target.closest("tr[data-task-id]");
      if (row) openTask(row.dataset.taskId);
    });

    $$("[data-filter]").forEach((chip) =>
      chip.addEventListener("click", () => {
        state.filter = chip.dataset.filter;
        $$("[data-filter]").forEach((item) => item.classList.toggle("is-active", item === chip));
        renderTasks();
      })
    );
  }

  document.addEventListener("DOMContentLoaded", () => {
    bind();
    boot();
  });
})();
