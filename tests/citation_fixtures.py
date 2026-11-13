"""V5 synthetic response and unrelated-topic saved-paper fixtures."""
from copy import deepcopy
from analysis import citation_synthesis as v5


def response(catalog):
    mapping=v5.aliases(catalog);papers=list(mapping['papers'])[:2]
    def claim(p,role):
        available=[(a,catalog['claims'][cid]) for a,cid in mapping['claims'].items() if catalog['claims'][cid]['paper_id']==mapping['papers'][p]]
        return next((a for a,c in available if c['role']==role),next((a for a,c in available if role=='future_research' and c['role']=='gaps'),None))
    findings=[claim(p,'main_findings') for p in papers]
    future=[claim(p,'future_research') for p in papers]
    def cited(text,ids,basis):return {'text':'SYNTHETIC '+text,'claim_ids':ids,'basis':basis}
    o={'question':'SYNTHETIC compare independently measured outcomes?', 'supporting_paper_ids':papers,
       'relationship':cited('hypothesized comparison across distinct studies',findings,'hypothesis'),
       'established':cited('observed source findings',findings,'empirical_finding'),
       'unanswered':cited('authors propose further investigation',future,'author_proposal'),
       'potential_counterevidence':[cited('source measurement limitation',[claim(papers[0],'limitations')],'source_limitation')],
       'counterevidence_limitations':'SYNTHETIC literature verification was not performed.','methodology':'SYNTHETIC controlled comparison.',
       'data_requirements':'SYNTHETIC cases; access unverified.','feasibility':'unknown','feasibility_reason':'SYNTHETIC recruitment unverified.',
       'uncertainty':'SYNTHETIC academic interpretation not reviewed.','verification_searches':['SYNTHETIC answering studies']}
    values=[{**deepcopy(o),'question':f'SYNTHETIC V5 question {i}: compare outcomes?'} for i in range(3)]
    return {'semantic_relationships':[{'kind':'connection','explanation':cited('hypothesis across studies',findings,'hypothesis'),
        'comparability':'different_context','uncertainty':'SYNTHETIC different populations.','supporting_paper_ids':papers}],
        'opportunities':values,'limitations':['SYNTHETIC source scope only.']}


def soil_service(root,count=5):
    from pathlib import Path
    from processing.records import ProcessingStore
    from discovery.models import Paper
    from processing.acquisition import Acquirer
    from extraction.reader import Extractor
    from analysis.paper import PaperAnalyzer
    from research.demo import synthetic_pdf,FixturePaperTransport
    from api.service import ResearchService
    root=Path(root);store=ProcessingStore(root/'data/discovery.sqlite3',root/'data')
    for i in range(count):
        paper=Paper(f'SYNTHETIC soil moisture sensor study {i}',2025,['Synthetic author'],publication_status=['synthetic_fixture'])
        sentences=['Soil moisture sensors detected a laboratory response.','Field sampling was limited.','Future research should test independent soil plots.']
        path=root/f'input-{i}.pdf';path.write_bytes(synthetic_pdf('SYNTHETIC SOFTWARE TEST. '+' '.join(sentences)))
        acquired=Acquirer(store).import_pdf(paper,path);extracted=Extractor(store,engine='pypdf').extract(paper,acquired)
        def claim(text):return {'text':text,'evidence':[{'quote':text,'page_number':1}]}
        value={'research_objective':claim(sentences[0]),'main_findings':[claim(sentences[0])],'limitations':[claim(sentences[1])],
            'future_research':[claim(sentences[2])],'gaps':[{'question':'How do soil moisture sensors generalize to independent plots?','kind':'explicit','reason_unanswered':'Only laboratory sampling was used.','evidence':[{'quote':sentences[2],'page_number':1}]}]}
        a=PaperAnalyzer(store,FixturePaperTransport([value]),'synthetic-key','gemini-synthetic-fixture').analyze(paper,extracted,approved=True,free_tier_confirmed=True,submission_authorized=True)
        assert a['status']=='analyzed'
    return ResearchService(store.data_dir,root/'reports',synthetic=True,label='Synthetic browser fixture',project_root=root)
