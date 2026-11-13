export type Role = 'research_objective' | 'main_findings' | 'limitations' | 'future_research' | 'gaps';
export type Decision = 'pending' | 'select' | 'reject';
export interface Source { id: string; label: string; kind: 'real' | 'synthetic'; topic: string; offline: boolean }
export interface Paper {
  title: string; authors: string[]; year: number | null; doi?: string;
  venues?: string[]; publication_status?: string[]; source_urls?: string[];
  relevance_category?: string; relevance_reasons?: string[];
}
export interface Evidence { quote: string; page_number: number; validation_status?: string }
export interface Interpretation {
  text?: string; question?: string; kind?: 'explicit' | 'inferred'; reason_unanswered?: string; evidence: Evidence[];
}
export interface Claim {
  claim_id: string; role: Role; original: Interpretation; source_segments: number[]; checkpoint_keys: string[];
  validated: { warnings: string[]; evidence: Evidence[]; validation_status: string };
}
export interface ReviewItem {
  source_claim_ids: string[]; role: Role; decision: Decision; approved: boolean; proposed: Interpretation; comment: string;
}
export interface ReviewDocument {
  review_source_id: string; paper_id: string; reviewer: string; finalize: boolean;
  attestations: { checked_pdf_identity: boolean; checked_evidence_and_attribution: boolean; understood_literature_verification_pending: boolean };
  items: ReviewItem[];
}
export interface Bundle {
  provenance?: { kind: string; label: string };
  original_external_record?: { human_review_notes?: string; publication_note?: string };
  quarantined_claims?: (Claim & { reason: string; source_location: string })[];
  paper_id: string; paper: Paper; review_source_id?: string; claims: Claim[]; status: string;
  original_ai_analysis_status?: string; content_hash?: string; extraction_version?: string;
  extraction_quality?: Record<string, unknown>; warnings?: string[];
  original_segments: { segment_number: number; checkpoint_key: string; requested_model: string; provider_reported_models: string[]; original_response: unknown }[];
  duplicate_hints: { claim_ids: string[]; type: string; action: string }[];
}
export interface Revision {
  revision_id: string; paper_id: string; reviewer: string; approved: boolean; created_at: string;
  original_request: ReviewDocument; items: (ReviewItem & { changed_from_model: boolean; validated: { evidence: Evidence[]; warnings: string[] } })[];
}
export interface ReviewResult {
  bundle: Bundle; document: ReviewDocument | null; revision_id: string | null; saved_at: string | null; finalized: boolean;
  validation: (ReviewItem & { validated: { evidence: Evidence[]; warnings: string[] } })[];
  approved_analysis: { status: string; researcher_review?: { reviewer: string; approved_at: string } } | null;
}
export interface PaperSummary {
  analysis_origin?: string | null;
  paper_id: string; paper: Paper; analysis_status: string; review_status: string;
  pdf_available: boolean; pdf_pages: number | null; saved_segments: number; expected_segments: number | null;
  question_count: number; awaiting_questions: number; approved_questions: number; error: string | null; source: Source;
}
export interface PaperDetail extends PaperSummary { review: ReviewResult | null }
export interface Report {
  report_id: string; created_at: string; topic: string; source: Source; paper_count: number;
  has_excel: boolean; html_url: string; excel_url: string | null;
  title: string; report_kind: 'technical' | 'synthetic' | 'research'; review_status: string;
  approved_questions: number; question_formulations: number; viewer_url: string;
  history_group: string; content_signature: string;
}
export interface ReportEvidence { quote: string; page_number: number | null; location_status: string }
export interface ReportEntry {
  entry_id: string; role: Role; role_label: string; text: string; attribution: string | null; reason: string;
  paper_id: string; paper_title: string; paper_year: number | null; doi: string | null;
  approved: boolean; decision: Decision; review_label: string; evidence: ReportEvidence[]; notes: string; needs_review: boolean;
}
export interface ReportDocument {
  title: string; topic: string; created_at: string; date_label: string; kind: Report['report_kind']; state: string; notice: string;
  summary: string[];
  counts: { papers: number; acquired_pdfs: number; completed_ai_papers: number; segment_papers: number; saved_segments: number;
    original_question_formulations: number; approved_questions: number; approved_findings: number; reviewed_papers: number };
  papers: { paper_id: string; title: string; authors: string[]; year: number | null; doi: string | null; source_urls: string[];
    status: string; pdf_status: string; saved_segments: number; approved: boolean; note: string }[];
  findings: ReportEntry[]; questions: ReportEntry[]; context: ReportEntry[];
  opportunities: { question: string; rationale: string; uncertainty: string; review_status: string; verification: string;
    scores: { label: string; value: number | null; reason: string }[]; papers: string[]; evidence: ReportEvidence[] }[];
  methodology: string[]; limitations: string[];
  technical_appendix: { fields: { label: string; value: string }[]; warnings: string[];
    papers: { paper_title: string; fields: { label: string; value: string }[]; warnings: string[] }[] };
}
export interface Dashboard {
  source: Source;
  counts: { papers_discovered: number; acquired_pdfs: number; papers_analyzed: number; papers_with_segments: number; papers_with_external_drafts?: number;
    candidate_questions: number; awaiting_review: number; approved_questions: number; reviewed_papers: number };
  papers: PaperSummary[];
  activity: { paper_id: string; title: string; action: string; created_at: string; status: string }[];
  latest_report: Report | null;
}
export interface Session {
  csrf_token: string; source: Source; settings: { local_only: boolean; external_requests: boolean; version: string };
}
export interface PageText {
  page_number: number; text: string; printed_label: string | null; highlight: [number, number] | null;
  validation_status: string | null; warnings: string[]; extraction_version: string; pdf_url: string;
}
export interface Question extends ReviewItem {
  analysis_origin?: string | null;
  paper_id: string; paper_title: string; relevance_category: string; researcher_approved: boolean; overlap: boolean;
  validation: { warnings: string[]; evidence: Evidence[] }[]; published_version?: boolean;
}
export interface Opportunity {
  candidate_id: string; question: string; relationship: string; rationale: string; uncertainty: string;
  supporting_evidence: (Evidence & { paper_id: string })[];
  papers: (Paper & { paper_id: string })[];
  ranking?: { human_review_status: string; scores: Record<string, { value: number; reason: string }> };
  verification?: { status: string; reason: string };
}
