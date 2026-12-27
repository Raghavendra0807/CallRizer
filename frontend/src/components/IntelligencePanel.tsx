import { localFetch } from '../services/localConnection';
import { useState, useEffect, useCallback } from 'react';
import {
  ConversationTopic,
  ExtractedQuestion,
  ExtractedTask,
  IntelligenceStatusResponse,
  UserProfileConfig,
  WebSocketMessage,
} from '../types';

interface IntelligencePanelProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  sendMessage?: (msg: WebSocketMessage) => boolean;
}

export function IntelligencePanel({ httpUrl, subscribe }: IntelligencePanelProps) {
  const [activeTab, setActiveTab] = useState<'tasks' | 'questions' | 'topics' | 'identity'>('identity');
  const [tasks, setTasks] = useState<ExtractedTask[]>([]);
  const [questions, setQuestions] = useState<ExtractedQuestion[]>([]);
  const [topics, setTopics] = useState<ConversationTopic[]>([]);
  const [userProfile, setUserProfile] = useState<UserProfileConfig>({
    preferred_name: 'You',
    aliases: [],
    local_speaker_id: 'user',
  });
  const [status, setStatus] = useState<IntelligenceStatusResponse>({
    active: false,
    total_tasks: 0,
    active_tasks: 0,
    total_questions: 0,
    unanswered_questions: 0,
    active_topics: 0,
    user_profile: {
      preferred_name: 'You',
      aliases: [],
      local_speaker_id: 'user',
    },
  });

  const [savingProfile, setSavingProfile] = useState(false);
  const [profileError, setProfileError] = useState('');
  const [profileSuccess, setProfileSuccess] = useState(false);
  const [nameInput, setNameInput] = useState('');
  const [aliasesInput, setAliasesInput] = useState('');
  const [recognitionInput, setRecognitionInput] = useState('');

  // Fetch initial intelligence data
  const fetchInsights = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/intelligence/insights`);
      if (res.ok) {
        const data = await res.json();
        setTasks(data.tasks || []);
        setQuestions(data.questions || []);
        setTopics(data.topics || []);
        if (data.status) {
          setStatus(data.status);
          if (data.status.user_profile) {
            setUserProfile(data.status.user_profile);
            setNameInput(data.status.user_profile.preferred_name);
            setAliasesInput(data.status.user_profile.aliases.join(', '));
            setRecognitionInput((data.status.user_profile.recognition_aliases ?? []).join(', '));
          }
        }
      }
    } catch (err) {
      console.warn('Could not fetch initial intelligence insights:', err);
    }
  }, [httpUrl]);

  // Mark task completed
  const handleUpdateTaskStatus = async (taskId: string, newStatus: string) => {
    try {
      const res = await localFetch(`${httpUrl}/intelligence/tasks/${taskId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: newStatus }),
      });
      if (res.ok) {
        const updated: ExtractedTask = await res.json();
        setTasks((prev) =>
          prev.map((t) => (t.task_id === taskId ? updated : t))
        );
      }
    } catch (err) {
      console.error('Failed to update task status:', err);
    }
  };

  // Save user profile configuration
  const handleSaveProfile = async () => {
    setProfileError('');
    setSavingProfile(true);
    setProfileSuccess(false);
    try {
      const aliases = aliasesInput
        .split(',')
        .map((a) => a.trim())
        .filter((a) => a.length > 0);

      const res = await localFetch(`${httpUrl}/intelligence/user-profile`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          preferred_name: nameInput.trim() || 'You',
          aliases,
          recognition_aliases: recognitionInput.split(',').map(value => value.trim()).filter(Boolean),
          local_speaker_id: 'user',
        }),
      });

      if (!res.ok) throw new Error(String(res.status));
      {
        const updated: UserProfileConfig = await res.json();
        setUserProfile(updated);
        setProfileSuccess(true);
        setTimeout(() => setProfileSuccess(false), 2500);
      }
    } catch (err) {
      setProfileError('Could not save your name. Check the local service and try again.');
    } finally {
      setSavingProfile(false);
    }
  };

  // WebSocket message subscriptions
  useEffect(() => {
    const unsubscribe = subscribe((msg: WebSocketMessage) => {
      if (msg.type === 'task_detected' && msg.payload) {
        const task = msg.payload as ExtractedTask;
        setTasks((prev) => {
          if (prev.some((t) => t.task_id === task.task_id)) {
            return prev.map((t) => (t.task_id === task.task_id ? task : t));
          }
          return [...prev, task];
        });
      } else if (msg.type === 'task_updated' && msg.payload) {
        const task = msg.payload as ExtractedTask;
        setTasks((prev) =>
          prev.map((t) => (t.task_id === task.task_id ? task : t))
        );
      } else if (msg.type === 'question_detected' && msg.payload) {
        const q = msg.payload as ExtractedQuestion;
        setQuestions((prev) => {
          if (prev.some((item) => item.question_id === q.question_id)) {
            return prev.map((item) => (item.question_id === q.question_id ? q : item));
          }
          return [...prev, q];
        });
      } else if (msg.type === 'conversation_topic_updated' && msg.payload) {
        const topic = msg.payload as ConversationTopic;
        setTopics((prev) => {
          if (prev.some((t) => t.topic_id === topic.topic_id)) {
            return prev.map((t) => (t.topic_id === topic.topic_id ? topic : t));
          }
          return [...prev, topic];
        });
      }
    });

    return () => {
      unsubscribe();
    };
  }, [subscribe]);

  useEffect(() => {
    fetchInsights();
  }, [fetchInsights]);

  const unansweredQuestions = questions.filter((q) => !q.is_answered && q.question_type !== 'rhetorical');
  const userDirectedQuestions = unansweredQuestions.filter((q) => q.requires_response);

  return (
    <div className="card intelligence-card">
      {/* Header */}
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon">🧠</span>
          <div>
            <h3>Call profile</h3>
            <span className="card-subtitle">
              Listening as: <strong>{userProfile.preferred_name}</strong> &bull; Addressee &bull; Tasks &bull; Questions
            </span>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          {status.active && (
            <span className="recording-indicator" style={{ background: 'rgba(139, 92, 246, 0.15)', color: '#c084fc', borderColor: 'rgba(139, 92, 246, 0.35)' }}>
              <span className="recording-dot" style={{ backgroundColor: '#a855f7', boxShadow: '0 0 10px #a855f7' }}></span>
              ACTIVE
            </span>
          )}
          {userDirectedQuestions.length > 0 && (
            <span className="attention-alert-badge" title="You have direct questions awaiting your response!">
              ⚠️ {userDirectedQuestions.length} Direct Qs
            </span>
          )}

        </div>
      </div>

      {/* Tabs Bar */}
      <div className="intel-tabs-bar">
        <button
          className={`intel-tab-btn ${activeTab === 'tasks' ? 'active' : ''}`}
          onClick={() => setActiveTab('tasks')}
        >
          📌 Action Items ({tasks.length})
        </button>
        <button
          className={`intel-tab-btn ${activeTab === 'questions' ? 'active' : ''}`}
          onClick={() => setActiveTab('questions')}
        >
          ❓ Questions ({questions.length})
          {userDirectedQuestions.length > 0 && (
            <span className="tab-bubble-count">{userDirectedQuestions.length}</span>
          )}
        </button>
        <button
          className={`intel-tab-btn ${activeTab === 'topics' ? 'active' : ''}`}
          onClick={() => setActiveTab('topics')}
        >
          💡 Topics ({topics.length})
        </button>
        <button
          className={`intel-tab-btn ${activeTab === 'identity' ? 'active' : ''}`}
          onClick={() => setActiveTab('identity')}
        >
          👤 My Identity
        </button>
      </div>

      <div className="card-body intel-body">
        {/* --- TASKS VIEW --- */}
        {activeTab === 'tasks' && (
          <div className="intel-tasks-container">
            {tasks.length === 0 ? (
              <div className="intel-empty-state">
                <span className="empty-icon">📋</span>
                <h4>No Action Items Extracted Yet</h4>
                <p>
                  As commitments, directives, and assignments are spoken in the meeting, Callrizer
                  will extract them into structured, evidence-backed tasks with assignees and deadlines.
                </p>
              </div>
            ) : (
              <div className="intel-task-list">
                {tasks.map((task) => {
                  const isUserAssigned = task.assigned_to.type === 'user';
                  const isCompleted = task.status === 'completed';

                  return (
                    <div
                      key={task.task_id}
                      className={`intel-task-card task-status-${task.status} ${
                        isUserAssigned ? 'task-user-assigned' : ''
                      }`}
                    >
                      <div className="task-header-row">
                        <div className="task-title-group">
                          <span className={`task-status-pill status-${task.status}`}>
                            {task.status.toUpperCase()}
                          </span>
                          <h4 className={`task-title ${isCompleted ? 'text-strikethrough' : ''}`}>
                            {task.title}
                          </h4>
                        </div>

                        {task.deadline_text && (
                          <span
                            className="task-deadline-badge"
                            title={`Normalized: ${task.normalized_deadline || task.deadline_text}`}
                          >
                            📅 {task.deadline_text}
                          </span>
                        )}
                      </div>

                      <p className="task-description">"{task.description}"</p>

                      <div className="task-footer-row">
                        <div className="task-metadata-chips">
                          <span
                            className={`assignee-chip ${
                              isUserAssigned ? 'chip-user' : 'chip-other'
                            }`}
                          >
                            👤 {isUserAssigned ? 'Assigned to You' : `To: ${task.assigned_to.display_name}`}
                          </span>

                          <span className="meta-subtle-chip">
                            By: {task.assigned_by_name}
                          </span>

                          <span
                            className="confidence-chip"
                            title="Confidence score based on explicit evidence"
                          >
                            🎯 {Math.round(task.confidence * 100)}%
                          </span>
                        </div>

                        <div className="task-actions-group">
                          {!isCompleted ? (
                            <button
                              className="btn-task-action btn-complete"
                              onClick={() => handleUpdateTaskStatus(task.task_id, 'completed')}
                              title="Mark as completed"
                            >
                              ✓ Complete
                            </button>
                          ) : (
                            <button
                              className="btn-task-action btn-reopen"
                              onClick={() => handleUpdateTaskStatus(task.task_id, 'assigned')}
                              title="Re-open task"
                            >
                              ↩ Reopen
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* --- QUESTIONS VIEW --- */}
        {activeTab === 'questions' && (
          <div className="intel-questions-container">
            {questions.length === 0 ? (
              <div className="intel-empty-state">
                <span className="empty-icon">❓</span>
                <h4>No Questions Detected Yet</h4>
                <p>
                  Questions will appear here categorized by type: direct questions requiring your
                  answer, group questions, and rhetorical observations.
                </p>
              </div>
            ) : (
              <div className="intel-questions-list">
                {questions.map((q) => {
                  return (
                    <div
                      key={q.question_id}
                      className={`intel-question-card ${
                        q.requires_response ? 'question-requires-response' : ''
                      } ${q.is_answered ? 'question-answered' : ''}`}
                    >
                      <div className="question-header-row">
                        <div className="question-type-tags">
                          <span className={`q-type-pill type-${q.question_type}`}>
                            {q.question_type.replace(/_/g, ' ').toUpperCase()}
                          </span>
                          {q.requires_response && !q.is_answered && (
                            <span className="q-alert-pill">⚠️ Response Needed from You</span>
                          )}
                          {q.is_answered && (
                            <span className="q-answered-pill">✓ Resolved</span>
                          )}
                        </div>
                        <span className="q-speaker-label">
                          Asked by: <strong>{q.speaker_name}</strong>
                        </span>
                      </div>

                      <h4 className="question-text">"{q.text}"</h4>

                      {q.is_answered && q.answer_text && (
                        <div className="question-answer-box">
                          <span className="answer-icon">💬</span>
                          <div>
                            <span className="answer-label">Response Provided:</span>
                            <p className="answer-text">"{q.answer_text}"</p>
                          </div>
                        </div>
                      )}

                      <div className="question-footer-row">
                        <span className="addressee-hint">
                          Addressed to: <strong>{q.addressee.display_name}</strong>
                        </span>
                        <span className="meta-subtle-chip">
                          Confidence: {Math.round(q.confidence * 100)}%
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* --- TOPICS VIEW --- */}
        {activeTab === 'topics' && (
          <div className="intel-topics-container">
            {topics.length === 0 ? (
              <div className="intel-empty-state">
                <span className="empty-icon">💡</span>
                <h4>No Discussion Topics Tracked</h4>
                <p>Discussion threads and rolling thematic summaries will be grouped here.</p>
              </div>
            ) : (
              <div className="intel-topics-list">
                {topics.map((t) => (
                  <div key={t.topic_id} className="intel-topic-card">
                    <h4>{t.title}</h4>
                    <p className="topic-summary">{t.summary}</p>
                    <div className="topic-keywords">
                      {t.keywords.map((kw, i) => (
                        <span key={i} className="keyword-chip">
                          #{kw}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* --- IDENTITY CONFIG VIEW --- */}
        {activeTab === 'identity' && (
          <div className="intel-identity-container">
            <h4>What do people call you?</h4>
            <p className="identity-desc">
              Callrizer uses your name and aliases to determine when meeting participants are
              directly addressing you, assigning tasks, or asking questions.
            </p>

            <div className="identity-form-group">
              <label htmlFor="profile-name">Preferred name</label>
              <input
                type="text"
                className="identity-input"
                id="profile-name" value={nameInput}
                onChange={(e) => setNameInput(e.target.value)}
                placeholder="e.g. Raghav, Krishna, Alice"
              />
              <span className="input-hint">
                When someone says "{nameInput || 'YourName'}, could you...", Callrizer assigns the task directly to you.
              </span>
            </div>

            <div className="identity-form-group">
              <label htmlFor="profile-aliases">Other names (comma-separated)</label>
              <input
                type="text"
                className="identity-input"
                id="profile-aliases" value={aliasesInput}
                onChange={(e) => setAliasesInput(e.target.value)}
                placeholder="e.g. Raghav, Raghu, Host"
              />
              <span className="input-hint">
                Alternative names or nicknames participants might use when addressing you.
              </span>
            </div>

            <div className="identity-form-group">
              <label htmlFor="profile-recognition">Transcription spellings of your name (comma-separated)</label>
              <input className="identity-input" id="profile-recognition" value={recognitionInput}
                onChange={event => setRecognitionInput(event.target.value)}/>
              <span className="input-hint">Add a spelling only if CallRizer repeatedly transcribes your name that way. Alerts can use it while the transcript keeps the recognized words.</span>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginTop: '14px' }}>
              <button
                className="btn btn-primary"
                onClick={handleSaveProfile}
                disabled={savingProfile}
              >
                {savingProfile ? 'Saving...' : 'Save name'}
              </button>
              {profileError && <span role="alert">{profileError}</span>}
              {profileSuccess && (
                <span style={{ color: '#34d399', fontSize: '0.82rem', fontWeight: 600 }}>
                  ✓ Profile saved! Addressee resolver updated.
                </span>
              )}
            </div>
          </div>
        )}
      </div>

      <div className="card-footer">
        <span>Intelligence: Local Deterministic Natural Language Engine</span>
        <span>Resolution: Addressee + Anaphora Deduplication</span>
      </div>
    </div>
  );
}
