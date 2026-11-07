"""Standalone local review form and technical report. No server or network access."""

import json
from pathlib import Path

from .html import h, paper_links


CSS = """body{font:16px/1.6 system-ui,sans-serif;color:#183047;background:#f5f7f9;margin:0}main{max-width:1100px;margin:auto;padding:30px}h1{line-height:1.2}h2{margin-top:2em}.notice{background:#fff2d4;border-left:5px solid #b58b37;padding:16px}article,.panel{background:white;border:1px solid #cfd9e1;padding:20px;margin:18px 0}blockquote{border-left:3px solid #a27b36;margin:16px 0;padding:8px 18px;background:#faf9f6}small,.muted{color:#526474}label{display:block;margin:10px 0}textarea,input[type=text],select{font:inherit;max-width:100%;width:100%;padding:8px;border:1px solid #8799a8}textarea{min-height:90px}button{font:inherit;padding:9px 15px;background:#234e6d;color:white;border:0;cursor:pointer;margin:6px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf2f6;padding:12px}summary{cursor:pointer;font-weight:600}nav{display:flex;gap:18px;flex-wrap:wrap}.tag{font-size:.85em;color:#73531d}.actions{position:sticky;bottom:0;background:#e9eef2;padding:12px;border:1px solid #aab8c3}a{color:#185b83}.error{color:#9e2525}table{border-collapse:collapse;width:100%}td,th{padding:9px;text-align:left;border:1px solid #cfd9e1;vertical-align:top}@media print{.actions,button{display:none}}"""


def _header(bundle):
    segments = bundle.get("original_segments", [])
    requested = sorted({s["requested_model"] for s in segments})
    reported = sorted({m for s in segments for m in s["provider_reported_models"]})
    if bundle.get('provenance',{}).get('kind')=='audited_gemini_recovery':
        requested=[bundle['requested_model']];reported=bundle['provider_reported_models']
    original_status = bundle.get("original_ai_analysis_status", "not recorded")
    return f'''<header><p class="tag">LOCAL RESEARCH REVIEW · no provider calls</p><h1>{h(bundle["paper"]["title"])}</h1>
<p>{h(", ".join(bundle["paper"].get("authors", [])))} · {h(bundle["paper"].get("year"))} · {paper_links(bundle["paper"])}</p>
<p>Publication status (source metadata): {h(bundle["paper"].get("publication_status", ["unknown"]))}. Local PDF path within the data directory: <code>{h(bundle.get("pdf_path"))}</code></p>
<p class="notice">Original AI analysis status: {h(original_status)}. Saved segment interpretations remain provisional until a researcher explicitly reviews and approves them. Located quotations do not establish semantic truth or novelty.</p>
<p>Saved segments: {h(bundle.get("saved_segments", 0))}/{h(bundle.get("expected_segments", "unknown"))}. PDF hash: <code>{h(bundle["content_hash"])}</code></p>
<p>Requested model(s): {h(", ".join(requested) or "not recorded")}. Provider-reported model(s): {h(", ".join(reported) or "not recorded")}. These are separate identities.</p>
<p>Extraction: {h(bundle.get("extraction_version"))} · {h(bundle.get("extraction_status"))}. Layout-review pages: {h(bundle.get("extraction_quality", {}).get("layout_review_pages", []))}</p>
<p>Limitations: {h(bundle.get("warnings", []) + bundle.get("extraction_warnings", []))}</p></header>'''


def _originals(bundle):
    rows = []
    if bundle.get('provenance',{}).get('kind')=='audited_gemini_recovery':
        rows.append('<details><summary>Original rejected structured response and offline recovery lineage</summary><p>No successful native v6 checkpoint was fabricated.</p><pre>'+
            h(json.dumps({'original_selection_response':bundle['original_rejected_selection'],
                'recovery_provenance':bundle['provenance'],'resolution_audit':bundle['resolution_audit']},ensure_ascii=False,indent=2))+'</pre></details>')
    for segment in bundle.get("original_segments", []):
        number = segment["segment_number"]
        rows.append(f'<details><summary>Original segment {number} — unchanged model output</summary><p>Checkpoint {h(segment["checkpoint_key"])} · {h(segment["checkpoint_version"])}</p><pre>{h(json.dumps(segment["original_response"], ensure_ascii=False, indent=2))}</pre></details>')
    pages = "".join(f'<details id="page-{bundle["paper_id"]}-{p["page_number"]}"><summary>Extracted physical PDF page {p["page_number"]}</summary><p>Printed label: {h(p.get("printed_label"))}. {h(p.get("warnings", []))}</p><pre>{h(p["text"])}</pre></details>' for p in bundle.get("evidence_pages", []))
    return '<section id="originals"><h2>Original source records and pages</h2>' + "".join(rows) + pages + '</section>'


