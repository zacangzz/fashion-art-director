import React from 'react';
import {
  Search,
  RefreshCw,
  Compass,
  PlayCircle,
  CheckCircle2,
  AlertCircle,
  Copy,
  Check,
  ChevronRight,
  ImageIcon,
  Sliders,
} from 'lucide-react';
import PromptInspector from '../PromptInspector';
import { formatSpendSGD } from '../../utils/formatters';
import { resolveImageUrl } from '../../services/apiClient';

const RUN_MODULES = ['all', 'generation', 'vision', 'wardrobe', 'props', 'inpaint', 'background'];

const getRunStages = (run) => {
  if (!run || !run.events) return [];
  return run.events.map((ev, index) => {
    const name = ev.event || ev.event_type || `Step ${index + 1}`;
    const isError = ev.status === 'error' || name.toLowerCase().includes('error');
    const duration = ev.duration_ms ? `${(ev.duration_ms / 1000).toFixed(2)}s` : '—';
    const comp = ev.component || 'general';

    let stageLabel = name.replace(/_/g, ' ');
    if (name.includes('vision')) stageLabel = 'Vision Analysis';
    else if (name.includes('baseline')) stageLabel = 'Imagen Baseline';
    else if (name.includes('fine_tune')) stageLabel = 'Prompt Compilation';
    else if (name.includes('inpaint')) stageLabel = 'Inpaint Synthesis';

    return {
      id: ev.id || `step_${index}`,
      rawName: name,
      label: stageLabel,
      component: comp,
      duration,
      durationMs: ev.duration_ms || 0,
      status: isError ? 'error' : (ev.status || 'success'),
      event: ev,
    };
  });
};

