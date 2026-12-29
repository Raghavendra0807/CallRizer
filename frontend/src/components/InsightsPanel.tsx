import { useCallback, useEffect, useState } from 'react';
import { localFetch } from '../services/localConnection';
import {
  ConversationDecision,
  ConversationTopic,
  ExecutiveRecapResponse,
  ExtractedQuestion,
  ExtractedTask,
  SessionRecap,
  TranscriptSegment,
  WebSocketMessage,
} from '../types';
import {
  buildMarkdownRecap,
  buildSlackRecap,
  downloadTextFile,
  formatDuration,
} from '../services/recapExport';
import {
  CheckIcon,
  CopyIcon,
  DownloadIcon,
  PlusIcon,
  SparkIcon,
  StarIcon,
} from './Icons';

interface InsightsPanelProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  onNotify?: (message: string) => void;
  onRecapLoaded?: (recap: SessionRecap) => void;
}

export function InsightsPanel({ httpUrl, subscribe, onNotify, onRecapLoaded }: InsightsPanelProps) {
  const [activeTab, setActiveTab] = useState<'tasks' | 'questions' | 'decisions' | 'topics' | 'recap'>('tasks');
  const [tasks, setTasks] = useState<ExtractedTask[]>([]);
  const [questions, setQuestions] = useState<ExtractedQuestion[]>([]);
  const [decisions, setDecisions] = useState<ConversationDecision[]>([]);
  const [topics, setTopics] = useState<ConversationTopic[]>([]);
  const [bookmarks, setBookmarks] = useState<TranscriptSegment[]>([]);
  const [recap, setRecap] = useState<SessionRecap | null>(null);

  const [taskFilter, setTaskFilter] = useState<'all' | 'mine' | 'team'>('all');
  const [questionFilter, setQuestionFilter] = useState<'all' | 'open' | 'answered'>('all');
  const [newTaskTitle, setNewTaskTitle] = useState('');
  const [newTaskDue, setNewTaskDue] = useState('');
  const [newTaskMine, setNewTaskMine] = useState(true);
  const [savingTask, setSavingTask] = useState(false);
  const [execRecap, setExecRecap] = useState<ExecutiveRecapResponse | null>(null);
  const [generatingRecap, setGeneratingRecap] = useState(false);

  const handleGenerateExecRecap = async () => {
    setGeneratingRecap(true);
    try {
      const res = await localFetch(`${httpUrl}/ai/recap`, { method: 'POST' });
      if (res.ok) {
        const data: ExecutiveRecapResponse = await res.json();
        setExecRecap(data);
        onNotify?.(data.engine === 'llm' ? `AI recap generated (${data.model})` : 'Local executive recap ready');
      }
    } finally {
      setGeneratingRecap(false);
    }
  };

  const fetchAll = useCallback(async () => {
    try {
      const [insightsRes, recapRes] = await Promise.all([
        localFetch(`${httpUrl}/intelligence/insights`),
        localFetch(`${httpUrl}/intelligence/recap`),
      ]);
      if (insightsRes.ok) {
        const data = await insightsRes.json();
        setTasks(data.tasks || []);
        setQuestions(data.questions || []);
        setDecisions(data.decisions || []);
        setTopics(data.topics || []);
      }
      if (recapRes.ok) {
        const recapData: SessionRecap = await recapRes.json();
        setRecap(recapData);
        setBookmarks(recapData.bookmarks || []);
        onRecapLoaded?.(recapData);
      }
    } catch (err) {
      console.debug('Could not fetch insights:', err);
    }
  }, [httpUrl, onRecapLoaded]);

  useEffect(() => {
    void fetchAll();
    const unsub = subscribe((msg: WebSocketMessage) => {
      if (msg.type === 'session_cleared') {
        setTasks([]);
        setQuestions([]);
        setDecisions([]);
        setTopics([]);
        setBookmarks([]);
        setRecap(null);
        setExecRecap(null);
      } else if ((msg.type === 'task_detected' || msg.type === 'task_updated') && msg.payload) {
        const t = msg.payload as ExtractedTask;
        setTasks((prev) =>
          prev.some((item) => item.task_id === t.task_id)
            ? prev.map((item) => (item.task_id === t.task_id ? t : item))
            : [...prev, t]
        );
      } else if ((msg.type === 'question_detected' || msg.type === 'question_updated') && msg.payload) {
        const q = msg.payload as ExtractedQuestion;
        setQuestions((prev) =>
          prev.some((item) => item.question_id === q.question_id)
            ? prev.map((item) => (item.question_id === q.question_id ? q : item))
            : [...prev, q]
        );
      } else if (msg.type === 'decision_detected' && msg.payload) {
        const d = msg.payload as ConversationDecision;
        setDecisions((prev) =>
          prev.some((item) => item.decision_id === d.decision_id) ? prev : [...prev, d]
        );
      } else if (msg.type === 'conversation_topic_updated' && msg.payload) {
        const topic = msg.payload as ConversationTopic;
        setTopics((prev) =>
          prev.some((item) => item.topic_id === topic.topic_id)
            ? prev.map((item) => (item.topic_id === topic.topic_id ? topic : item))
            : [...prev, topic]
        );
      } else if (msg.type === 'segment_updated' && msg.payload) {
        const seg = msg.payload as TranscriptSegment;
        setBookmarks((prev) => {
          if (seg.bookmarked) {
            return prev.some((b) => b.id === seg.id) ? prev : [...prev, seg];
          }
          return prev.filter((b) => b.id !== seg.id);
        });
      }
    });
    return () => unsub();
  }, [fetchAll, subscribe]);

  const handleCreateTask = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = newTaskTitle.trim();
    if (!title) return;
    setSavingTask(true);
    try {
      const res = await localFetch(`${httpUrl}/intelligence/tasks`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          deadline_text: newTaskDue.trim() || null,
          assign_to_user: newTaskMine,
        }),
      });
      if (res.ok) {
        setNewTaskTitle('');
        setNewTaskDue('');
        onNotify?.('Action item added');
      }
    } finally {
      setSavingTask(false);
    }
  };

  const handleUpdateTask = async (taskId: string, status: string) => {
    const res = await localFetch(`${httpUrl}/intelligence/tasks/${taskId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    });
    if (res.ok) {
      const updated: ExtractedTask = await res.json();
      setTasks((prev) => prev.map((t) => (t.task_id === taskId ? updated : t)));
    }
  };

  const handleToggleQuestion = async (q: ExtractedQuestion) => {
    const res = await localFetch(`${httpUrl}/intelligence/questions/${q.question_id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_answered: !q.is_answered }),
    });
    if (res.ok) {
      const updated: ExtractedQuestion = await res.json();
      setQuestions((prev) =>
        prev.map((item) => (item.question_id === q.question_id ? updated : item))
      );
      onNotify?.(updated.is_answered ? 'Question resolved' : 'Question reopened');
    }
  };

  const exportRecap = async (format: 'md' | 'json' | 'slack') => {
    const res = await localFetch(`${httpUrl}/intelligence/recap`);
    if (!res.ok) return;
    const latest: SessionRecap = await res.json();
    setRecap(latest);
    const stamp = new Date().toISOString().slice(0, 10);
    if (format === 'md') {
      downloadTextFile(`callrizer-recap-${stamp}.md`, buildMarkdownRecap(latest), 'text/markdown');
      onNotify?.('Downloaded Markdown recap');
    } else if (format === 'json') {
      downloadTextFile(`callrizer-recap-${stamp}.json`, JSON.stringify(latest, null, 2), 'application/json');
      onNotify?.('Downloaded JSON recap');
    } else {
      await navigator.clipboard.writeText(buildSlackRecap(latest));
      onNotify?.('Slack recap copied to clipboard');
    }
  };

  const filteredTasks = tasks.filter((t) => {
    if (taskFilter === 'mine') return t.assigned_to.type === 'user';
    if (taskFilter === 'team') return t.assigned_to.type !== 'user';
    return true;
  });

  const filteredQuestions = questions.filter((q) => {
    if (questionFilter === 'open') return !q.is_answered && q.question_type !== 'rhetorical';
    if (questionFilter === 'answered') return q.is_answered;
    return true;
  });

  const openUserQuestions = questions.filter(
    (q) => q.requires_response && !q.is_answered && q.question_type !== 'rhetorical'
  ).length;

  return (
    <div className="card insights-card">
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon">
            <SparkIcon size={17} />
          </span>
          <div>
            <h3>Session overview</h3>
            <p className="panel-subtitle">
              Action items, questions, decisions, bookmarks, and exportable recap.
            </p>
          </div>
        </div>
        <div className="heading-actions">
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void exportRecap('slack')}>
            <CopyIcon size={14} /> Copy recap
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void exportRecap('md')}>
            <DownloadIcon size={14} /> Export .md
          </button>
        </div>
      </div>

      <div className="intel-tabs-bar" role="tablist" aria-label="Insights sections">
        <button
          role="tab"
          aria-selected={activeTab === 'tasks'}
          className={`intel-tab-btn ${activeTab === 'tasks' ? 'active' : ''}`}
          onClick={() => setActiveTab('tasks')}
        >
          Action items ({tasks.length})
        </button>
        <button
          role="tab"
          aria-selected={activeTab === 'questions'}
          className={`intel-tab-btn ${activeTab === 'questions' ? 'active' : ''}`}
          onClick={() => setActiveTab('questions')}
        >
          Questions ({questions.length})
          {openUserQuestions > 0 && <span className="tab-bubble-count">{openUserQuestions}</span>}
        </button>
        <button
          role="tab"
          aria-selected={activeTab === 'decisions'}
          className={`intel-tab-btn ${activeTab === 'decisions' ? 'active' : ''}`}
          onClick={() => setActiveTab('decisions')}
        >
          Decisions ({decisions.length})
        </button>
        <button
          role="tab"
          aria-selected={activeTab === 'topics'}
          className={`intel-tab-btn ${activeTab === 'topics' ? 'active' : ''}`}
          onClick={() => setActiveTab('topics')}
        >
          Topics &amp; stars ({topics.length + bookmarks.length})
        </button>
        <button
          role="tab"
          aria-selected={activeTab === 'recap'}
          className={`intel-tab-btn ${activeTab === 'recap' ? 'active' : ''}`}
          onClick={() => {
            setActiveTab('recap');
            void fetchAll();
          }}
        >
          Recap &amp; metrics
        </button>
      </div>

      {/* ACTION ITEMS */}
      {activeTab === 'tasks' && (
        <div style={{ display: 'grid', gap: '14px' }}>
          <form className="quick-add-row" onSubmit={(e) => void handleCreateTask(e)}>
            <input
              id="manual-task-title"
              name="manual-task-title"
              aria-label="New action item"
              type="text"
              placeholder="Add an action item manually..."
              value={newTaskTitle}
              onChange={(e) => setNewTaskTitle(e.target.value)}
            />
            <input
              id="manual-task-due"
              name="manual-task-due"
              aria-label="Due date"
              type="text"
              placeholder="Due (optional, e.g. Friday)"
              style={{ maxWidth: '200px' }}
              value={newTaskDue}
              onChange={(e) => setNewTaskDue(e.target.value)}
            />
            <label className="inline-setting-field" htmlFor="manual-task-mine" style={{ fontSize: '0.82rem' }}>
              <input
                id="manual-task-mine"
                name="manual-task-mine"
                type="checkbox"
                checked={newTaskMine}
                onChange={(e) => setNewTaskMine(e.target.checked)}
              />
              Assign to me
            </label>
            <button type="submit" className="btn btn-primary btn-sm" disabled={savingTask || !newTaskTitle.trim()}>
              <PlusIcon size={14} /> Add
            </button>
          </form>

          <div className="filter-pill-row">
            {(['all', 'mine', 'team'] as const).map((key) => (
              <button
                key={key}
                type="button"
                className={`filter-pill ${taskFilter === key ? 'active' : ''}`}
                onClick={() => setTaskFilter(key)}
              >
                {key === 'all' ? 'All' : key === 'mine' ? 'Assigned to me' : 'Team / others'}
              </button>
            ))}
          </div>

          {filteredTasks.length === 0 ? (
            <div className="intel-empty-state">
              <h4>No action items yet</h4>
              <p>Tasks spoken on the call—or added above—will appear here with owners and deadlines.</p>
            </div>
          ) : (
            <div className="intel-task-list">
              {filteredTasks.map((task) => {
                const isMine = task.assigned_to.type === 'user';
                const done = task.status === 'completed';
                return (
                  <div key={task.task_id} className={`intel-task-card ${isMine ? 'task-user-assigned' : ''}`}>
                    <div className="task-header-row">
                      <div className="task-title-group">
                        <span className={`task-status-pill status-${task.status}`}>{task.status}</span>
                        <h4 className={`task-title ${done ? 'text-strikethrough' : ''}`}>{task.title}</h4>
                      </div>
                      {task.deadline_text && (
                        <span className="task-deadline-badge" title={task.normalized_deadline || task.deadline_text}>
                          Due: {task.deadline_text}
                        </span>
                      )}
                    </div>
                    {task.description && task.description !== task.title && (
                      <p className="task-description">{task.description}</p>
                    )}
                    <div className="task-footer-row">
                      <div className="task-metadata-chips">
                        <span className={`assignee-chip ${isMine ? 'chip-user' : 'chip-other'}`}>
                          {isMine ? 'Assigned to you' : `Owner: ${task.assigned_to.display_name}`}
                        </span>
                        <span className="meta-subtle-chip">From: {task.assigned_by_name}</span>
                        {task.evidence_segment_ids.length > 0 && (
                          <span className="confidence-chip">{Math.round(task.confidence * 100)}% confidence</span>
                        )}
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => void handleUpdateTask(task.task_id, done ? 'assigned' : 'completed')}
                      >
                        <CheckIcon size={13} /> {done ? 'Reopen' : 'Complete'}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* QUESTIONS */}
      {activeTab === 'questions' && (
        <div style={{ display: 'grid', gap: '14px' }}>
          <div className="filter-pill-row">
            {(['all', 'open', 'answered'] as const).map((key) => (
              <button
                key={key}
                type="button"
                className={`filter-pill ${questionFilter === key ? 'active' : ''}`}
                onClick={() => setQuestionFilter(key)}
              >
                {key === 'all' ? 'All' : key === 'open' ? 'Open' : 'Resolved'}
              </button>
            ))}
          </div>

          {filteredQuestions.length === 0 ? (
            <div className="intel-empty-state">
              <h4>No questions captured yet</h4>
              <p>Direct questions, group questions, and clarifications will be tracked automatically.</p>
            </div>
          ) : (
            <div className="intel-questions-list">
              {filteredQuestions.map((q) => (
                <div
                  key={q.question_id}
                  className={`intel-question-card ${q.requires_response && !q.is_answered ? 'question-requires-response' : ''}`}
                >
                  <div className="question-header-row">
                    <div className="question-type-tags">
                      <span className="q-type-pill">{q.question_type.replace(/_/g, ' ')}</span>
                      {q.requires_response && !q.is_answered && (
                        <span className="q-alert-pill">Needs your reply</span>
                      )}
                      {q.is_answered && <span className="q-answered-pill">Resolved</span>}
                    </div>
                    <span className="q-speaker-label">
                      Asked by <strong>{q.speaker_name}</strong>
                    </span>
                  </div>
                  <h4 className="question-text">&ldquo;{q.text}&rdquo;</h4>
                  {q.is_answered && q.answer_text && (
                    <div className="alert-context-box">
                      <strong>Answer:</strong> {q.answer_text}
                    </div>
                  )}
                  <div className="question-footer-row">
                    <span className="addressee-hint">
                      Addressed to <strong>{q.addressee.display_name}</strong>
                    </span>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleToggleQuestion(q)}>
                      {q.is_answered ? 'Reopen' : 'Mark answered'}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* DECISIONS */}
      {activeTab === 'decisions' && (
        <div>
          {decisions.length === 0 ? (
            <div className="intel-empty-state">
              <h4>No decisions recorded yet</h4>
              <p>Phrases like &ldquo;we decided to&rdquo; or &ldquo;let&rsquo;s go with&rdquo; are automatically captured here.</p>
            </div>
          ) : (
            <div style={{ display: 'grid', gap: '10px' }}>
              {decisions.map((d) => (
                <div key={d.decision_id} className="decision-card">
                  <div className="task-header-row">
                    <h4>{d.summary}</h4>
                    <span className="meta-subtle-chip">{Math.round(d.confidence * 100)}%</span>
                  </div>
                  <p className="helper-copy">Stated by {d.speaker_name}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TOPICS & BOOKMARKS */}
      {activeTab === 'topics' && (
        <div style={{ display: 'grid', gap: '16px' }}>
          <div>
            <h4 className="eyebrow" style={{ marginBottom: '8px' }}>Bookmarked moments ({bookmarks.length})</h4>
            {bookmarks.length === 0 ? (
              <p className="helper-copy">Star any line in the Transcript (or press B) to pin it here.</p>
            ) : (
              <div style={{ display: 'grid', gap: '8px' }}>
                {bookmarks.map((b) => (
                  <div key={b.id} className="decision-card">
                    <div className="task-header-row">
                      <span className="task-metadata-chips">
                        <StarIcon size={14} filled style={{ color: '#fcd34d' }} />
                        <strong>{b.speaker_display_name || 'Speaker'}</strong>
                      </span>
                    </div>
                    <p>&ldquo;{b.text}&rdquo;</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div>
            <h4 className="eyebrow" style={{ marginBottom: '8px' }}>Discussion topics ({topics.length})</h4>
            {topics.length === 0 ? (
              <p className="helper-copy">Topics automatically cluster and rotate as the conversation shifts.</p>
            ) : (
              <div className="intel-topics-list">
                {topics.map((t) => (
                  <div key={t.topic_id} className="intel-topic-card">
                    <h4>{t.title}</h4>
                    <p className="topic-summary">{t.summary}</p>
                    <div className="topic-keywords">
                      {t.keywords.map((kw) => (
                        <span key={kw} className="keyword-chip">#{kw}</span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* RECAP & PILOT METRICS */}
      {activeTab === 'recap' && (
        <div style={{ display: 'grid', gap: '18px' }}>
          <div className="insights-grid-metrics">
            <div className="insight-stat">
              <small>Talk time</small>
              <strong>{formatDuration(recap?.total_talk_seconds ?? 0)}</strong>
            </div>
            <div className="insight-stat">
              <small>Direct Qs answered</small>
              <strong>
                {recap?.direct_questions_answered ?? 0}/{recap?.direct_questions_total ?? 0}
              </strong>
            </div>
            <div className="insight-stat">
              <small>Alerts surfaced</small>
              <strong>{recap?.quality_metrics?.total_surfaced ?? 0}</strong>
            </div>
            <div className="insight-stat">
              <small>False-alert rate</small>
              <strong>{recap?.quality_metrics?.false_positive_rate_pct ?? 0}%</strong>
            </div>
          </div>

          <div>
            <h4 className="eyebrow" style={{ marginBottom: '10px' }}>Speaker talk-time balance</h4>
            {recap && recap.speaker_talk_time.length > 0 ? (
              <div className="talk-time-list">
                {recap.speaker_talk_time.map((spk) => (
                  <div key={spk.speaker_id} className="talk-time-row">
                    <div className="talk-time-head">
                      <span>{spk.display_name}</span>
                      <span className="helper-copy">
                        {formatDuration(spk.duration_seconds)} · {spk.share_percent}% ({spk.turn_count} turn{spk.turn_count === 1 ? '' : 's'})
                      </span>
                    </div>
                    <div className="talk-time-track">
                      <div
                        className={`talk-time-bar ${spk.is_local_user ? 'is-user' : ''}`}
                        style={{ width: `${Math.min(100, spk.share_percent)}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="helper-copy">Start a call or run the demo call simulator to see speaker balance.</p>
            )}
          </div>

          <div className="heading-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={generatingRecap}
              onClick={() => void handleGenerateExecRecap()}
            >
              <SparkIcon size={14} /> {generatingRecap ? 'Generating...' : 'Generate executive recap'}
            </button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void exportRecap('md')}>
              <DownloadIcon size={14} /> Download Markdown
            </button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void exportRecap('json')}>
              <DownloadIcon size={14} /> Download JSON
            </button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void exportRecap('slack')}>
              <CopyIcon size={14} /> Copy Slack summary
            </button>
          </div>

          {execRecap && (
            <div className="exec-recap-card">
              <div className="task-header-row">
                <div>
                  <h4 style={{ color: '#f2f5ef' }}>{execRecap.headline}</h4>
                  <span className="helper-copy">
                    {execRecap.engine === 'llm'
                      ? `${execRecap.model} · ${Math.round(execRecap.latency_ms)} ms`
                      : 'Instant local recap (enable Groq GPT-OSS 120B in Settings for deeper synthesis)'}
                  </span>
                </div>
              </div>
              {execRecap.highlights.length > 0 && (
                <ul className="catchup-bullets">
                  {execRecap.highlights.map((h, i) => <li key={i}>{h}</li>)}
                </ul>
              )}
              {execRecap.risks.length > 0 && (
                <div>
                  <small className="eyebrow">Risks &amp; open questions</small>
                  <ul className="catchup-bullets" style={{ marginTop: '4px' }}>
                    {execRecap.risks.map((r, i) => <li key={i}>{r}</li>)}
                  </ul>
                </div>
              )}
              <div className="heading-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    void navigator.clipboard.writeText(execRecap.slack_post);
                    onNotify?.('Slack draft copied');
                  }}
                >
                  <CopyIcon size={13} /> Copy Slack draft
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    void navigator.clipboard.writeText(`Subject: ${execRecap.email_subject}\n\n${execRecap.email_body}`);
                    onNotify?.('Follow-up email copied');
                  }}
                >
                  <CopyIcon size={13} /> Copy email draft
                </button>
              </div>
              <pre className="exec-recap-pre">{execRecap.email_body}</pre>
            </div>
          )}
        </div>
      )}

      <div className="card-footer">
        <span>Session memory only · Nothing written to disk automatically</span>
        <span>Export anytime as Markdown, JSON, or Slack recap</span>
      </div>
    </div>
  );
}