def _page(title, content, *, script=""):
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; object-src 'none'">
<title>{h(title)}</title><style>{CSS}</style></head><body><main>{content}</main>{script}</body></html>'''


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return path


def segment_report_content(bundle, revision=None):
    review_items = revision.get("items", []) if revision else []
    cards = []
    for claim in bundle["claims"]:
        related = [i for i in review_items if claim["claim_id"] in i["source_claim_ids"]]
        selected = [i for i in related if i["decision"] == "select"]
        item = selected[-1] if selected else related[-1] if related else None
        value = item["proposed"] if item else claim["original"]
        validated = item["validated"] if item else claim["validated"]
        status = "Researcher approved" if revision and revision.get("approved") and item and item["decision"] == "select" and item["approved"] else "Provisional — not researcher approved"
        if item and item["decision"] == "reject":
            status = "Rejected by researcher; retained for audit" if revision.get("approved") else "Marked for rejection in draft; not finalized"
        passages = "".join(f'<blockquote>{h(e["quote"])}<footer>Physical PDF page {h(e["page_number"])} · {h(e["validation_status"])} · <a href="#page-{bundle["paper_id"]}-{e["page_number"]}">Inspect extracted page</a></footer></blockquote>' for e in validated["evidence"])
        cards.append(f'''<article><div class="tag">{h(claim["role"])} · Source segment(s) {h(claim["source_segments"])}</div><h3>{h(value.get("question", value.get("text")))}</h3>
<p><b>{h(status)}</b>. Attribution: {h(value.get("kind", "source claim"))}</p><p>{h(value.get("reason_unanswered", ""))}</p>{passages or '<p>No located supporting passage.</p>'}
<p class="muted">{h(validated.get("warnings", []))}</p><p>Review notes: {h(item.get("comment", "") if item else "Not reviewed")}</p>
<p>Reviewed/consolidated source IDs: {h(item.get("source_claim_ids", []) if item else [claim["claim_id"]])}</p>
<details><summary>Original wording, preserved separately</summary><pre>{h(json.dumps(claim["original"], ensure_ascii=False, indent=2))}</pre><p>Checkpoint keys: {h(claim["checkpoint_keys"])}</p></details></article>''')
    reviewed = bool(revision and revision.get("approved"))
    title=("Researcher-reviewed segment results" if reviewed else "Provisional recovered individual-paper analysis" if bundle.get('provenance',{}).get('kind')=='audited_gemini_recovery' else "Provisional segment-derived research findings")
    content = _header(bundle) + f'<h2>{title}</h2><p>Researcher review: {h(revision.get("reviewer") if revision else "None recorded")}. Approval timestamp: {h(revision.get("created_at") if reviewed else "Not approved")}. This is not automatically completed AI full-paper consolidation.</p>'
    content += f'<p>Recovered question formulations: {sum(c["role"] == "gaps" for c in bundle["claims"])}. No cross-paper relationship or literature verification is inferred from this single-paper review.</p>'
    if revision:
        count = sum(i["role"] == "gaps" and i["decision"] == "select" for i in review_items)
        content += f'<p>{"Approved" if reviewed else "Draft selected"} consolidated questions: {count}. A merged question is displayed against each original source card below for attribution; those cards do not count as additional reviewed questions.</p>'
    content += '<h2>Duplicate hints</h2><pre>' + h(json.dumps(bundle.get("duplicate_hints", []), indent=2)) + '</pre>'
    content += "".join(cards) or '<p>No saved segment claims exist for this paper. No findings were manufactured.</p>'
    content += _originals(bundle)
    return content


def render_segment_report(bundle, path, revision=None):
    return _write(path, _page("Offline paper technical review", segment_report_content(bundle, revision)))


def render_combined_segment_report(bundles, path, revisions):
    content = '<h1>Real-paper segment review: technical report</h1><p class="notice">Provisional source-backed claims and explicit researcher decisions are shown separately. No automated full-paper consolidation or cross-paper relationship is implied.</p>'
    content += "".join('<section>' + segment_report_content(b, revisions.get(b["paper_id"])) + '</section>' for b in bundles)
    return _write(path, _page("Real-paper segment review technical report", content))


def render_review_interface(bundle, document, path):
    if not bundle.get("review_source_id"):
        return render_segment_report(bundle, path)
    payload = json.dumps({"bundle": bundle, "document": document}, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    content = _header(bundle) + '''<nav><a href="#review">Review claims</a><a href="#originals">Original outputs / source pages</a></nav>
