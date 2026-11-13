import type { Paper } from '../types';
export interface ResearchSpecs { topic: string; keywords: string; year_from: number; year_to: number; question_count: number; paper_ids: string[]; paper_mode: 'saved' | 'discover' }
export interface SavedSession { session_id: string; title: string; prompt: string; specifications: ResearchSpecs; notes: string; status: string; message: string; revision: number; created_at: string; updated_at: string }
export interface SessionIndex { sessions: SavedSession[]; defaults: ResearchSpecs; default_prompt: string; import_warning: string | null }
export interface CitedStatement { text: string; claim_ids: string[]; basis?: string }
export interface SessionQuestion {
  local_citation_status?: string; semantic_review?: string;
  opportunity_id: string; question: string; relationship: CitedStatement; established: CitedStatement; unanswered: CitedStatement;
  methodology: string; data_requirements: string; feasibility: string; feasibility_reason: string; uncertainty: string; counterevidence_limitations: string;
  potential_counterevidence: CitedStatement[]; verification_searches: string[];
  papers: (Paper & { paper_id: string; pdf_available: boolean; relevant_claims: { text?: string; question?: string }[] })[];
  evidence: { evidence_id: string; paper_id: string; page_number: number; quote: string }[];
  verification_leads: { title: string; url: string; year: number; publication: string; relevance: string; status: string }[];
}
export interface ExecutionPreview {
  execution_id: string; request_key: string | null; state: string; stage: string; stages: { stage: string; at: string }[];
  inventory: { paper_id: string; title: string; status: string; extraction_status?: string; external_draft?: boolean; reason?: string }[];
  provider: string; model: string; expected_requests: number; maximum_permitted_requests: number;
  remaining_permitted_requests?: number;
  independent_free_tier_confirmed: boolean; can_execute: boolean; blockers: string[]; simulated: boolean;
  actual_provider_attempts: number; simulated_provider_attempts: number; validation: string;
  completed_at: string | null; error_category?: string | null; quarantine_id?: string | null; quarantine_status?: string | null;
  discovery?: { status: string; providers?: string[]; required_authorizations?: string[]; pdf_policy?: string; reason?: string } | null;
}
export interface SessionDetail extends SavedSession { questions: SessionQuestion[]; execution?: ExecutionPreview | null;
  partial_review?: { full_synthesis_validated: false; diagnosis: unknown; needs_correction: { question: string; path: string; status: string }[] };
  recovery?: { derived_id: string; original_execution_state: string; correction_acceptance: string; local_validation: string;
    changes: { path: string; original: unknown; replacement: unknown; rationale: string }[]; original_diagnosis: unknown };
  provenance?: { label: string; origin: string; derived_id: string; original_input_key: string; correction_count: number; source_label?: string; simulated?: boolean } }
