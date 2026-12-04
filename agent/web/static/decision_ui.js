const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const safeLink = (url) => /^https:\/\//i.test(url || "") ? url : "";
const endpoint = (id, suffix) => `/api/jobs/${encodeURIComponent(id)}/${suffix}`;
const statusLabel = (status) => ({ new: "Encontrada", discovered: "Encontrada",
  scored: "Avaliada", generated: "Currículo pronto", approved: "Pronta para envio",
  human_review: "Precisa de atenção", applied: "Enviada",
  already_applied: "Candidatura anterior", skipped: "Descartada",
  closed: "Encerrada", error: "Precisa de revisão", failed: "Precisa de revisão"
}[status] || "Sem situação registrada");
const stageLabel = (stage) => ({ test: "Teste", assessment: "Avaliação",
  interview: "Entrevista", offer: "Proposta", hired: "Contratado",
  rejected: "Não selecionado", withdrawn: "Retirada",
  inscricao_concluida: "Inscrição concluída" }[stage] || "Sem etapa informada");
const QUEUE_PAGE = 3;
const JOB_PAGE = 15;
const cleanPreview = (value) => String(value || "")
  .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
  .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
  .replace(/[#*_`]+/g, " ").replace(/\s+/g, " ").trim();
const companyLabel = (value) => /^[^!#\[\]]{1,70}$/.test(value || "") ? value.trim() : "";

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Não foi possível concluir a ação.");
  return data;
}

const state = { queue: [], jobs: [], facts: [], mails: [], kind: "priority",
  queueShown: QUEUE_PAGE, jobShown: JOB_PAGE, selected: new Set(), openJobId: null };

function showView(view) {
  if (view !== "mail") {
    $("mail-panel").hidden = true;
    $("btn-mail").setAttribute("aria-expanded", "false");
  }
  $("home-panel").hidden = view === "jobs" || view === "mail";
  $("jobs-panel").hidden = view !== "jobs";
  if (view !== "jobs") $("decision-detail").hidden = true;
  for (const [id, active] of [["btn-home", view === "home"],
      ["btn-jobs", view === "jobs"], ["btn-mail", view === "mail"],
      ["btn-profile", view === "profile"]]) {
    if (active) $(id).setAttribute("aria-current", "page");
    else $(id).removeAttribute("aria-current");
  }
  const profile = view === "profile";
  $("decision-overview").hidden = profile;
  $("decision-filters").hidden = profile;
  $("home-panel").classList.toggle("profile-view", profile);
  $("decision-title").textContent = profile
    ? "Seu currículo, com informações confiáveis" : "Sua carreira em movimento.";
  $("home-panel").querySelector(".section-line h2").textContent = profile
    ? "Experiências para revisar" : "Seu próximo passo";
  if (profile) $("decision-intro").textContent =
    "Confira cada afirmação antes de usá-la em um currículo adaptado.";
  else renderOverview();
  $("app-scroll").scrollTop = 0;
}

function filteredQueue() {
  return state.queue.filter((item) => state.kind === "priority"
    ? item.kind !== "fact" : item.kind === state.kind);
}

function renderOverview() {
  const counts = { email: 0, application: 0, fact: 0 };
  state.queue.forEach((item) => { if (item.kind in counts) counts[item.kind] += 1; });
  const cards = [
    ["email", "Mensagens", "Convites e próximas etapas", "✉"],
    ["application", "Candidaturas", "O que falta concluir", "↗"],
    ["fact", "Meu currículo", "Experiências para conferir", "✦"],
  ];
  $("decision-overview").innerHTML = cards.map(([kind, label, description, icon]) =>
    `<button type="button" class="overview-card" data-kind="${kind}">
      <span class="overview-top"><span class="overview-icon" aria-hidden="true">${icon}</span>
        <span aria-hidden="true" class="overview-arrow">↗</span></span>
      <span class="overview-number">${counts[kind]}</span>
      <strong>${label}</strong><small>${description}</small></button>`).join("");
  if ($("btn-profile").getAttribute("aria-current") !== "page") {
    $("decision-intro").textContent = counts.email + counts.application
      ? "Veja o que merece sua atenção e escolha seu próximo passo."
      : "Tudo em dia! Explore suas vagas e acompanhe as novidades.";
  }
}

function renderQueue() {
  const items = filteredQueue();
  const shown = items.slice(0, state.queueShown);
  $("decision-count").textContent = `${items.length} ${items.length === 1 ? "item" : "itens"}`;
  $("decision-list").innerHTML = shown.map((item) => {
    const label = { email: "Resposta por e-mail", application: "Candidatura",
      fact: "Fato do currículo" }[item.kind];
    const company = companyLabel(item.company);
    const source = item.kind === "fact"
      ? `<small>Trecho encontrado em ${esc(item.source_file || "currículo")}</small>`
      : company ? `<small>${esc(company)}</small>` : "";
    const actions = item.kind === "fact"
      ? `<label><input type="checkbox" data-fact-select="${esc(item.fact_id)}" ${state.selected.has(item.fact_id) ? "checked" : ""} /> Selecionar</label>
         <button type="button" data-fact="${esc(item.fact_id)}" data-decision="approved">Aprovar</button>
         <button type="button" data-fact="${esc(item.fact_id)}" data-decision="edit">Editar</button>
         <button type="button" data-fact="${esc(item.fact_id)}" data-decision="rejected">Rejeitar</button>`
      : `${item.job_id ? `<button type="button" data-open-job="${esc(item.job_id)}">Ver candidatura</button>` : ""}
         ${safeLink(item.url) ? `<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">Abrir mensagem ou vaga</a>` : ""}`;
    return `<article class="decision-card" data-kind="${esc(item.kind)}"><span class="decision-kind">${label}</span>
      <strong>${esc(item.title)}</strong>${source}
      ${item.kind === "fact" ? `<p>Trecho original: ${esc(item.detail || "").slice(0, 450)}</p>` :
        item.detail ? `<p>${esc(cleanPreview(item.detail)).slice(0, 210)}</p>` : ""}
      <div class="decision-card-actions">${actions}</div></article>`;
  }).join("") || '<p class="decision-empty">Tudo em dia por aqui. Veja suas vagas para acompanhar o andamento.</p>';
  $("btn-more-decisions").hidden = items.length <= state.queueShown;
  $("fact-tools").hidden = state.kind !== "fact";
  $("btn-approve-facts").disabled = !state.selected.size;
  $("btn-reject-facts").disabled = !state.selected.size;
  document.querySelectorAll("#decision-filters button").forEach((button) =>
    button.setAttribute("aria-pressed", String(button.dataset.kind === state.kind)));
}

function renderJobs() {
  const query = ($("decision-search").value || "").toLocaleLowerCase();
  const group = $("decision-status").value;
  const jobs = state.jobs.filter((job) => {
    const matches = `${job.title} ${job.company}`.toLocaleLowerCase().includes(query);
    if (!matches) return false;
    if (group === "active") return ["applied", "already_applied", "human_review"].includes(job.status);
    if (group === "ready") return ["new", "generated", "approved", "error"].includes(job.status);
    return true;
  }).sort((a, b) => (b.last_seen || "").localeCompare(a.last_seen || ""));
  $("decision-jobs-count").textContent = `${jobs.length} ${jobs.length === 1 ? "vaga" : "vagas"}`;
  $("decision-jobs-list").innerHTML = jobs.slice(0, state.jobShown).map((job) => {
    const stage = job.recruitment_stage ? `Etapa: ${stageLabel(job.recruitment_stage)}` : "Etapa ainda não informada";
    return `<button type="button" class="decision-job" data-open-job="${esc(job.job_id)}">
       <span class="job-row-main"><strong>${esc(job.title)}</strong>
         <span class="job-state">${esc(statusLabel(job.status))}</span></span>
       <span>${esc(job.company || "Empresa não identificada")}${job.location ? ` · ${esc(job.location)}` : ""}</span>
       <small>${esc(stage)}</small>
     </button>`;
  }).join("") || '<p class="decision-empty">Nenhuma vaga corresponde a este filtro.</p>';
  $("btn-more-jobs").hidden = jobs.length <= state.jobShown;
}

async function openJob(jobId) {
  const job = state.jobs.find((entry) => entry.job_id === jobId);
  if (!job) return;
  const [kit, review] = await Promise.all([
    request(endpoint(jobId, "interview-kit")), request(endpoint(jobId, "claims")),
  ]);
  const related = state.mails.filter((mail) => mail.job_id === jobId);
  const facts = Object.fromEntries(state.facts.map((fact) => [fact.id, fact]));
  const approved = state.facts.filter((fact) => fact.status === "approved");
  state.openJobId = jobId;
  showView("jobs");
  const resume = job.resume_exists
    ? `<p><a href="${endpoint(jobId, "resume")}" target="_blank">Abrir currículo enviado/preparado</a>
       · ${esc(job.resume_filename || "PDF")}</p>` : "<p>Currículo ainda não disponível.</p>";
  const claims = review.claims?.length ? review.claims.map((claim, index) =>
    `<li class="claim-row"><p>${esc(claim.text)}</p>
      <small>${claim.reviewed ? "Revisado" : "Pendente de revisão"} ·
        ${claim.fact_ids?.length ? claim.fact_ids.map((id) => esc(facts[id]?.source_quote || id)).join(" · ")
          : "Sem evidência vinculada"}</small>
      <label>Fatos que sustentam esta afirmação
        <select data-claim-index="${index}" multiple size="${Math.min(6, Math.max(2, approved.length))}"
          aria-label="Evidências para afirmação ${index + 1}">
          ${approved.map((fact) => `<option value="${esc(fact.id)}"
            ${claim.fact_ids?.includes(fact.id) ? "selected" : ""}>${esc(fact.claim).slice(0, 170)}</option>`).join("")}
        </select></label></li>`).join("") : "<li>Revisão factual ainda não preparada.</li>";
  const history = related.length ? related.map((mail) =>
    `<li>${esc(mail.received_at?.slice(0, 10))} · ${esc(mail.subject)} · ${esc(mail.classification)}</li>`).join("")
    : "<li>Nenhum e-mail vinculado com segurança a esta vaga.</li>";
  $("detail-title").textContent = `${job.title} · ${job.company}`;
  $("decision-detail-content").innerHTML = `
    <section><h3>Por que foi recomendada</h3><p>${esc(job.match_reasons || "Aderência não avaliada.")}</p>
      <p>${esc(kit.summary || "Descrição indisponível.").slice(0, 1800)}</p></section>
    <section><h3>Currículo e evidências</h3>${resume}
      ${review.prepared ? `<p>${review.stale ? "O currículo mudou; atualize a revisão antes de salvar." :
        "Vincule um ou mais fatos aprovados a cada afirmação. A leitura do texto e a aprovação são suas."}</p>
        <button type="button" class="btn btn-sm" data-claims-refresh="${esc(jobId)}">Atualizar revisão</button>
        <button type="button" class="btn btn-sm" data-claims-save="${esc(jobId)}"
          ${review.stale || !approved.length ? "disabled" : ""}>Salvar revisão factual</button>` :
        "<p>Prepare o currículo desta vaga para revisar suas afirmações.</p>"}
      <ol class="claim-list">${claims}</ol></section>
    <section><h3>Histórico</h3><p>Candidatura: ${esc(statusLabel(job.status))} · Etapa: ${esc(stageLabel(job.recruitment_stage))}
      · Comprovante: ${esc(job.receipt || "não disponível")}</p><ul>${history}</ul></section>
    <section><h3>Preparação para entrevista</h3><p>${esc(kit.note)}</p>
      <h4>Experiências confirmadas relevantes</h4><ul>${kit.evidence.map((fact) =>
        `<li>${esc(fact.claim)} <small>${esc(fact.source_file)} · linha ${esc(fact.source_line)}</small></li>`
      ).join("") || "<li>Aprove fatos do currículo para montar esta seção.</li>"}</ul>
      <h4>Lacunas registradas</h4><p>${esc(kit.gaps.join(", ") || "Nenhuma lacuna registrada; confira o anúncio.")}</p>
      <h4>Perguntas para preparar</h4><ol>${kit.questions.map((question) => `<li>${esc(question)}</li>`).join("")}</ol>
    </section>`;
  $("decision-detail").hidden = false;
  $("decision-detail").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function load() {
  const [queue, jobs, facts, mail] = await Promise.all([
    request("/api/action-queue"), request("/api/jobs"), request("/api/facts"),
    request("/api/mail/overview"),
  ]);
  state.queue = queue.items;
  state.jobs = jobs.jobs;
  state.facts = facts.facts;
  state.mails = mail.messages;
  renderOverview();
  renderQueue();
  renderJobs();
}

async function decide(ids, status, edits = {}) {
  await request("/api/facts/decide", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, status, edits }) });
  state.selected.clear();
  await load();
}

