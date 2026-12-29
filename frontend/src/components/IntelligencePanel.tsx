import { localFetch } from '../services/localConnection';
import { useState, useEffect, useCallback } from 'react';
import { UserProfileConfig, WebSocketMessage } from '../types';
import { PlusIcon, UsersIcon, XIcon } from './Icons';

interface IntelligencePanelProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  sendMessage?: (msg: WebSocketMessage) => boolean;
  onNotify?: (message: string) => void;
}

export function IntelligencePanel({ httpUrl, subscribe, onNotify }: IntelligencePanelProps) {
  const [userProfile, setUserProfile] = useState<UserProfileConfig>({
    preferred_name: 'You',
    aliases: [],
    recognition_aliases: [],
    watchlist_keywords: [],
    local_speaker_id: 'user',
  });
  const [savingProfile, setSavingProfile] = useState(false);
  const [profileError, setProfileError] = useState('');
  const [profileSuccess, setProfileSuccess] = useState(false);
  const [nameInput, setNameInput] = useState('');
  const [aliasesInput, setAliasesInput] = useState('');
  const [recognitionInput, setRecognitionInput] = useState('');
  const [watchlist, setWatchlist] = useState<string[]>([]);
  const [keywordDraft, setKeywordDraft] = useState('');

  const applyProfile = (profile: UserProfileConfig) => {
    setUserProfile(profile);
    setNameInput(profile.preferred_name);
    setAliasesInput((profile.aliases ?? []).join(', '));
    setRecognitionInput((profile.recognition_aliases ?? []).join(', '));
    setWatchlist(profile.watchlist_keywords ?? []);
  };

  const fetchProfile = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/intelligence/user-profile`);
      if (res.ok) {
        applyProfile(await res.json());
      }
    } catch (err) {
      console.debug('Could not fetch user profile:', err);
    }
  }, [httpUrl]);

  useEffect(() => {
    void fetchProfile();
    const unsub = subscribe((msg: WebSocketMessage) => {
      if (msg.type === 'user_profile_updated' && msg.payload) {
        applyProfile(msg.payload as UserProfileConfig);
      }
    });
    return () => unsub();
  }, [fetchProfile, subscribe]);

  const addKeyword = () => {
    const cleaned = keywordDraft.trim().replace(/,+$/, '');
    if (!cleaned) return;
    if (watchlist.length >= 25) return;
    if (!watchlist.some((k) => k.toLowerCase() === cleaned.toLowerCase())) {
      setWatchlist((prev) => [...prev, cleaned]);
    }
    setKeywordDraft('');
  };

  const removeKeyword = (kw: string) => {
    setWatchlist((prev) => prev.filter((item) => item !== kw));
  };

  const handleSaveProfile = async () => {
    setProfileError('');
    setSavingProfile(true);
    setProfileSuccess(false);
    try {
      const pendingKw = keywordDraft.trim().replace(/,+$/, '');
      const nextWatchlist =
        pendingKw && !watchlist.some((k) => k.toLowerCase() === pendingKw.toLowerCase())
          ? [...watchlist, pendingKw]
          : watchlist;

      const res = await localFetch(`${httpUrl}/intelligence/user-profile`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          preferred_name: nameInput.trim() || 'You',
          aliases: aliasesInput.split(',').map((a) => a.trim()).filter(Boolean),
          recognition_aliases: recognitionInput.split(',').map((v) => v.trim()).filter(Boolean),
          watchlist_keywords: nextWatchlist,
          local_speaker_id: 'user',
        }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const updated: UserProfileConfig = await res.json();
      applyProfile(updated);
      setKeywordDraft('');
      setProfileSuccess(true);
      onNotify?.('Identity and watchlist saved');
      setTimeout(() => setProfileSuccess(false), 2500);
    } catch {
      setProfileError('Could not save your settings. Check the local service and try again.');
    } finally {
      setSavingProfile(false);
    }
  };

  const previewName = nameInput.trim() && nameInput.trim().toLowerCase() !== 'you'
    ? nameInput.trim()
    : 'Alex';

  return (
    <div className="card intelligence-card">
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon"><UsersIcon size={17} /></span>
          <div>
            <h3>Identity &amp; watchlist</h3>
            <span className="card-subtitle">
              Listening as <strong>{userProfile.preferred_name}</strong>
              {watchlist.length > 0 ? ` · Watching ${watchlist.length} keyword${watchlist.length === 1 ? '' : 's'}` : ''}
            </span>
          </div>
        </div>
      </div>

      <div className="intel-identity-container" style={{ display: 'grid', gap: '16px' }}>
        <div className="identity-form-group">
          <label htmlFor="profile-name">Preferred name</label>
          <input
            type="text"
            className="identity-input"
            id="profile-name"
            name="profile-name"
            value={nameInput}
            onChange={(e) => setNameInput(e.target.value)}
            placeholder="e.g. Jay, Alex, Maya"
          />
          <span className="helper-copy">
            When someone says &ldquo;{previewName}, could you...&rdquo;, CallRizer assigns the request directly to you.
          </span>
        </div>

        <div className="identity-form-group">
          <label htmlFor="profile-aliases">Other names or nicknames (comma-separated)</label>
          <input
            type="text"
            className="identity-input"
            id="profile-aliases"
            name="profile-aliases"
            value={aliasesInput}
            onChange={(e) => setAliasesInput(e.target.value)}
            placeholder="e.g. Nickname, Team role, Host"
          />
        </div>

        <div className="identity-form-group">
          <label htmlFor="profile-recognition">Transcription spellings of your name (comma-separated)</label>
          <input
            type="text"
            className="identity-input"
            id="profile-recognition"
            name="profile-recognition"
            value={recognitionInput}
            onChange={(e) => setRecognitionInput(e.target.value)}
            placeholder="Add only recurring speech-to-text spellings"
          />
          <span className="helper-copy">
            Alerts recognize these spellings while the transcript keeps the exact heard words.
          </span>
        </div>

        <div className="identity-form-group">
          <label htmlFor="watchlist-keyword-input">Watchlist keywords</label>
          <div className="quick-add-row">
            <input
              id="watchlist-keyword-input"
              name="watchlist-keyword-input"
              type="text"
              value={keywordDraft}
              onChange={(e) => setKeywordDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ',') {
                  e.preventDefault();
                  addKeyword();
                }
              }}
              placeholder="e.g. production, outage, budget, launch"
            />
            <button type="button" className="btn btn-secondary btn-sm" onClick={addKeyword}>
              <PlusIcon size={14} /> Add
            </button>
          </div>
          <span className="helper-copy">
            Raise an alert whenever a caller mentions any of these terms—even without saying your name.
          </span>
          {watchlist.length > 0 && (
            <div className="keyword-tags">
              {watchlist.map((kw) => (
                <span key={kw} className="keyword-tag">
                  {kw}
                  <button
                    type="button"
                    aria-label={`Remove keyword ${kw}`}
                    onClick={() => removeKeyword(kw)}
                  >
                    <XIcon size={12} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleSaveProfile()}
            disabled={savingProfile}
          >
            {savingProfile ? 'Saving...' : 'Save identity & watchlist'}
          </button>
          {profileError && <span role="alert" style={{ color: '#fda4af', fontSize: '0.84rem' }}>{profileError}</span>}
          {profileSuccess && <span className="save-success-tag">Saved</span>}
        </div>
      </div>

      <div className="card-footer">
        <span>Saved locally in preferences.json · No cloud sync</span>
        <span>Live action items, questions, and decisions live in Insights</span>
      </div>
    </div>
  );
}
