import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Alert, Badge, Button, Card, PageHeader } from "../components/ui/primitives";
import { AI_PRIVACY_NOTE } from "../lib/aiPrivacy";
import { askDocuments, assistantErrorMessage, MAX_QUESTION_CHARS, questionProblem, type Answer } from "../lib/assistantApi";
import { getJob } from "../lib/careerApi";
import { useAsync } from "../lib/useAsync";

// Ask questions about your own approved CV (and optionally one job).
// Answers come only from those documents, with the quoted sources; when
// they hold no answer, CareerOS says so instead of guessing.

const EXAMPLES = ["Which databases have I worked with?", "What evidence do I have of leading people?", "Which of my projects used Python?"];

interface Exchange {
  question: string;
  result: Answer;
}

export default function AssistantPage() {
  const [params] = useSearchParams();
  const jobId = Number(params.get("job")) || null;
  const job = useAsync(async (signal) => (jobId ? getJob(jobId, signal) : null), [jobId], "This job could not be loaded.");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [history, setHistory] = useState<Exchange[]>([]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = questionProblem(question);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await askDocuments(question, jobId);
      setHistory((h) => [{ question: question.trim(), result }, ...h]);
      setQuestion("");
    } catch (err) {
      setError(assistantErrorMessage(err, "Your question could not be answered. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  const jobTitle = job.data?.job_title;

  return (
    <div className="stack-lg">
      <PageHeader
        title="Ask my CV"
        description="Questions answered only from your approved CV, with the parts quoted."
      />

      <Card>
        <form className="stack" onSubmit={(e) => void submit(e)} noValidate>
          {jobId && (
            <Alert tone="info">
              {jobTitle ? <>Also searching the job <strong>{jobTitle}</strong>.</> : job.status === "error" ? "That job is unavailable; only your CV will be searched." : "Loading the job…"}{" "}
              <Link to="/assistant">Ask about your CV only</Link>
            </Alert>
          )}
          <div className="field">
            <label className="field-label" htmlFor="assistant-question">Your question</label>
            <textarea
              id="assistant-question"
              className="textarea"
              rows={3}
              maxLength={MAX_QUESTION_CHARS}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder={EXAMPLES[0]}
              aria-describedby="assistant-help"
              disabled={busy}
            />
            <span id="assistant-help" className="field-hint">{question.trim().length}/{MAX_QUESTION_CHARS} characters. Counts towards your daily limit.</span>
            <span className="field-hint">{AI_PRIVACY_NOTE}</span>
          </div>
          {error && <Alert tone="error">{error}</Alert>}
          <div className="row-wrap" style={{ justifyContent: "space-between" }}>
            <div className="row-wrap" aria-label="Example questions">
              {EXAMPLES.map((example) => (
                <button key={example} type="button" className="chip" style={{ cursor: "pointer" }} onClick={() => setQuestion(example)} disabled={busy}>{example}</button>
              ))}
            </div>
            <Button type="submit" icon="sparkles" loading={busy}>{busy ? "Searching your CV…" : "Ask"}</Button>
          </div>
        </form>
      </Card>

      <div aria-live="polite" className="stack-lg">
        {history.map((exchange, index) => (
          <Card key={history.length - index} title={exchange.question}>
            <div className="stack">
              {!exchange.result.grounded && <span style={{ alignSelf: "flex-start" }}><Badge tone="amber" dot>Not found in your documents</Badge></span>}
              <p className="pre-wrap" style={{ margin: 0, lineHeight: 1.6 }}>{exchange.result.answer}</p>
              {exchange.result.sources.length > 0 && (
                <div>
                  <div className="stat-label" style={{ marginBottom: 6 }}>Sources</div>
                  <ul className="list">
                    {exchange.result.sources.map((s) => (
                      <li key={s.id} className="list-item text-sm" style={{ display: "block", paddingInline: 0 }}>
                        <Badge tone={s.kind === "cv" ? "blue" : "gray"}>{s.kind === "cv" ? "Your CV" : "Job"}</Badge>{" "}
                        <span className="text-muted">{s.label}:</span> “{s.text}”
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
