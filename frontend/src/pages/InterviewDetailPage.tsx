import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import Icon from "../components/ui/Icon";
import { Alert, Badge, Button, Card, Modal, PageSkeleton, ProgressBar } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { deleteInterview, errorMessage, getInterview, updateInterview } from "../lib/careerApi";
import { formatDate, titleCase } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import type { PracticeAnswer, PracticeStatus, QuestionCategory } from "../types/career";

const CATEGORY_TONE: Record<QuestionCategory, "blue" | "violet" | "amber" | "green" | "gray"> = {
  technical: "blue",
  behavioural: "violet",
  system_design: "amber",
  coding: "green",
  role_specific: "gray",
};

const STATUS_LABEL: Record<PracticeStatus, string> = { not_started: "Not started", practising: "Practising", ready: "Ready" };

export default function InterviewDetailPage() {
  const { preparationId } = useParams();
  const id = Number(preparationId);
  const navigate = useNavigate();
  const toast = useToast();
  const state = useAsync((signal) => getInterview(id, signal), [id], "Could not load this interview preparation.");
  const [answers, setAnswers] = useState<Record<string, PracticeAnswer>>({});
  const [notes, setNotes] = useState("");
  const [filter, setFilter] = useState<QuestionCategory | "all">("all");
  const [openId, setOpenId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const loaded = useRef(false);

  useEffect(() => {
    if (state.status === "ready" && !loaded.current) {
      loaded.current = true;
      setAnswers(state.data.answers);
      setNotes(state.data.notes ?? "");
      setOpenId(state.data.questions[0]?.id ?? null);
    }
  }, [state.status, state.data]);

  const prep = state.data;
  const categories = useMemo(() => Array.from(new Set(prep?.questions.map((q) => q.category) ?? [])), [prep]);

  if (state.status === "loading" && !prep) return <PageSkeleton />;
  if (!prep) {
    return (
      <div className="stack">
        <Link to="/interviews" className="row text-sm" style={{ gap: 6 }}><Icon name="arrowLeft" size={14} /> Interview preparation</Link>
        <Alert tone="error">{state.error}</Alert>
      </div>
    );
  }

  const readyCount = prep.questions.filter((q) => answers[q.id]?.status === "ready").length;
  const pct = prep.questions.length ? (readyCount / prep.questions.length) * 100 : 0;
  const visible = prep.questions.filter((q) => filter === "all" || q.category === filter);

  function setAnswer(questionId: string, patch: Partial<PracticeAnswer>) {
    setAnswers((current) => {
      const previous = current[questionId] ?? { answer: "", status: "not_started" as PracticeStatus };
      const next = { ...previous, ...patch };
      if (patch.answer !== undefined && next.status === "not_started" && patch.answer.trim()) next.status = "practising";
      return { ...current, [questionId]: next };
    });
    setDirty(true);
  }

  async function save() {
    setSaving(true);
    try {
      const updated = await updateInterview(id, { notes: notes || null, answers });
      state.setData(() => updated);
      setDirty(false);
      toast.show("Preparation saved.");
    } catch (err) {
      toast.show(errorMessage(err, "Could not save your preparation."), "error");
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    try {
      await deleteInterview(id);
      toast.show("Interview preparation deleted.");
      navigate("/interviews");
    } catch (err) {
      toast.show(errorMessage(err, "Could not delete this preparation."), "error");
    }
  }

  return (
    <div className="stack-lg">
      <Link to="/interviews" className="row text-sm" style={{ gap: 6 }}><Icon name="arrowLeft" size={14} /> Interview preparation</Link>
      <header className="page-header" style={{ marginBottom: 0 }}>
        <div>
          <span className="page-eyebrow">Interview preparation</span>
          <h1>{prep.job_title}</h1>
          <p>{prep.company_name ?? "Company not specified"} · prepared {formatDate(prep.created_at)}</p>
        </div>
        <div className="page-actions">
          <Link to={`/jobs/${prep.job_description_id}`} className="btn btn-secondary">View job</Link>
          <Button variant="danger" icon="trash" onClick={() => setConfirmDelete(true)}>Delete</Button>
          <Button icon="check" loading={saving} disabled={!dirty} onClick={() => void save()}>{dirty ? "Save progress" : "Saved"}</Button>
        </div>
      </header>

      <div className="grid-main-side">
        <div className="stack">
          <div className="segmented" role="group" aria-label="Filter questions" style={{ alignSelf: "flex-start", flexWrap: "wrap" }}>
            <button type="button" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>All ({prep.questions.length})</button>
            {categories.map((c) => (
              <button key={c} type="button" aria-pressed={filter === c} onClick={() => setFilter(c)}>
                {titleCase(c)} ({prep.questions.filter((q) => q.category === c).length})
              </button>
            ))}
          </div>

          {visible.map((q, index) => {
            const answer = answers[q.id] ?? { answer: "", status: "not_started" as PracticeStatus };
            const open = openId === q.id;
            return (
              <section key={q.id} className="card">
                <button
                  type="button"
                  onClick={() => setOpenId(open ? null : q.id)}
                  aria-expanded={open}
                  className="row"
                  style={{ width: "100%", padding: "16px 20px", border: 0, background: "none", textAlign: "left", cursor: "pointer", alignItems: "flex-start" }}
                >
                  <span className="text-muted mono" style={{ width: 24, flex: "none", marginTop: 1 }}>{index + 1}.</span>
                  <span style={{ flex: 1 }}>
                    <span className="text-strong" style={{ display: "block" }}>{q.question}</span>
                    <span className="row-wrap" style={{ marginTop: 8 }}>
                      <Badge tone={CATEGORY_TONE[q.category]}>{titleCase(q.category)}</Badge>
                      <Badge tone={answer.status === "ready" ? "green" : answer.status === "practising" ? "amber" : "gray"} dot>{STATUS_LABEL[answer.status]}</Badge>
                    </span>
                  </span>
                  <Icon name={open ? "chevronDown" : "chevronRight"} size={18} className="text-muted" />
                </button>
                {open && (
                  <div className="card-body stack" style={{ borderTop: "1px solid var(--border)" }}>
                    <div>
                      <div className="stat-label" style={{ marginBottom: 4 }}>Why it may be asked</div>
                      <p className="text-secondary">{q.rationale}</p>
                    </div>
                    {q.answer_structure.length > 0 && (
                      <div>
                        <div className="stat-label" style={{ marginBottom: 6 }}>Suggested structure</div>
                        <ol style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 4 }} className="text-secondary">
                          {q.answer_structure.map((step) => <li key={step}>{step}</li>)}
                        </ol>
                      </div>
                    )}
                    <div>
                      <div className="stat-label" style={{ marginBottom: 6 }}>Evidence from your CV</div>
                      {q.evidence.length === 0 ? (
                        <Alert tone="warning">Your CV has no direct evidence for this question. Answer honestly from experience you actually have, or say how you would approach it.</Alert>
                      ) : (
                        <ul className="stack-sm" style={{ margin: 0, padding: 0, listStyle: "none" }}>
                          {q.evidence.map((e) => (
                            <li key={e.id} className="card" style={{ padding: "8px 12px", boxShadow: "none", background: "var(--surface-muted)" }}>
                              <span className="text-sm">{e.text}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <div className="field">
                      <label className="field-label" htmlFor={`answer-${q.id}`}>Your practice answer</label>
                      <textarea id={`answer-${q.id}`} className="textarea" rows={6} maxLength={6000} value={answer.answer} onChange={(e) => setAnswer(q.id, { answer: e.target.value })} placeholder="Draft your answer in your own words. Use the structure above." />
                    </div>
                    <div className="row-between">
                      <div className="segmented" role="group" aria-label="Answer status">
                        {(["not_started", "practising", "ready"] as PracticeStatus[]).map((s) => (
                          <button key={s} type="button" aria-pressed={answer.status === s} onClick={() => setAnswer(q.id, { status: s })}>{STATUS_LABEL[s]}</button>
                        ))}
                      </div>
                      <span className="text-xs text-muted">{answer.answer.length}/6000</span>
                    </div>
                  </div>
                )}
              </section>
            );
          })}
        </div>

        <div className="stack" style={{ position: "sticky", top: 76 }}>
          <Card title="Readiness">
            <div className="stack-sm">
              <div className="row-between"><span className="text-secondary text-sm">{readyCount} of {prep.questions.length} ready</span><span className="text-strong">{Math.round(pct)}%</span></div>
              <ProgressBar value={pct} tone={pct === 100 ? "green" : undefined} />
            </div>
          </Card>
          <Card title="Interview notes">
            <textarea className="textarea" rows={8} maxLength={10000} aria-label="Interview notes" value={notes} onChange={(e) => { setNotes(e.target.value); setDirty(true); }} placeholder="Interviewers, format, questions to ask them, logistics…" />
          </Card>
          <Card>
            <div className="stack-sm text-sm text-secondary">
              <strong className="text-strong">STAR method</strong>
              <span><b>Situation</b>: the context.</span>
              <span><b>Task</b>: what you needed to achieve.</span>
              <span><b>Action</b>: what <em>you</em> did.</span>
              <span><b>Result</b>: the measurable outcome.</span>
            </div>
          </Card>
        </div>
      </div>

      {confirmDelete && (
        <Modal
          title="Delete this preparation?"
          description="The questions, your practice answers and notes will be permanently deleted."
          onClose={() => setConfirmDelete(false)}
          footer={<><Button variant="secondary" onClick={() => setConfirmDelete(false)}>Cancel</Button><Button variant="danger-solid" onClick={() => void remove()}>Delete</Button></>}
        />
      )}
    </div>
  );
}
