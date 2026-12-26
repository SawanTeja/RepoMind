import type {
  ArchitectureContent,
  ChatTurnResponse,
  CodeExplanationContent,
  Conversation,
  ConversationDetail,
  FileContent,
  Flashcard,
  HealthResponse,
  IndexingJob,
  InterviewArtifactContent,
  Quiz,
  QuizSubmitResponse,
  RepoFileList,
  Repository,
  RepositoryStatus,
  StudyArtifact,
  StudyContextPayload,
} from "../types";

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${RAW_BASE}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (response.status === 204) {
    return undefined as T;
  }

  let body: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    body = await response.json();
  } else {
    body = await response.text();
  }

  if (!response.ok) {
    const errObj = (typeof body === "object" && body !== null ? body : {}) as {
      detail?: string | Array<{ msg?: string }>;
      error?: string;
    };
    let detail = `Request failed (${response.status})`;
    if (typeof errObj.detail === "string") {
      detail = errObj.detail;
    } else if (Array.isArray(errObj.detail) && errObj.detail[0]?.msg) {
      detail = errObj.detail[0].msg;
    }
    throw new ApiError(detail, response.status, errObj.error);
  }

  return body as T;
}

export const api = {
  // System
  getHealth: () => apiFetch<HealthResponse>("/api/health"),

  // Repositories
  listRepos: () => apiFetch<Repository[]>("/api/repos"),
  connectRepo: (url: string) =>
    apiFetch<Repository>("/api/repos", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  getRepoStatus: (repoId: string) => apiFetch<RepositoryStatus>(`/api/repos/${repoId}/status`),
  reindexRepo: (repoId: string, force = false) =>
    apiFetch<IndexingJob>(`/api/repos/${repoId}/reindex?force=${force}`, {
      method: "POST",
    }),
  deleteRepo: (repoId: string) =>
    apiFetch<void>(`/api/repos/${repoId}`, {
      method: "DELETE",
    }),
  listRepoFiles: (repoId: string, params?: { language?: string; search?: string }) => {
    const query = new URLSearchParams();
    if (params?.language) query.set("language", params.language);
    if (params?.search) query.set("search", params.search);
    const qs = query.toString();
    return apiFetch<RepoFileList>(`/api/repos/${repoId}/files${qs ? `?${qs}` : ""}`);
  },
  getFileContent: (repoId: string, path: string, startLine?: number, endLine?: number) => {
    const query = new URLSearchParams({ path });
    if (startLine) query.set("start_line", String(startLine));
    if (endLine) query.set("end_line", String(endLine));
    return apiFetch<FileContent>(`/api/repos/${repoId}/files/content?${query.toString()}`);
  },

  // Conversations & Chat
  listConversations: (repoId: string, mode?: "chat" | "study") => {
    const qs = mode ? `?mode=${mode}` : "";
    return apiFetch<Conversation[]>(`/api/repos/${repoId}/conversations${qs}`);
  },
  createConversation: (
    repoId: string,
    payload: { mode?: "chat" | "study"; title?: string; study_context?: StudyContextPayload }
  ) =>
    apiFetch<Conversation>(`/api/repos/${repoId}/conversations`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getConversation: (conversationId: string) =>
    apiFetch<ConversationDetail>(`/api/conversations/${conversationId}`),
  deleteConversation: (conversationId: string) =>
    apiFetch<void>(`/api/conversations/${conversationId}`, { method: "DELETE" }),
  sendMessage: (conversationId: string, content: string) =>
    apiFetch<ChatTurnResponse>(`/api/conversations/${conversationId}/messages`, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),

  // Study Mode
  getArchitecture: (repoId: string, refresh = false) =>
    apiFetch<StudyArtifact<ArchitectureContent>>(
      `/api/repos/${repoId}/study/architecture?refresh=${refresh}`,
      { method: "POST" }
    ),
  explainCode: (
    repoId: string,
    payload: {
      file_path: string;
      symbol_name?: string | null;
      focus?: "overview" | "implementation_details";
      refresh?: boolean;
    }
  ) =>
    apiFetch<StudyArtifact<CodeExplanationContent>>(`/api/repos/${repoId}/study/explain`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listQuizzes: (repoId: string) => apiFetch<Quiz[]>(`/api/repos/${repoId}/study/quizzes`),
  generateQuiz: (
    repoId: string,
    payload: {
      topic?: string;
      file_path?: string;
      difficulty: "beginner" | "intermediate" | "advanced";
      num_questions: number;
    }
  ) =>
    apiFetch<Quiz>(`/api/repos/${repoId}/study/quizzes`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  submitQuiz: (quizId: string, answers: Record<string, number>) =>
    apiFetch<QuizSubmitResponse>(`/api/study/quizzes/${quizId}/submit`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    }),
  listFlashcards: (repoId: string, status?: "new" | "learning" | "mastered") => {
    const qs = status ? `?status=${status}` : "";
    return apiFetch<Flashcard[]>(`/api/repos/${repoId}/study/flashcards${qs}`);
  },
  generateFlashcards: (
    repoId: string,
    payload: { topic?: string; file_path?: string; count: number }
  ) =>
    apiFetch<Flashcard[]>(`/api/repos/${repoId}/study/flashcards`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateFlashcardStatus: (cardId: string, status: "new" | "learning" | "mastered") =>
    apiFetch<Flashcard>(`/api/study/flashcards/${cardId}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  deleteFlashcard: (cardId: string) =>
    apiFetch<void>(`/api/study/flashcards/${cardId}`, { method: "DELETE" }),
  listInterviews: (repoId: string) =>
    apiFetch<StudyArtifact<InterviewArtifactContent>[]>(`/api/repos/${repoId}/study/interviews`),
  generateInterviews: (
    repoId: string,
    payload: { topic?: string; file_path?: string; count: number }
  ) =>
    apiFetch<StudyArtifact<InterviewArtifactContent>>(`/api/repos/${repoId}/study/interviews`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  askStudyFollowUp: (
    repoId: string,
    payload: {
      question: string;
      conversation_id?: string | null;
      study_context?: StudyContextPayload;
    }
  ) =>
    apiFetch<ChatTurnResponse>(`/api/repos/${repoId}/study/follow-up`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