$("decision-filters").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-kind]");
  if (button) {
    state.kind = button.dataset.kind;
    state.queueShown = QUEUE_PAGE;
    renderQueue();
    showView(state.kind === "fact" ? "profile" : "home");
  }
});
$("decision-overview").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-kind]");
  if (!button) return;
  if (button.dataset.kind === "email") {
    $("btn-mail").click();
    return;
  }
  state.kind = button.dataset.kind;
  state.queueShown = QUEUE_PAGE;
  renderQueue();
  showView(state.kind === "fact" ? "profile" : "home");
  $("decision-filters").scrollIntoView({ behavior: "smooth", block: "start" });
});
$("btn-more-decisions").addEventListener("click", () => {
  state.queueShown += QUEUE_PAGE;
  renderQueue();
});
$("decision-list").addEventListener("change", (event) => {
  const id = event.target.dataset.factSelect;
  if (!id) return;
  if (event.target.checked) state.selected.add(id); else state.selected.delete(id);
  renderQueue();
});
$("decision-list").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-fact]");
  if (!button) return;
  const id = button.dataset.fact;
  if (button.dataset.decision === "edit") {
    const fact = state.facts.find((item) => item.id === id);
    const edited = window.prompt("Revise a afirmação. O trecho de origem será preservado:", fact?.claim || "");
    if (edited !== null) decide([id], "approved", { [id]: edited }).catch(window.alert);
  } else {
    decide([id], button.dataset.decision).catch(window.alert);
  }
});
document.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-open-job]");
  if (button) openJob(button.dataset.openJob).catch(window.alert);
});
$("decision-detail-content").addEventListener("click", async (event) => {
  const refresh = event.target.closest("button[data-claims-refresh]");
  const save = event.target.closest("button[data-claims-save]");
  if (!refresh && !save) return;
  const jobId = (refresh || save).dataset.claimsRefresh || (refresh || save).dataset.claimsSave;
  try {
    if (refresh) {
      await request(endpoint(jobId, "claims/refresh"), { method: "POST" });
    } else {
      const mappings = [...$("decision-detail-content").querySelectorAll("select[data-claim-index]")]
        .map((select) => [...select.selectedOptions].map((option) => option.value));
      if (mappings.some((ids) => !ids.length)) {
        window.alert("Vincule pelo menos um fato aprovado a cada afirmação.");
        return;
      }
      await request(endpoint(jobId, "claims/review"), { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mappings }) });
    }
    await openJob(jobId);
  } catch (error) { window.alert(error.message); }
});
$("btn-approve-facts").addEventListener("click", () =>
  decide([...state.selected], "approved").catch(window.alert));
