"""Bounded daily search/application run with receipts and resumable progress."""
from __future__ import annotations

import argparse
import json
import math
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from agent.browser.job_page import already_applied, no_longer_accepting
from agent.browser.search import (scrape_search, fetch_description, _job_id_from_url,
                                  matches_required_city, is_remote_location)
from agent.browser.session import open_session
from agent.config import load_settings, SubmitMode
from agent.db import Database
from agent.llm.provider import LLMClient
from agent.pipeline.apply import run_apply
from agent.pipeline.match import score_jobs
from agent.pipeline.resume_preparation import prepare_drafts
from agent.runlock import run_lock
from agent.sheet import export

def target_title(title: str) -> bool:
    text = ''.join(c for c in unicodedata.normalize('NFKD', title.casefold())
                   if not unicodedata.combining(c))
    seniority = bool(re.search(r'\b(?:gerente|coordenador|coordenadora|manager|coordinator)\b', text))
    area = bool(re.search(
        r'\b(?:ti|it|tech|tecnologia|technology|infraestrutura|infrastructure|sistemas|systems|'
        r'informatica|software|seguranca|security)\b', text))
    sales = bool(re.search(r'vendas|comercial|sales|pre-vendas', text))
    return seniority and area and not sales


def related_jobs(page, required_city):
    links=page.locator('main a[href]').evaluate_all('''es=>es.map(e=>({text:e.innerText,href:e.href}))
        .filter(e=>e.href.includes('/jobs/view/') || e.href.includes('currentJobId='))''')
    jobs=[]
    for link in links:
        lines=[line.strip() for line in link['text'].splitlines() if line.strip()]
        if len(lines)<3 or not target_title(lines[0]):
            continue
        location=next((line for line in lines[2:5] if matches_required_city(line,required_city)),None)
        if not location or is_remote_location(location):
            continue
        jid=_job_id_from_url(link['href'])
        if not jid.isdigit():
            continue
        jobs.append({'job_id':jid,'title':lines[0],'company':lines[1],'location':location,
                     'source':'search','url':'https://www.linkedin.com/jobs/view/'+jid+'/'})
    return jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', type=int, default=20)
    parser.add_argument('--max-candidates', type=int, default=100)
    parser.add_argument('--phase', choices=['all', 'discover', 'apply'], default='all')
    parser.add_argument('--related-only', action='store_true')
    args = parser.parse_args()
    settings = load_settings().override(submit_mode=SubmitMode.easy_only, dry_run=False,
                                       headless=True, max_applies_per_run=1)
    settings.search.experience_levels = []
    db = Database(settings.db_file)
    today = datetime.now(ZoneInfo('America/Sao_Paulo')).date().isoformat()
    folder = settings.output_path / 'runs' / today
    folder.mkdir(parents=True, exist_ok=True)
    progress_path = folder / 'progress.json'
    state = {'date':today,'target':args.target,'phase':'starting','found':0,
             'new_confirmed':[],'already_applied':[],'pending':[],'errors':[]}
    if progress_path.exists():
        old = json.loads(progress_path.read_text(encoding='utf-8'))
        for key in ('new_confirmed','already_applied','pending'):
            state[key] = old.get(key, [])

    def report(message):
        state['message'] = message
        state['updated_at'] = datetime.now(ZoneInfo('America/Sao_Paulo')).isoformat()
        progress_path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
        print(message, flush=True)

    with run_lock(settings.db_file.parent / 'run.lock'):
        candidates = {}
        if args.phase != 'apply':
            state['phase'] = 'discover'
            with open_session(settings) as session:
                if not session.ensure_login(interactive=False):
                    raise RuntimeError('LinkedIn login required. Run login with phone approval.')
                if args.related_only:
                    candidates={j.job_id:j.as_row() for j in db.all_jobs() if target_title(j.title)}
                search_count = len(settings.search.titles) * len(settings.search.locations)
                per_search = max(3, math.ceil(args.max_candidates / max(1, search_count)))
                search_settings = settings.model_copy(update={
                    'search': settings.search.model_copy(update={
                        'max_jobs_per_search': min(settings.search.max_jobs_per_search,
                                                   per_search)})})
                for title in ([] if args.related_only else settings.search.titles):
                    for location in settings.search.locations:
                        report(f'Searching: {title} in {location}')
                        jobs = scrape_search(session, search_settings, title, location)
                        matching = [j for j in jobs if target_title(j.get('title',''))]
                        for row in matching:
                            candidates[row['job_id']] = row
                        db.upsert_discovered(matching)
                        state['found'] = len(candidates)
                        report(f'{title}/{location}: {len(matching)} matching, '
                               f'{len(candidates)} unique so far')
                queue=list(candidates.values())
                read=0
                while read < len(queue) and read < args.max_candidates:
                    row=queue[read]
                    read+=1
                    with db.session() as connection:
                        old = db.get(connection,row['job_id'])
                        terminal = old.status in ('applied','closed','skipped') if old else False
                    if terminal and not args.related_only:
                        continue
                    report('Reading: '+row['title']+' @ '+row['company'])
                    try:
                        fetch_description(session,settings,row)
                        if args.related_only and len(candidates)<args.max_candidates:
                            for related in related_jobs(session.page,settings.search.required_city):
                                if related['job_id'] not in candidates:
                                    candidates[related['job_id']]=related
                                    queue.append(related)
                                    db.upsert_discovered([related])
                            state['found']=len(candidates)
                        if already_applied(session.page):
                            db.record_previous_submission(
                                row['job_id'], evidence='LinkedIn job page shows prior application.')
                            if row['job_id'] not in state['already_applied']:
                                state['already_applied'].append(row['job_id'])
                            continue
                        if no_longer_accepting(session.page):
                            db.update(row['job_id'],status='closed',notes='Posting closed.')
                            continue
                        db.update(row['job_id'],description=row.get('description',''),
                                  apply_type=row.get('apply_type','unknown'),match_score=None,
                                  approved=False)
                    except Exception as exc:
                        report('Read failed: '+str(exc)[:160])
            state['phase'] = 'score'
            eligible = [j for j in db.all_jobs() if j.job_id in candidates
                        and j.status not in ('applied','closed','skipped') and j.description]
            llm = LLMClient(settings)
            for i, job in enumerate(eligible):
                if job.match_score is not None and job.description:
                    continue
                report(f'Scoring {i+1}/{len(eligible)}: {job.title} @ {job.company}')
                score_jobs(settings,db,llm,job_ids=[job.job_id])
            if settings.require_job_resume_version:
                drafted = prepare_drafts(settings, db)
                report(f'LaTeX drafts prepared: {drafted["prepared"]}; '
                       f'awaiting review/publication before send.')
            export(db,settings.sheet_file)
        if args.phase != 'discover':
            state['phase'] = 'apply'
            attempted = {item['job_id'] for item in state['pending']}
            eligible = [j for j in db.all_jobs() if j.status not in
                        ('applied','already_applied','closed','skipped')
                        and j.description and (j.match_score or 0)>=settings.match_threshold
                        and j.approved and target_title(j.title) and j.job_id not in attempted]
            eligible.sort(key=lambda j: (j.created_at, j.match_score or 0), reverse=True)
            if settings.require_job_resume_version:
                waiting_resume = [j for j in eligible if not j.resume_version_id]
                eligible = [j for j in eligible if j.resume_version_id]
                report(f'Awaiting published LaTeX resume: {len(waiting_resume)}')
            report(f'Eligible for application: {len(eligible)}')
            with open_session(settings) as session:
                if not session.ensure_login(interactive=False):
                    raise RuntimeError('LinkedIn session expired.')
                for job in eligible:
                    if len(state['new_confirmed']) >= args.target:
                        break
                    report(f'Applying ({len(state["new_confirmed"])}/{args.target}): '
                           +job.title+' @ '+job.company)
                    try:
                        # The user may supply missing facts while discovery is running.
                        settings.intake=load_settings().intake
                        run_apply(session,settings,db,LLMClient(settings),
                                  job_ids=[job.job_id],skip_generate=True,progress=report)
                        with db.session() as connection:
                            result = db.get(connection,job.job_id)
                            item={'job_id':result.job_id,'title':result.title,'company':result.company,
                                  'url':result.url,'notes':result.notes,'needs_input':result.needs_input,
                                  'resume_path':result.resume_path}
                            if (result.status == 'applied'
                                    and result.submission_kind == 'new_verified'
                                    and result.receipt):
                                state['new_confirmed'].append(item)
                            elif result.status in ('applied', 'already_applied'):
                                state['already_applied'].append(job.job_id)
                            else:
                                state['pending'].append(item)
                        export(db,settings.sheet_file)
                        report(f'Confirmed today: {len(state["new_confirmed"])}/{args.target}')
                    except Exception as exc:
                        state['errors'].append({'job_id':job.job_id,'error':str(exc)[:200]})
                        report('Application error: '+str(exc)[:160])
        state['phase']='finished'
        report(f'Run finished: {len(state["new_confirmed"])}/{args.target} new confirmed applications.')


if __name__=='__main__':
    main()
