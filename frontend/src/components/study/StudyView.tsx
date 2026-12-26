import {
  Briefcase,
  Code2,
  HelpCircle,
  Layers,
  MessageCircleQuestion,
  Network,
} from "lucide-react";
import { useState } from "react";
import type { Citation, Repository, StudyContextPayload } from "../../types";
import { CitationDrawer } from "../chat/CitationDrawer";
import { ArchitectureTab } from "./ArchitectureTab";
import { CodeExplorerTab } from "./CodeExplorerTab";
import { FlashcardsTab } from "./FlashcardsTab";
import { FollowUpPanel } from "./FollowUpPanel";
import { InterviewTab } from "./InterviewTab";
import { QuizTab } from "./QuizTab";

type StudyTab = "architecture" | "explorer" | "quizzes" | "flashcards" | "interviews";

interface StudyViewProps {
  repo: Repository;
}

const TABS: Array<{ id: StudyTab; label: string; icon: typeof Network }> = [
  { id: "architecture", label: "Architecture", icon: Network },
  { id: "explorer", label: "Code Explorer", icon: Code2 },
  { id: "quizzes", label: "Quizzes", icon: HelpCircle },
  { id: "flashcards", label: "Flashcards", icon: Layers },
  { id: "interviews", label: "Interview Prep", icon: Briefcase },
];

export function StudyView({ repo }: StudyViewProps) {
  const [activeTab, setActiveTab] = useState<StudyTab>("architecture");
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const [followUpOpen, setFollowUpOpen] = useState(false);
  const [studyContext, setStudyContext] = useState<StudyContextPayload | null>(null);

  function openFollowUp(ctx: StudyContextPayload) {
    setStudyContext(ctx);
    setFollowUpOpen(true);
  }

  return (
    <div className="mx-auto max-w-6xl px-6 py-6">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <nav className="flex flex-wrap gap-1.5">
          {TABS.map(({ id, label, icon: Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
                  active
                    ? "bg-emerald-600 text-white shadow-sm"
                    : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                }`}
              >
                <Icon className="h-4 w-4" />
                {label}
              </button>
            );
          })}
        </nav>

        <button
          type="button"
          onClick={() => setFollowUpOpen((prev) => !prev)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-medium text-indigo-300 hover:bg-indigo-500/25"
        >
          <MessageCircleQuestion className="h-4 w-4" />
          Study Follow-Up Chat
        </button>
      </div>

      {activeTab === "architecture" && (
        <ArchitectureTab
          repo={repo}
          onSelectCitation={setActiveCitation}
          onAskFollowUp={openFollowUp}
        />
      )}
      {activeTab === "explorer" && (
        <CodeExplorerTab
          repo={repo}
          onSelectCitation={setActiveCitation}
          onAskFollowUp={openFollowUp}
        />
      )}
      {activeTab === "quizzes" && (
        <QuizTab
          repo={repo}
          onSelectCitation={setActiveCitation}
          onAskFollowUp={openFollowUp}
        />
      )}
      {activeTab === "flashcards" && (
        <FlashcardsTab
          repo={repo}
          onSelectCitation={setActiveCitation}
          onAskFollowUp={openFollowUp}
        />
      )}
      {activeTab === "interviews" && (
        <InterviewTab
          repo={repo}
          onSelectCitation={setActiveCitation}
          onAskFollowUp={openFollowUp}
        />
      )}

      <FollowUpPanel
        repo={repo}
        open={followUpOpen}
        studyContext={studyContext}
        onClose={() => setFollowUpOpen(false)}
        onSelectCitation={setActiveCitation}
      />

      <CitationDrawer
        repoId={repo.id}
        citation={activeCitation}
        onClose={() => setActiveCitation(null)}
      />
    </div>
  );
}