$("btn-reject-facts").addEventListener("click", () =>
  decide([...state.selected], "rejected").catch(window.alert));
$("btn-import-facts").addEventListener("click", async () => {
  try { await request("/api/facts/import", { method: "POST" }); await load(); }
  catch (error) { window.alert(error.message); }
});
$("decision-search").addEventListener("input", () => { state.jobShown = JOB_PAGE; renderJobs(); });
$("decision-status").addEventListener("change", () => { state.jobShown = JOB_PAGE; renderJobs(); });
$("btn-more-jobs").addEventListener("click", () => { state.jobShown += JOB_PAGE; renderJobs(); });
$("btn-detail-close").addEventListener("click", () => { $("decision-detail").hidden = true; });
$("btn-home").addEventListener("click", () => {
  state.kind = "priority";
  state.queueShown = QUEUE_PAGE;
  renderQueue();
  showView("home");
});
$("btn-jobs").addEventListener("click", () => {
  showView("jobs");
});
$("hero-explore").addEventListener("click", () => $("btn-jobs").click());
document.addEventListener("vf:mail-view", (event) => {
  showView(event.detail.open ? "mail" : "home");
});
$("btn-profile").addEventListener("click", () => {
  state.kind = "fact";
  state.queueShown = QUEUE_PAGE;
  renderQueue();
  showView("profile");
});
$("btn-advanced").addEventListener("click", () => {
  const visible = !document.body.classList.contains("advanced-mode");
  document.body.classList.toggle("advanced-mode", visible);
  $("advanced-toolbar").hidden = !visible;
  $("advanced-table").hidden = !visible;
  $("btn-advanced").setAttribute("aria-expanded", String(visible));
  $("btn-advanced").textContent = visible ? "Ocultar ferramentas" : "Ferramentas";
});
load().catch((error) => { $("decision-list").textContent = error.message; });
setInterval(() => load().catch(() => {}), 60000);
