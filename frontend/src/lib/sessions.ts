import type { Paper } from '../types';
export interface ResearchSpecs { topic: string; keywords: string; year_from: number; year_to: number; question_count: number; paper_ids: string[]; paper_mode: 'saved' | 'discover' }
export interface SavedSession { session_id: string; title: string; prompt: string; specifications: ResearchSpecs; notes: string; status: string; message: string; revision: number; created_at: string; updated_at: string }
export interface SessionIndex { sessions: SavedSession[]; defaults: ResearchSpecs; default_prompt: string; import_warning: string | null }
export interface CitedStatement { text: string; claim_ids: string[] }
export interface SessionQuestion {
  opportunity_id: string; question: string; relationship: CitedStatement; established: CitedStatement; unanswered: CitedStatement;
  methodology: string; data_requirements: string; feasibility: string; feasibility_reason: string; uncertainty: string; counterevidence_limitations: string;
  potential_counterevidence: CitedStatement[]; verification_searches: string[];
  papers: (Paper & { paper_id: string; pdf_available: boolean; relevant_claims: { text?: string; question?: string }[] })[];
  evidence: { evidence_id: string; paper_id: string; page_number: number; quote: string }[];
  verification_leads: { title: string; url: string; year: number; publication: string; relevance: string; status: string }[];
}
export interface SessionDetail extends SavedSession { questions: SessionQuestion[]; provenance?: { label: string; origin: string; derived_id: string; original_input_key: string; correction_count: number } }
