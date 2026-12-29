import { localFetch } from '../services/localConnection';
import { useState, useEffect, useCallback, useRef } from 'react';
import { ModelAssetInfo, SystemModelsResponse, DownloadProgressInfo } from '../types';
import { CpuIcon, DownloadIcon, MicIcon, UsersIcon, XIcon } from './Icons';

interface FirstRunSetupProps {
  httpUrl: string;
  isOpen: boolean;
  onClose: () => void;
  onModelsReady?: () => void;
  isFirstRun?: boolean;
}

export function FirstRunSetup({
  httpUrl,
  isOpen,
  onClose,
  onModelsReady,
  isFirstRun = false,
}: FirstRunSetupProps) {
  const [modelData, setModelData] = useState<SystemModelsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchModelStatus = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/system/models`);
      if (res.ok) {
        const data: SystemModelsResponse = await res.json();
        setModelData(data);
        if (data.required_ready && onModelsReady) {
          onModelsReady();
        }
      }
    } catch (err: any) {
      console.debug('Failed to fetch model status:', err);
    }
  }, [httpUrl, onModelsReady]);

  // Initial fetch on open
  useEffect(() => {
    if (isOpen) {
      fetchModelStatus();
    }
  }, [isOpen, fetchModelStatus]);

  // Poll download status ONLY while a download job is actively running
  useEffect(() => {
    if (!isOpen || !modelData?.download_job?.active) return;

    const checkJob = () => {
      localFetch(`${httpUrl}/system/models/download/status`)
        .then((r) => (r.ok ? r.json() : null))
        .then((job: DownloadProgressInfo | null) => {
          if (job) {
            void fetchModelStatus();
          }
        })
        .catch(() => {});
    };

    pollTimerRef.current = setInterval(checkJob, 1000);
    return () => {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    };
  }, [isOpen, modelData?.download_job?.active, httpUrl, fetchModelStatus]);

  // Explicit download handler
  const handleDownload = async (category?: string) => {
    setLoading(true);
    setActionError(null);
    try {
      const res = await localFetch(`${httpUrl}/system/models/download`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ category: category || null }),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Download request failed (HTTP ${res.status})`);
      }
      const updated: SystemModelsResponse = await res.json();
      setModelData(updated);
    } catch (err: any) {
      setActionError(err.message || 'Failed to start model download');
    } finally {
      setLoading(false);
    }
  };

  // Explicit initialize handler
  const handleInitialize = async (category?: string) => {
    setLoading(true);
    setActionError(null);
    try {
      const res = await localFetch(`${httpUrl}/system/models/initialize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ category: category || null }),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Initialization failed (HTTP ${res.status})`);
      }
      const updated: SystemModelsResponse = await res.json();
      setModelData(updated);
    } catch (err: any) {
      setActionError(err.message || 'Failed to initialize models');
    } finally {
      setLoading(false);
    }
  };

  // Reset / Retry handler
  const handleReset = async () => {
    setActionError(null);
    try {
      const res = await localFetch(`${httpUrl}/system/models/reset`, { method: 'POST' });
      if (res.ok) {
        const updated = await res.json();
        setModelData(updated);
      }
    } catch (err) {
      console.error('Reset failed:', err);
    }
  };

  if (!isOpen) return null;

  const downloadJob = modelData?.download_job;
  const isDownloading = downloadJob?.active || false;
  const models = modelData?.models || [];
  const requiredReady = modelData?.required_ready ?? false;
  const allReady = modelData?.all_ready ?? false;

  // Format bytes
  const formatBytes = (bytes: number | null | undefined): string => {
    if (!bytes || bytes === 0) return '0 MB';
    const mb = bytes / (1024 * 1024);
    if (mb < 1000) return `${mb.toFixed(1)} MB`;
    return `${(mb / 1024).toFixed(2)} GB`;
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'ready':
        return <span className="status-badge badge-ready">✓ Ready</span>;
      case 'downloaded':
        return <span className="status-badge badge-downloaded">Downloaded (Not Loaded)</span>;
      case 'download_incomplete':
        return <span className="status-badge badge-incomplete">⚠️ Incomplete Download</span>;
      case 'loading':
        return <span className="status-badge badge-loading">⏳ Loading...</span>;
      case 'failed':
        return <span className="status-badge badge-failed">✕ Failed</span>;
      case 'not_downloaded':
      default:
        return <span className="status-badge badge-missing">Not Downloaded</span>;
    }
  };

  const freeDiskStr = formatBytes(modelData?.free_disk_space_bytes);
  const totalDiskStr = formatBytes(modelData?.total_disk_space_bytes);

  // Missing required models
  const missingModels = models.filter((m) => m.status === 'not_downloaded' || m.status === 'download_incomplete');
  const totalDownloadBytes = missingModels.reduce((acc, m) => acc + m.approx_required_bytes, 0);

  return (
    <div className="setup-modal-overlay">
      <div className="setup-modal-container">
        {/* Header */}
        <div className="setup-header">
          <div className="setup-title-group">
            <span className="setup-icon"><CpuIcon size={20} /></span>
            <div>
              <h2>{isFirstRun ? 'CallRizer speech model setup' : 'Speech models'}</h2>
              <p className="setup-subtitle">
                On-device speech detection, transcription, and speaker clustering. No audio leaves your computer.
              </p>
            </div>
          </div>
          <button type="button" className="setup-close-btn" onClick={onClose} aria-label="Close model setup" title="Close model setup">
            <XIcon size={16} />
          </button>
        </div>

        {/* Global Error Banner */}
        {actionError && (
          <div className="setup-alert alert-error">
            <span>{actionError}</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={handleReset}>Clear</button>
          </div>
        )}

        {/* Active Download Progress Banner */}
        {isDownloading && (
          <div className="download-progress-card">
            <div className="download-progress-header">
              <span className="download-title">
                Downloading model assets: {downloadJob?.model_category?.toUpperCase() || 'ALL'}
              </span>
              <span className="download-percent">{downloadJob?.progress_percent.toFixed(1)}%</span>
            </div>

            <div className="download-bar-track">
              <div
                className="download-bar-fill"
                style={{ width: `${Math.min(100, Math.max(0, downloadJob?.progress_percent || 0))}%` }}
              />
            </div>

            <div className="download-stats-row">
              <span>
                {formatBytes(downloadJob?.downloaded_bytes)} / {formatBytes(downloadJob?.total_bytes)}
              </span>
              <span>Speed: {formatBytes(downloadJob?.speed_bytes_sec)}/s</span>
            </div>
          </div>
        )}

        {/* Disk Space & Privacy Notice */}
        <div className="setup-telemetry-banner">
          <div className="telemetry-cell">
            <span className="telemetry-label">Storage Location:</span>
            <code className="telemetry-path" title={modelData?.models_dir || ''}>
              {modelData?.models_dir || 'Local CallRizer models directory'}
            </code>
          </div>
          <div className="telemetry-cell">
            <span className="telemetry-label">Available Disk Space:</span>
            <span className="telemetry-value">
              <strong>{freeDiskStr}</strong> free of {totalDiskStr}
            </span>
          </div>
          <div className="telemetry-cell">
            <span className="telemetry-label">Privacy Guarantee:</span>
            <span className="telemetry-tag">100% Local Inference — Zero Cloud Audio Transmission</span>
          </div>
        </div>

        {/* Models List */}
        <div className="setup-models-list">
          {models.map((model: ModelAssetInfo) => {
            const isModelReady = model.status === 'ready';
            const isModelFailed = model.status === 'failed';
            const isModelDownloaded = model.status === 'downloaded';

            return (
              <div
                key={model.category}
                className={`model-card ${isModelReady ? 'model-card-ready' : isModelFailed ? 'model-card-failed' : ''}`}
              >
                <div className="model-card-top">
                  <div className="model-title-section">
                    <span className="model-category-icon" style={{ color: '#c6f582' }}>
                      {model.category === 'vad' ? <MicIcon size={18} /> : model.category === 'diarization' ? <UsersIcon size={18} /> : <DownloadIcon size={18} />}
                    </span>
                    <div>
                      <div className="model-name-row">
                        <h4>{model.name}</h4>
                        <span className={`requirement-tag ${model.required ? 'tag-required' : 'tag-optional'}`}>
                          {model.required ? 'Required' : 'Optional Enhancement'}
                        </span>
                      </div>
                      <p className="model-purpose-desc">{model.purpose}</p>
                    </div>
                  </div>

                  <div className="model-card-actions">
                    {getStatusBadge(model.status)}

                    {/* Action buttons depending on state */}
                    {!isModelReady && !isDownloading && (
                      <div className="model-btn-group">
                        {model.status === 'not_downloaded' || model.status === 'download_incomplete' || isModelFailed ? (
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            disabled={loading}
                            onClick={() => handleDownload(model.category)}
                          >
                            Download ({formatBytes(model.approx_required_bytes)})
                          </button>
                        ) : null}

                        {isModelDownloaded && (
                          <button
                            type="button"
                            className="btn btn-sm btn-secondary"
                            disabled={loading}
                            onClick={() => handleInitialize(model.category)}
                          >
                            Initialize
                          </button>
                        )}

                        {isModelFailed && (
                          <button
                            type="button"
                            className="btn btn-sm btn-danger"
                            disabled={loading}
                            onClick={() => handleDownload(model.category)}
                          >
                            Retry
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {/* Path & Diagnostic Details */}
                <div className="model-card-footer">
                  <div className="model-specs">
                    <span>
                      Size on disk: <strong>{model.file_present ? formatBytes(model.size_bytes) : 'Not installed'}</strong>
                    </span>
                    <span>&bull;</span>
                    <span>Approx. download: <strong>{formatBytes(model.approx_required_bytes)}</strong></span>
                  </div>
                  {model.error && <p className="model-error-msg">{model.error}</p>}
                </div>
              </div>
            );
          })}
        </div>

        {/* Global Footer Actions */}
        <div className="setup-footer">
          <div className="footer-status-text">
            {requiredReady ? (
              <span className="text-success">
                All required models verified and ready.
              </span>
            ) : (
              <span className="text-warning">
                Download required models before starting live transcription.
              </span>
            )}
          </div>

          <div className="setup-footer-btn-row">
            {missingModels.length > 0 && !isDownloading && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={loading}
                onClick={() => handleDownload()}
              >
                Download all missing ({formatBytes(totalDownloadBytes)})
              </button>
            )}

            {!allReady && !isDownloading && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={loading}
                onClick={() => handleInitialize()}
              >
                Verify &amp; initialize
              </button>
            )}

            <button
              className={`btn ${requiredReady ? 'btn-success' : 'btn-disabled'}`}
              onClick={onClose}
            >
              {requiredReady ? 'Return to CallRizer' : 'Set up later'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