<section class="panel"><h2>Review instructions</h2><ol><li>Inspect the PDF identity and original passages. All choices start pending.</li><li>Select, reject or edit claims. Explain edits/rejections. To consolidate questions, select same-role source IDs, edit the wording and evidence, and deselect the redundant card.</li><li>Explicitly approve each selected interpretation after checking attribution. Select one objective and at most three questions.</li><li>Download a draft or approval request. Nothing is written to the database until the CLI imports it; final approval additionally requires --approve-review.</li></ol>
<label>Your reviewer name (self-identified)<input id="reviewer" type="text" maxlength="200"></label>
<label><input id="identity" type="checkbox"> I checked the original PDF identity/version.</label>
<label><input id="attribution" type="checkbox"> I checked selected evidence, context and explicit/inferred attribution.</label>
<label><input id="novelty" type="checkbox"> I understand literature verification remains pending.</label>
<label>Load a previously saved review JSON<input id="load" type="file" accept=".json"></label>
<label>Show<select id="filter"><option value="all">All claims</option><option value="gaps">Questions only</option><option value="research_objective">Objectives only</option><option value="main_findings">Findings only</option><option value="limitations">Limitations only</option><option value="future_research">Future research only</option></select></label>
<p id="message" role="status"></p></section><section id="review"></section>
<div class="actions"><button id="draft">Download draft JSON</button><button id="approval">Download explicit approval request</button><p class="muted">No server, uploads, external resources or API requests. Save edits before closing this file.</p></div>'''
    content += '<h2>Possible wording overlap</h2><pre>' + h(json.dumps(bundle["duplicate_hints"], indent=2)) + '</pre>' + _originals(bundle)
    script = '<script type="application/json" id="review-data">' + payload + '</script><script>' + JS + '</script>'
    return _write(path, _page("Review saved paper segments", content, script=script))


JS = r'''
const state=JSON.parse(document.getElementById('review-data').textContent), bundle=state.bundle;
let review=state.document, editors=[];
const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
const msg=text=>{document.getElementById('message').textContent=text;};
function input(parent,label,value,multiline=false){const wrap=el('label',label), node=el(multiline?'textarea':'input');if(!multiline)node.type='text';node.value=value||'';wrap.append(node);parent.append(wrap);return node;}
function select(parent,label,values,current,multiple=false){const wrap=el('label',label),node=el('select');node.multiple=multiple;if(multiple)node.size=Math.min(6,values.length);for(const [value,title] of values){const option=el('option',title);option.value=value;option.selected=multiple?current.includes(value):current===value;node.append(option);}wrap.append(node);parent.append(wrap);return node;}
function gather(){for(const e of editors){const item=review.items[e.index];item.decision=e.decision.value;item.approved=e.approved.checked;item.comment=e.comment.value;item.source_claim_ids=Array.from(e.sources.selectedOptions).map(o=>o.value);const p=item.proposed;if(item.role==='gaps'){p.question=e.text.value;p.kind=e.kind.value;p.reason_unanswered=e.reason.value;}else p.text=e.text.value;p.evidence=JSON.parse(e.evidence.value);}review.reviewer=document.getElementById('reviewer').value;review.attestations={checked_pdf_identity:document.getElementById('identity').checked,checked_evidence_and_attribution:document.getElementById('attribution').checked,understood_literature_verification_pending:document.getElementById('novelty').checked};}
function render(){const area=document.getElementById('review');area.replaceChildren();editors=[];document.getElementById('reviewer').value=review.reviewer||'';const a=review.attestations||{};document.getElementById('identity').checked=a.checked_pdf_identity===true;document.getElementById('attribution').checked=a.checked_evidence_and_attribution===true;document.getElementById('novelty').checked=a.understood_literature_verification_pending===true;
review.items.forEach((item,index)=>{const source=bundle.claims.find(c=>c.claim_id===item.source_claim_ids[0]);if(!source)return;const card=el('article');card.dataset.role=item.role;card.append(el('h3',item.role+' · source segments '+source.source_segments.join(', ')));card.append(el('p','Provisional model output. '+source.validated.warnings.join(' ')));const original=el('details');original.append(el('summary','Original claim and checked evidence'));original.append(el('pre',JSON.stringify(source.original,null,2)));card.append(original);
const sources=select(card,'Source claims for this edited/consolidated item (Ctrl/Cmd selects multiple)',bundle.claims.filter(c=>c.role===item.role).map(c=>[c.claim_id,c.claim_id.slice(-7)+' · '+(c.original.question||c.original.text)]),item.source_claim_ids,true);
const decision=select(card,'Decision',[['pending','Pending'],['select','Select'],['reject','Reject']],item.decision);const text=input(card,item.role==='gaps'?'Question':'Claim',item.proposed.question||item.proposed.text,true);let kind,reason;if(item.role==='gaps'){kind=select(card,'Attribution',[['explicit','Explicit author-stated'],['inferred','Researcher/AI inference']],item.proposed.kind);reason=input(card,'Why unresolved in this paper',item.proposed.reason_unanswered,true);}
const evidence=input(card,'Evidence JSON: exact quote and physical page_number',JSON.stringify(item.proposed.evidence,null,2),true);const use=el('button','Use original evidence from chosen source claims');use.type='button';use.onclick=()=>{const ids=Array.from(sources.selectedOptions).map(o=>o.value),passages=[];for(const c of bundle.claims.filter(c=>ids.includes(c.claim_id)))for(const p of c.original.evidence)if(!passages.some(x=>x.page_number===p.page_number&&x.quote===p.quote))passages.push(p);evidence.value=JSON.stringify(passages,null,2);msg('Original passages copied. More than three require explicit researcher selection; none were silently dropped.');};card.append(use);
const comment=input(card,'Reason for edits, merging or rejection',item.comment,true), label=el('label'),approved=el('input');approved.type='checkbox';approved.checked=item.approved===true;for(const node of [text,kind,reason,evidence,sources].filter(Boolean))node.addEventListener('input',()=>approved.checked=false);use.addEventListener('click',()=>approved.checked=false);label.append(approved,document.createTextNode(' I explicitly approve this selected interpretation after checking its source context.'));card.append(label);area.append(card);editors.push({index,sources,decision,text,kind,reason,evidence,comment,approved});});filter();}
function filter(){const role=document.getElementById('filter').value;for(const card of document.querySelectorAll('#review article'))card.hidden=role!=='all'&&card.dataset.role!==role;}
function save(finalize){try{gather();review.finalize=finalize;if(finalize){const selected=review.items.filter(i=>i.decision==='select');if(!review.reviewer.trim()||!Object.values(review.attestations).every(v=>v===true)||selected.some(i=>!i.approved)||selected.filter(i=>i.role==='research_objective').length!==1||selected.filter(i=>i.role==='gaps').length>3)throw Error('Approval requires your name, all attestations, per-claim approval, one objective and at most three questions.');}const blob=new Blob([JSON.stringify(review,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download='segment-review-'+bundle.paper_id+(finalize?'-approval-request.json':'-draft.json');a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);msg('Downloaded locally. Import with the CLI; database review status has not changed.');}catch(error){msg(error.message);}}
document.getElementById('draft').onclick=()=>save(false);document.getElementById('approval').onclick=()=>save(true);document.getElementById('filter').onchange=filter;document.getElementById('load').onchange=async event=>{try{const value=JSON.parse(await event.target.files[0].text());if(value.review_source_id!==bundle.review_source_id||!Array.isArray(value.items))throw Error('This review JSON is for a different source bundle.');review=value;render();msg('Loaded local edits. Nothing was approved or uploaded.');}catch(error){msg(error.message);}};render();
'''
