const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const safeLink = (url) => /^https:\/\//i.test(url || "") ? url : "";
const endpoint = (id, suffix) => `/api/jobs/${encodeURIComponent(id)}/${suffix}`;
const statusLabel = (status) => ({ discovered: "Descoberta", scored: "Triada",
  generated: "Currículo preparado", approved: "Aprovada", human_review: "Revisão necessária",
  applied: "Enviada", skipped: "Descartada", failed: "Falha" }[status] || status || "sem registro");

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Não foi possível concluir a ação.");
  return data;
}

const state = { queue: [], jobs: [], facts: [], mails: [], kind: "all", selected: new Set(), openJobId: null };

function renderQueue() {
  const items = state.queue.filter((item) => state.kind === "all" || item.kind === state.kind);
  $("decision-list").innerHTML = items.map((item) => {
    const label = { email: "E-mail", application: "Candidatura", fact: "Fato do currículo" }[item.kind];
    const source = item.kind === "fact"
      ? `<small>Fonte: ${esc(item.source_file)} · linha ${esc(item.source_line)}</small>`
      : `<small>${esc(item.company || "")} ${item.match_confidence ? `· vínculo ${esc(item.match_confidence)}` : ""}</small>`;
    const actions = item.kind === "fact"
      ? `<label><input type="checkbox" data-fact-select="${esc(item.fact_id)}" ${state.selected.has(item.fact_id) ? "checked" : ""} /> Selecionar</label>
         <button type="button" data-fact="${esc(item.fact_id)}" data-decision="approved">Aprovar</button>
         <button type="button" data-fact="${esc(item.fact_id)}" data-decision="edit">Editar</button>
         <button type="button" data-fact="${esc(item.fact_id)}" data-decision="rejected">Rejeitar</button>`
      : `${item.job_id ? `<button type="button" data-open-job="${esc(item.job_id)}">Ver vaga</button>` : ""}
         ${safeLink(item.url) ? `<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">Abrir origem</a>` : ""}`;
    return `<article class="decision-card"><span class="decision-kind">${label}</span>
      <strong>${esc(item.title)}</strong>${source}
      ${item.kind === "fact" ? `<p>Trecho original: ${esc(item.source_quote || "").slice(0, 450)}</p>` :
        item.detail ? `<p>${esc(item.detail).slice(0, 450)}</p>` : ""}
      <div class="decision-card-actions">${actions}</div></article>`;
  }).join("") || '<p class="decision-empty">Nenhuma ação neste filtro.</p>';
  $("btn-approve-facts").disabled = !state.selected.size;
  $("btn-reject-facts").disabled = !state.selected.size;
  document.querySelectorAll("#decision-filters button").forEach((button) =>
    button.setAttribute("aria-pressed", String(button.dataset.kind === state.kind)));
}

function renderJobs() {
  const query = ($("decision-search").value || "").toLocaleLowerCase();
  const jobs = state.jobs.filter((job) => `${job.title} ${job.company}`.toLocaleLowerCase().includes(query))
    .sort((a, b) => (b.last_seen || "").localeCompare(a.last_seen || ""));
  $("decision-jobs-list").innerHTML = jobs.slice(0, 100).map((job) =>
    `<button type="button" class="decision-job" data-open-job="${esc(job.job_id)}">
       <strong>${esc(job.title)}</strong><span>${esc(job.company)} · ${esc(job.location)}</span>
       <small>Candidatura: ${esc(statusLabel(job.status))} · Processo: ${esc(job.recruitment_stage || "sem etapa registrada")}</small>
       <small>${esc(job.match_reasons || "Aderência ainda não avaliada").slice(0, 180)}</small>
     </button>`).join("") || '<p class="decision-empty">Nenhuma vaga encontrada.</p>';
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
    <section><h3>Histórico</h3><p>Candidatura: ${esc(statusLabel(job.status))} · Etapa: ${esc(job.recruitment_stage || "não registrada")}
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
  $("decision-title").textContent = `O que precisa da sua atenção? (${queue.total})`;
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
  if (button) { state.kind = button.dataset.kind; renderQueue(); }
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
$("decision-search").addEventListener("input", renderJobs);
$("btn-detail-close").addEventListener("click", () => { $("decision-detail").hidden = true; });
$("btn-advanced").addEventListener("click", () => {
  const visible = $("advanced-toolbar").hidden;
  $("advanced-toolbar").hidden = !visible;
  $("advanced-table").hidden = !visible;
  $("btn-advanced").setAttribute("aria-expanded", String(visible));
});
load().catch((error) => { $("decision-list").textContent = error.message; });
setInterval(() => load().catch(() => {}), 60000);
