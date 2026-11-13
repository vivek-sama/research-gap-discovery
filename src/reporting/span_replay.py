"""Static, escaped offline preview. Replays never become trusted research reports."""
from .html import h
from analysis.span_resolution import POLICY,STATUS
from processing.records import ProcessingError


def preview_html(preview,*,pdf_href):
    if (preview.get('version')!=POLICY or preview.get('status')!=STATUS
            or preview.get('trusted') is not False or preview.get('researcher_approved') is not False):
        raise ProcessingError('Only an explicitly untrusted replay preview can be rendered here.')
    sections=[]
    for role,title in (('research_objective','Research objective'),('main_findings','Main findings'),
            ('limitations','Limitations'),('future_research','Future research'),('gaps','Candidate gaps')):
        values=[preview['analysis'][role]] if role=='research_objective' else preview['analysis'][role]
        cards=[]
        for i,claim in enumerate(values):
            evidence=''.join(f'<blockquote><p style="white-space:pre-wrap">{h(e["quote"])}</p>'
                f'<a href="{h(pdf_href)}#page={e["page_number"]}">Physical PDF page {e["page_number"]}</a></blockquote>' for e in claim['evidence'])
            detail=(f'<p>Model attribution: {h(claim["kind"])}; researcher confirmation pending.</p><p>{h(claim["reason_unanswered"])}</p>' if role=='gaps' else '')
            cards.append(f'<article id="{role}-{i}"><h3>{h(claim.get("text",claim.get("question")))}</h3>{detail}'
                '<p>Authentic source location; substantive support not independently verified.</p>'+evidence+
                '<p>'+h('; '.join(claim['warnings']))+'</p></article>')
        sections.append(f'<section><h2>{title}</h2>{"".join(cards) or "<p>No items returned.</p>"}</section>')
    audit=''.join(f'<li>{h(c["path"])}: <code>{h(c["submitted_id"])}</code> → <code>{h(c["canonical_id"])}</code></li>'
        for c in preview['resolution_audit']['canonicalizations'])
    return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+\
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'">'+\
        '<title>Offline evidence replay — untrusted preview</title><style>body{max-width:950px;margin:40px auto;padding:0 20px;color:#20242a;font:16px/1.6 system-ui}h1,h2,h3{font-family:Georgia,serif}article{border:1px solid #ddd;padding:20px;margin:18px 0}blockquote{border-left:3px solid #813f4c;padding-left:18px;margin-left:0}.notice{background:#f8eff1;padding:20px}code{overflow-wrap:anywhere}</style></head><body>'+\
        f'<h1>{h(preview["paper"]["title"])}</h1><p class="notice">OFFLINE REPLAY PREVIEW — NOT A TRUSTED ANALYSIS. '+\
        'Original interpretations are unchanged. Researcher approval and literature verification remain pending. '+\
        'Located text does not establish substantive support or novelty.</p>'+\
        f'<p>Source DOI: {h(preview["paper"].get("doi"))} · Policy: {POLICY} · Original capture: {h(preview["capture_artifact_id"])}</p>'+\
        '<h2>Audited identifier canonicalization</h2><ul>'+audit+'</ul>'+''.join(sections)+'</body></html>'