export default function RunsTab({
  runs,
  isLoadingRuns,
  selectedRun,
  onSelectRun,
  runSearchQuery,
  onRunSearchChange,
  runComponentFilter,
  onRunComponentFilterChange,
  activeTraceStep,
  onSelectTraceStep,
  onPreviewImage,
  copiedKey,
  onCopy,
  formatTimestamp,
  formatDurationSec,
  componentTagClasses,
  stageColors,
}) {
  const stages = selectedRun ? getRunStages(selectedRun) : [];
  const totalStageDurationMs =
    stages.reduce((acc, s) => acc + s.durationMs, 0) || selectedRun?.duration_ms || 1;

  return (
    <div className="obs-runs-layout">
      <aside className="obs-runs-sidebar">
        <div className="obs-sidebar-header">
          <div className="obs-search-input-wrap">
            <Search size={14} className="obs-search-icon" />
            <input
              type="text"
              placeholder="Search prompt, model, ID..."
              className="obs-search-input"
              value={runSearchQuery}
              onChange={(e) => onRunSearchChange(e.target.value)}
            />
          </div>

          <div className="obs-filter-pill-group">
            {RUN_MODULES.map((comp) => (
              <button
                key={comp}
                type="button"
                className={`obs-filter-pill ${runComponentFilter === comp ? 'active' : ''}`}
                onClick={() => onRunComponentFilterChange(comp)}
              >
                {comp === 'all' ? 'All Modules' : comp}
              </button>
            ))}
          </div>
        </div>

        <div className="obs-runs-list">
          {isLoadingRuns && runs.length === 0 ? (
            <div className="obs-empty-state">
              <RefreshCw size={24} className="animate-spin text-muted" />
              <span>Loading pipeline traces...</span>
            </div>
          ) : runs.length === 0 ? (
            <div className="obs-empty-state">
              <Compass size={28} />
              <p style={{ fontWeight: 600, color: 'var(--text-primary)' }}>No Generation Runs Found</p>
              <p style={{ fontSize: '0.75rem' }}>
                Execute a moodboard generation or refinement to record telemetry traces.
              </p>
            </div>
          ) : (
            runs.map((run) => {
              const isSelected = selectedRun?.request_id === run.request_id;
              const isError = run.status === 'error';
              return (
                <div
                  key={run.request_id}
                  className={`obs-run-card ${isSelected ? 'active' : ''}`}
                  onClick={() => {
                    onSelectRun(run);
                    onSelectTraceStep(null);
                  }}
                >
                  <div className="obs-run-card-top">
                    <span className="obs-run-id">{run.request_id}</span>
                    <span className={`obs-badge ${isError ? 'obs-badge-error' : 'obs-badge-success'}`}>
                      {isError ? 'Error' : 'Success'}
                    </span>
                  </div>

                  <p className="obs-run-prompt-preview">
                    {run.prompt || 'End-to-end studio pipeline execution without explicit prompt text.'}
                  </p>

                  <div className="obs-run-card-bottom">
                    <span>{formatTimestamp(run.timestamp)}</span>
                    <div className="obs-run-metrics-mini">
                      {run.duration_ms > 0 && <span>{(run.duration_ms / 1000).toFixed(1)}s</span>}
                      {(run.cost_sgd > 0 || run.cost_usd > 0) && (
                        <span>{formatSpendSGD(run.cost_sgd, run.cost_usd)}</span>
                      )}
                      <span className="obs-badge obs-badge-api" style={{ padding: '0.1rem 0.4rem', fontSize: '0.62rem' }}>
                        {run.step_count || 1} steps
                      </span>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>

      {selectedRun ? (
        <div className="obs-detail-container">
          <div className="obs-panel-card">
            <div className="obs-panel-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                <div className="obs-panel-title">
                  <PlayCircle size={18} style={{ color: '#818cf8' }} />
                  <span>Run Trace: {selectedRun.request_id}</span>
                </div>
                <span className={`obs-badge ${selectedRun.status === 'error' ? 'obs-badge-error' : 'obs-badge-success'}`}>
                  {selectedRun.status === 'error' ? 'Failed' : 'Completed'}
                </span>
                <button
                  type="button"
                  className="obs-copy-btn"
                  onClick={() => onCopy(selectedRun.request_id, 'req_id')}
                >
                  {copiedKey === 'req_id' ? <Check size={12} color="#10b981" /> : <Copy size={12} />}
                  <span>{copiedKey === 'req_id' ? 'Copied' : 'Copy ID'}</span>
                </button>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
                <span>Started: <strong style={{ color: 'var(--text-primary)' }}>{formatTimestamp(selectedRun.timestamp)}</strong></span>
                <span>Total Time: <strong style={{ color: 'var(--accent-primary)' }}>{formatDurationSec(selectedRun.duration_ms, 2)}</strong></span>
                <span>Est. Cost: <strong style={{ color: '#059669' }}>{formatSpendSGD(selectedRun.cost_sgd, selectedRun.cost_usd)}</strong></span>
              </div>
            </div>

            <div>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', color: 'var(--text-muted)', fontWeight: 700, letterSpacing: '0.04em', display: 'block', marginBottom: '0.6rem' }}>
                Lifecycle Pipeline Stages ({stages.length} events)
              </span>
              <div className="obs-stage-flow">
                {stages.map((stage, idx) => {
                  const isActive = activeTraceStep?.id === stage.id;
                  return (
                    <React.Fragment key={stage.id}>
                      <div
                        className={`obs-stage-node ${stage.status === 'error' ? 'error-stage' : 'success-stage'} ${isActive ? 'active-stage' : ''}`}
                        style={{ cursor: 'pointer' }}
                        onClick={() => onSelectTraceStep(stage)}
                      >
                        <div className="obs-stage-node-top">
                          <span className="obs-stage-name">{stage.label}</span>
                          {stage.status === 'error' ? (
                            <AlertCircle size={14} color="#ef4444" />
                          ) : (
                            <CheckCircle2 size={14} color="#10b981" />
                          )}
                        </div>
                        <span className="obs-stage-sub">{stage.rawName}</span>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: '0.2rem' }}>
                          <span className={`obs-badge ${componentTagClasses[stage.component] || 'obs-badge-api'}`} style={{ fontSize: '0.62rem', padding: '0.1rem 0.35rem' }}>
                            {stage.component}
                          </span>
                          <span className="obs-stage-time">{stage.duration}</span>
                        </div>
                      </div>
                      {idx < stages.length - 1 && <ChevronRight size={16} className="obs-stage-arrow" />}
                    </React.Fragment>
                  );
                })}
              </div>
            </div>

            <div className="obs-waterfall-container">
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', color: 'var(--text-muted)', fontWeight: 700, letterSpacing: '0.04em' }}>
                  Execution Latency Waterfall
                </span>
                <span style={{ fontSize: '0.72rem', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>
                  Total: {(totalStageDurationMs / 1000).toFixed(2)}s
                </span>
              </div>

              <div className="obs-waterfall-bar-track">
                {stages.map((stage) => {
                  const pct = Math.max(8, (stage.durationMs / totalStageDurationMs) * 100);
                  const color = stageColors[stage.component] || '#6366f1';
                  return (
                    <div
                      key={stage.id}
                      className="obs-waterfall-segment"
                      style={{
                        width: `${pct}%`,
                        backgroundColor: color,
                      }}
                      title={`${stage.label}: ${(stage.durationMs / 1000).toFixed(2)}s (${pct.toFixed(0)}%)`}
                    >
                      {(stage.durationMs / 1000).toFixed(1)}s
                    </div>
                  );
                })}
              </div>

              <div className="obs-waterfall-legend">
                {stages.map((stage) => (
                  <div key={stage.id} className="obs-legend-item">
                    <span className="obs-legend-dot" style={{ backgroundColor: stageColors[stage.component] || '#6366f1' }} />
                    <span>{stage.label} ({(stage.durationMs / 1000).toFixed(2)}s)</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {(selectedRun.output_images?.length > 0 || selectedRun.input_images?.length > 0) && (
            <div className="obs-panel-card">
              <div className="obs-panel-header">
                <div className="obs-panel-title">
                  <ImageIcon size={18} style={{ color: '#06b6d4' }} />
                  <span>Visual Artifacts & Image Outputs</span>
                </div>
                <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                  {selectedRun.output_images?.length || 0} Generated Output(s) • {selectedRun.input_images?.length || 0} Moodboard Input(s)
                </span>
              </div>

              <div className="obs-media-grid">
                {selectedRun.input_images?.map((url, idx) => (
                  <div key={`input_${idx}`} className="obs-media-card">
                    <div
                      className="obs-media-thumb-wrap"
                      role="button"
                      tabIndex={0}
                      aria-label={`Preview input reference ${idx + 1}`}
                      onClick={() => onPreviewImage(url)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onPreviewImage(url);
                        }
                      }}
                      style={{ cursor: 'pointer' }}
                    >
                      <img src={resolveImageUrl(url)} alt={`Reference Input ${idx + 1}`} className="obs-media-thumb" loading="lazy" />
                    </div>
                    <div className="obs-media-label">
                      <span>Input Ref #{idx + 1}</span>
                      <span className="obs-badge obs-badge-vision" style={{ fontSize: '0.6rem' }}>Reference</span>
                    </div>
                  </div>
                ))}

                {selectedRun.output_images?.map((url, idx) => (
                  <div key={`out_${idx}`} className="obs-media-card">
                    <div
                      className="obs-media-thumb-wrap"
                      role="button"
                      tabIndex={0}
                      aria-label={`Preview generated baseline ${idx + 1}`}
                      onClick={() => onPreviewImage(url)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onPreviewImage(url);
                        }
                      }}
                      style={{ cursor: 'pointer' }}
                    >
                      <img src={resolveImageUrl(url)} alt={`Generated Baseline ${idx + 1}`} className="obs-media-thumb" loading="lazy" />
                    </div>
                    <div className="obs-media-label">
                      <span>Baseline #{idx + 1}</span>
                      <span className="obs-badge obs-badge-generation" style={{ fontSize: '0.6rem' }}>Imagen</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <PromptInspector
            run={selectedRun}
            activeStep={activeTraceStep}
            onResetStep={() => onSelectTraceStep(null)}
          />

          {activeTraceStep && (
            <div className="obs-panel-card">
              <div className="obs-panel-header">
                <div className="obs-panel-title">
                  <Sliders size={18} style={{ color: '#10b981' }} />
                  <span>Inspecting Step: {activeTraceStep.label}</span>
                </div>
                <button
                  type="button"
                  className="obs-copy-btn"
                  onClick={() => onCopy(activeTraceStep.event, 'step_json')}
                >
                  {copiedKey === 'step_json' ? <Check size={12} color="#10b981" /> : <Copy size={12} />}
                  <span>{copiedKey === 'step_json' ? 'Copied JSON' : 'Copy JSON'}</span>
                </button>
              </div>

              <div className="obs-json-box">
                {JSON.stringify(activeTraceStep.event, null, 2)}
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="obs-panel-card" style={{ alignItems: 'center', justifyContent: 'center', minHeight: '300px' }}>
          <Compass size={36} color="var(--text-muted)" />
          <p style={{ fontWeight: 600, color: 'var(--text-primary)', marginTop: '0.5rem' }}>
            Select a generation run from the left
          </p>
          <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
            Inspect step-by-step pipeline flows, prompts, latencies, and generated images.
          </p>
        </div>
      )}
    </div>
  );
}
