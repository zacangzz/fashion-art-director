import React, { useState, useEffect } from 'react';
import {
  CheckCircle2,
  ArrowRight,
  Eye,
  Hash,
  Clock,
  Sparkles,
  Terminal,
  Copy,
  Check,
  ChevronDown,
  ChevronUp,
  LayoutGrid,
  Columns4,
  Maximize2,
  Scan,
  Ratio,
  AlertCircle,
  RefreshCw,
} from 'lucide-react';
import Modal from './ui/Modal';
import { resolveImageUrl } from '../services/apiClient';

import {
  parseAspectRatio,
  ASPECT_RATIO_PREVIEWS,
  ASPECT_RATIO_MASTERS,
  getBaseResolution,
  getMasterResolution,
} from '../constants/aspectRatios';

export {
  parseAspectRatio,
  ASPECT_RATIO_PREVIEWS,
  ASPECT_RATIO_MASTERS,
  getBaseResolution,
  getMasterResolution,
};

export default function BaselineSelector({
  baselines = [],
  selectedBaselineId,
  onSelectBaseline,
  onProceedToStudio,
  aspectRatio = null,
}) {
  const [zoomedImage, setZoomedImage] = useState(null);
  const [copiedPrompt, setCopiedPrompt] = useState(false);
  const [isPromptExpanded, setIsPromptExpanded] = useState(false);
  const [loadedIds, setLoadedIds] = useState({});
  const [failedIds, setFailedIds] = useState({});
  const [retryCounts, setRetryCounts] = useState({});

  // View settings: fitMode ('contain' | 'cover'), layoutMode ('auto' | '4' | '2')
  const [fitMode, setFitMode] = useState('contain');
  const [layoutMode, setLayoutMode] = useState('auto');

  const baselinesSignature = baselines.map((b) => `${b.id}:${b.image_url || ''}`).join('|');

  useEffect(() => {
    setLoadedIds({});
    setFailedIds({});
    setRetryCounts({});
  }, [baselinesSignature]);

  if (!baselines || baselines.length === 0) {
    return null;
  }

  const activeBaseline = baselines.find((b) => b.id === selectedBaselineId) || baselines[0];
  const activeBaselinePrompt = activeBaseline?.compiled_prompt || activeBaseline?.prompt || '';

  // Determine current active aspect ratio
  const activeRatioStr =
    activeBaseline?.aspect_ratio ||
    baselines.find((b) => b.aspect_ratio)?.aspect_ratio ||
    aspectRatio ||
    '2:3';
  const currentRatioInfo = parseAspectRatio(activeRatioStr);

  // Compute effective columns: if auto, 9:16/vertical uses 4 columns so all 4 fit on screen side-by-side
  const effectiveColumns =
    layoutMode === 'auto'
      ? currentRatioInfo.orientation === 'vertical' && baselines.length === 4
        ? 4
        : 2
      : parseInt(layoutMode, 10) || 2;

  const handleCopyPrompt = async () => {
    if (!activeBaselinePrompt) return;
    try {
      await navigator.clipboard.writeText(activeBaselinePrompt);
      setCopiedPrompt(true);
      setTimeout(() => setCopiedPrompt(false), 2000);
    } catch (err) {
      console.error('Failed to copy prompt to clipboard', err);
    }
  };

  const handleImageLoad = (id) => {
    setLoadedIds((prev) => ({ ...prev, [id]: true }));
    setFailedIds((prev) => {
      if (!prev[id]) return prev;
      const next = { ...prev };
      delete next[id];
      return next;
    });
  };

  const handleImageError = (id) => {
    setFailedIds((prev) => ({ ...prev, [id]: true }));
  };

  const handleRetryImage = (e, id) => {
    e.stopPropagation();
    setFailedIds((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    setLoadedIds((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    setRetryCounts((prev) => ({ ...prev, [id]: (prev[id] || 0) + 1 }));
  };

  return (
    <div className="baseline-selector-container">
      <div className="baseline-header">
        <div>
          <div className="baseline-badge">
            <Sparkles size={14} />
            <span>Step 1 Complete</span>
          </div>
          <h2 className="baseline-title">Select Foundation Baseline Candidate</h2>
          <p className="baseline-subtitle">
            Choose 1 of the {baselines.length} rendered candidate seeds to lock as your visual foundation for fine-tuning.
          </p>
        </div>

        <button
          type="button"
          className="btn-primary baseline-proceed-btn"
          onClick={() => onProceedToStudio && onProceedToStudio(activeBaseline)}
          disabled={!activeBaseline}
        >
          <span>Select & Launch Visual Graph Studio</span>
          <ArrowRight size={16} />
        </button>
      </div>

      {/* Grid Controls: View Layout, Fit/Fill Toggle & Dynamic Aspect Ratio Badge */}
      <div className="baseline-controls-bar">
        <div className="baseline-controls-left">
          <div className="baseline-aspect-indicator" title={`Current aspect ratio: ${currentRatioInfo.label}`}>
            <Ratio size={14} className="text-accent" />
            <span className="baseline-aspect-text">
              Canvas: <strong>{currentRatioInfo.label}</strong> ({currentRatioInfo.orientation})
            </span>
          </div>
        </div>

        <div className="baseline-controls-right">
          {/* Fit vs Fill Frame Mode Toggle */}
          <div className="baseline-toggle-group" role="group" aria-label="Image Fit Mode">
            <button
              type="button"
              className={`baseline-toggle-btn ${fitMode === 'contain' ? 'active' : ''}`}
              onClick={() => setFitMode('contain')}
              title="Fit to Canvas (Full uncropped image)"
            >
              <Scan size={13} />
              <span>Fit (Full)</span>
            </button>
            <button
              type="button"
              className={`baseline-toggle-btn ${fitMode === 'cover' ? 'active' : ''}`}
              onClick={() => setFitMode('cover')}
              title="Fill Frame (Cover)"
            >
              <Maximize2 size={13} />
              <span>Fill</span>
            </button>
          </div>

          {/* 4-Columns vs 2x2 Layout Switcher */}
          {baselines.length > 2 && (
            <div className="baseline-toggle-group" role="group" aria-label="Grid Layout">
              <button
                type="button"
                className={`baseline-toggle-btn ${effectiveColumns === 4 ? 'active' : ''}`}
                onClick={() => setLayoutMode('4')}
                title="4-Column Side-by-Side View (Best for 9:16 vertical)"
              >
                <Columns4 size={13} />
                <span>4 Cols</span>
              </button>
              <button
                type="button"
                className={`baseline-toggle-btn ${effectiveColumns === 2 ? 'active' : ''}`}
                onClick={() => setLayoutMode('2')}
                title="2x2 Quadrant Grid View"
              >
                <LayoutGrid size={13} />
                <span>2×2 Grid</span>
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Dynamic Candidate Grid */}
      <div
        className={`baseline-grid baseline-grid-${effectiveColumns} ratio-${currentRatioInfo.orientation}`}
      >
        {baselines.map((baseline, index) => {
          const isSelected = baseline.id === (selectedBaselineId || activeBaseline?.id);
          const itemRatio = parseAspectRatio(baseline.aspect_ratio || activeRatioStr);
          const resolvedUrl = resolveImageUrl(baseline.image_url);
          const isLoaded = Boolean(loadedIds[baseline.id]);
          const isFailed = Boolean(failedIds[baseline.id]) || !resolvedUrl;
          const retryCount = retryCounts[baseline.id] || 0;

          return (
            <div
              key={baseline.id}
              className={`baseline-card ${isSelected ? 'baseline-card-selected' : ''}`}
              role="button"
              tabIndex={0}
              aria-pressed={isSelected}
              aria-label={`Select candidate #${index + 1}, Seed #${baseline.seed}`}
              onClick={() => onSelectBaseline && onSelectBaseline(baseline)}
              onKeyDown={(e) => {
                if (e.target !== e.currentTarget) return;
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSelectBaseline && onSelectBaseline(baseline);
                }
              }}
            >
              <div
                className="baseline-image-wrapper"
                style={{ aspectRatio: itemRatio.cssRatio }}
              >
                {!isFailed && !isLoaded && (
                  <div className="baseline-image-loading" aria-hidden="true">
                    <div className="generating-spinner" />
                    <span>Loading candidate #{index + 1}...</span>
                  </div>
                )}

                {isFailed ? (
                  <div className="baseline-image-error" role="alert">
                    <AlertCircle size={20} />
                    <span>Failed to load candidate preview</span>
                    {resolvedUrl && (
                      <button
                        type="button"
                        className="baseline-retry-btn"
                        onClick={(e) => handleRetryImage(e, baseline.id)}
                      >
                        <RefreshCw size={12} />
                        <span>Retry</span>
                      </button>
                    )}
                  </div>
                ) : (
                  <img
                    key={`${baseline.id}-${retryCount}`}
                    src={resolvedUrl}
                    alt={`Baseline candidate #${index + 1}`}
                    className="baseline-image"
                    style={{ objectFit: fitMode, opacity: isLoaded ? 1 : 0 }}
                    onLoad={() => handleImageLoad(baseline.id)}
                    onError={() => handleImageError(baseline.id)}
                  />
                )}

                <div className="baseline-overlay">
                  <button
                    type="button"
                    className="baseline-preview-btn"
                    onClick={(e) => {
                      e.stopPropagation();
                      setZoomedImage({
                        url: baseline.image_url,
                        seed: baseline.seed,
                        index: index + 1,
                        aspectRatio: itemRatio.label,
                        prompt: baseline.compiled_prompt || baseline.prompt,
                      });
                    }}
                    title="Zoom Preview (Uncropped 100%)"
                    aria-label={`Zoom preview candidate #${index + 1}`}
                  >
                    <Eye size={16} />
                  </button>
                </div>

                {isSelected && (
                  <div className="baseline-selected-badge">
                    <CheckCircle2 size={16} />
                    <span>Selected Baseline</span>
                  </div>
                )}
              </div>

              <div className="baseline-info-footer">
                <div className="baseline-seed-tag">
                  <Hash size={12} />
                  <span>Seed #{baseline.seed}</span>
                </div>
                <div className="baseline-time-tag">
                  <Clock size={12} />
                  <span>Candidate {index + 1}</span>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Baseline Full Prompt Submitted to API Inspector */}
      {activeBaselinePrompt && (
        <div className="baseline-prompt-panel">
          <div className="baseline-prompt-header">
            <div className="baseline-prompt-title-group">
              <Terminal size={14} className="text-accent" />
              <span className="baseline-prompt-title">Full Prompt Submitted to API (Candidate Foundation)</span>
              <span className="baseline-prompt-tag">Seed #{activeBaseline.seed}</span>
            </div>

            <div className="baseline-prompt-actions">
              <button
                type="button"
                className="btn-prompt-action"
                onClick={handleCopyPrompt}
                title="Copy Full Baseline Prompt"
              >
                {copiedPrompt ? (
                  <>
                    <Check size={12} className="text-success" />
                    <span className="text-success">Copied</span>
                  </>
                ) : (
                  <>
                    <Copy size={12} />
                    <span>Copy Prompt</span>
                  </>
                )}
              </button>

              <button
                type="button"
                className="btn-prompt-action"
                onClick={() => setIsPromptExpanded(!isPromptExpanded)}
                title={isPromptExpanded ? "Collapse" : "Expand"}
              >
                {isPromptExpanded ? (
                  <>
                    <ChevronUp size={12} />
                    <span>Collapse</span>
                  </>
                ) : (
                  <>
                    <ChevronDown size={12} />
                    <span>Expand</span>
                  </>
                )}
              </button>
            </div>
          </div>

          <div
            className={`baseline-prompt-content ${isPromptExpanded ? 'expanded' : 'collapsed'}`}
          >
            {activeBaselinePrompt}
          </div>
        </div>
      )}

      {/* Zoom Modal - Uncropped High-Res Preview */}
      <Modal
        isOpen={Boolean(zoomedImage)}
        onClose={() => setZoomedImage(null)}
        size="xl"
        closeAriaLabel="Close (Esc)"
        title={
          zoomedImage ? (
            <div className="modal-zoom-meta">
              <span className="modal-zoom-badge">
                Candidate {zoomedImage.index ? `#${zoomedImage.index}` : ''} • Seed #{zoomedImage.seed || 'N/A'}
              </span>
              {zoomedImage.aspectRatio && (
                <span className="modal-zoom-ratio-pill">
                  {zoomedImage.aspectRatio}
                </span>
              )}
            </div>
          ) : null
        }
        rawContent
      >
        {zoomedImage && (
          <div className="modal-zoom-body">
            <img
              src={resolveImageUrl(zoomedImage.url || zoomedImage)}
              alt="Zoomed baseline preview"
              className="zoomed-image"
            />
          </div>
        )}
      </Modal>
    </div>
  );
}
