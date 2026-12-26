export interface DependencyStatus {
  status: "ok" | "error";
  detail?: string | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app_name: string;
  app_env: string;
  llm_provider: string;
  embedding_model: string;
  reranker_model: string;
  services: Record<string, DependencyStatus>;
}

export interface IndexingJob {
  id: string;
  repository_id: string;
  job_type: string;
  status: "queued" | "running" | "completed" | "failed" | string;
  total_files: number;
  processed_files: number;
  added_files: number;
  modified_files: number;
  deleted_files: number;
  chunks_upserted: number;
  chunks_deleted: number;
  commit_sha?: string | null;
  error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
}

export interface Repository {
  id: string;
  url: string;
  name: string;
  default_branch?: string | null;
  status: "pending" | "cloning" | "indexing" | "ready" | "failed" | string;
  status_message?: string | null;
  last_commit_sha?: string | null;
  file_count: number;
  chunk_count: number;
  languages: Record<string, number>;
  created_at: string;
  updated_at: string;
  last_indexed_at?: string | null;
  latest_job?: IndexingJob | null;
}

export interface RepositoryStatus {
  repository_id: string;
  name: string;
  status: string;
  status_message?: string | null;
  file_count: number;
  chunk_count: number;
  last_commit_sha?: string | null;
  last_indexed_at?: string | null;
  latest_job?: IndexingJob | null;
}

export interface SymbolSummary {
  symbol_name: string;
  symbol_type: string;
  parent_symbol?: string | null;
  start_line: number;
  end_line: number;
}

export interface RepoFile {
  id: string;
  file_path: string;
  language: string;
  size_bytes: number;
  line_count: number;
  symbols: SymbolSummary[];
}

export interface RepoFileList {
  repository_id: string;
  total_files: number;
  files: RepoFile[];
}

export interface FileContent {
  repository_id: string;
  file_path: string;
  language: string;
  start_line: number;
  end_line: number;
  total_lines: number;
  content: string;
}

export interface Citation {
  chunk_id: string;
  file_path: string;
  start_line: number;
  end_line: number;
  symbol_name?: string | null;
  snippet: string;
}

export interface MessageMetadata {
  query_type?: string;
  retry_count?: number;
  rewritten_queries?: string[];
  grounding_status?: "verified" | "revised" | "insufficient_context" | "out_of_scope" | string;
  grounding_retries?: number;
  retrieved_count?: number;
  latency_ms?: number;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  metadata: MessageMetadata;
  created_at: string;
}

export interface Conversation {
  id: string;
  repository_id: string;
  mode: "chat" | "study";
  title: string;
  study_context?: Record<string, unknown> | null;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
}

export interface ChatTurnResponse {
  conversation_id: string;
  conversation_title: string;
  user_message: ChatMessage;
  assistant_message: ChatMessage;
}

export interface ArchitectureComponent {
  name: string;
  purpose: string;
  key_files: string[];
}

export interface ArchitectureContent {
  summary: string;
  tech_stack: string[];
  directory_guide: string[];
  components: ArchitectureComponent[];
  data_flow: string;
  key_entrypoints: string[];
  implementation_highlights: string[];
  citations: Citation[];
}

export interface ExplanationDetailItem {
  title: string;
  explanation: string;
  citation?: Citation | null;
}

export interface CodeExplanationContent {
  file_path: string;
  symbol_name?: string | null;
  focus: "overview" | "implementation_details";
  overview: string;
  how_it_works: string;
  key_implementation_details: ExplanationDetailItem[];
  dependencies_and_interactions: string[];
  edge_cases_and_notes: string[];
  citations: Citation[];
}

export interface InterviewQuestionItem {
  id: string;
  category: "architecture" | "implementation" | "debugging" | "tradeoffs" | string;
  difficulty: "junior" | "mid" | "senior" | string;
  question: string;
  why_it_matters: string;
  talking_points: string[];
  follow_up_questions: string[];
  citations: Citation[];
}

export interface InterviewArtifactContent {
  topic?: string | null;
  questions: InterviewQuestionItem[];
}

export interface StudyArtifact<T = Record<string, unknown>> {
  id: string;
  repository_id: string;
  artifact_type: string;
  target_key: string;
  commit_sha: string;
  title: string;
  content: T;
  cached: boolean;
  created_at: string;
}

export interface QuizQuestion {
  id: string;
  question: string;
  options: string[];
  correct_index: number;
  explanation: string;
  citations: Citation[];
}

export interface QuizQuestionGrade {
  question_id: string;
  selected_index?: number | null;
  correct_index: number;
  is_correct: boolean;
  explanation: string;
  citations: Citation[];
}

export interface QuizAttempt {
  answers: Record<string, number>;
  score: number;
  total: number;
  percentage: number;
  submitted_at: string;
  results: QuizQuestionGrade[];
}

export interface Quiz {
  id: string;
  repository_id: string;
  title: string;
  topic?: string | null;
  difficulty: "beginner" | "intermediate" | "advanced" | string;
  commit_sha: string;
  questions: QuizQuestion[];
  last_attempt?: QuizAttempt | null;
  created_at: string;
}

export interface QuizSubmitResponse {
  quiz_id: string;
  score: number;
  total: number;
  percentage: number;
  submitted_at: string;
  results: QuizQuestionGrade[];
}

export interface Flashcard {
  id: string;
  repository_id: string;
  topic?: string | null;
  front: string;
  back: string;
  citations: Citation[];
  status: "new" | "learning" | "mastered";
  commit_sha: string;
  created_at: string;
  updated_at: string;
}

export interface StudyContextPayload {
  artifact_type?: string;
  title?: string;
  file_path?: string;
  symbol_name?: string;
  topic?: string;
  excerpt?: string;
}
