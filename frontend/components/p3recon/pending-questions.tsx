import type { PendingQuestion } from "@/lib/p3recon-types";

export function PendingQuestions({ questions }: { questions: PendingQuestion[] }) {
  if (questions.length === 0) {
    return <p className="text-sm text-muted-foreground">No pending questions.</p>;
  }
  return (
    <ul className="space-y-2">
      {questions.map((q) => (
        <li key={q.question_id} className="rounded-md border border-border p-2 text-sm">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span className="font-mono">{q.question_id}</span>
            <span
              className={
                q.status === "open"
                  ? "font-medium text-amber-700 dark:text-amber-400"
                  : "font-medium text-primary"
              }
            >
              {q.status}
            </span>
          </div>
          <p className="mt-1 text-foreground/90">{q.text}</p>
          {q.origin && <div className="mt-1 font-mono text-xs text-muted-foreground">from {q.origin}</div>}
        </li>
      ))}
    </ul>
  );
}
