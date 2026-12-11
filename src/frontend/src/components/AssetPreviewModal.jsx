import React, { useState, useEffect, useCallback, useRef, useMemo, useId } from 'react';
import {
  X,
  ChevronLeft,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  Maximize2,
  Sparkles,
  Layers,
  Trash2,
  Image as ImageIcon,
  Split,
  Sliders,
  ShieldCheck,
  Coins,
} from 'lucide-react';
import Modal from './ui/Modal';
import Button from './ui/Button';
import { formatSpendSGD, formatTokens } from '../utils/formatters';
import { resolveImageUrl } from '../services/apiClient';

/**
 * Shared quality preview and detail inspector modal shell composed on ui/Modal.
 * Supports HD / Crop / Split / Source views, zoom/pan, pagination, and 2-step delete confirmation.
 */
export default function AssetPreviewModal({
  isOpen = false,
  onClose,
  items = [],
  initialItemId = null,
  badgeIcon,
  badgeTitle = 'Asset Quality Inspector',
  itemTypeLabel = 'item',
  categoryColors = {},
  defaultCategory = 'general',
  onAddAssignment,
  onDeleteItem,
  onUpdateItem,
  onUpscaleItem,
  upscaleErrorFallback = 'Failed to upscale asset.',
  primaryActionLabel = 'Add to Scene',
  primaryActionTitle,
  deleteButtonLabel,
  specsHeading = 'AI Material & Quality Specs',
  renderSpecs,
}) {
  const titleId = useId();
  const [selectedId, setSelectedId] = useState(initialItemId);
  const [viewMode, setViewMode] = useState('hd'); // 'hd', 'crop', 'split', 'source'
  const [splitPos, setSplitPos] = useState(50);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [panOffset, setPanOffset] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [panStart, setPanStart] = useState({ x: 0, y: 0 });
  const [copiedText, setCopiedText] = useState(false);
  const [isUpscalingCurrent, setIsUpscalingCurrent] = useState(false);
  const [upscaleError, setUpscaleError] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const stageRef = useRef(null);
  const wasOpenRef = useRef(false);
  const copyTimerRef = useRef(null);

  // Sync selectedId from initialItemId only when modal transitions from closed to open
  useEffect(() => {
    if (isOpen && !wasOpenRef.current) {
      setSelectedId(initialItemId ?? items[0]?.id ?? null);
    }
    wasOpenRef.current = isOpen;
  }, [isOpen, initialItemId, items]);

  const currentIndex = useMemo(() => {
    if (items.length === 0) return -1;
    if (selectedId) {
      const idx = items.findIndex((it) => it.id === selectedId);
      if (idx !== -1) return idx;
    }
    return 0;
  }, [items, selectedId]);

  const currentItem = currentIndex >= 0 ? items[currentIndex] : null;
  const currentItemId = currentItem?.id ?? null;
  const isUpscaled = Boolean(currentItem?.is_upscaled || currentItem?.upscale_status === 'completed');
  const hasUpscaledImage = Boolean(currentItem?.upscaled_image_url);
  const hasSourceImage = Boolean(currentItem?.source_image_url);

  // Reset transient state when switching items or opening/closing modal
  useEffect(() => {
    setZoomLevel(1);
    setPanOffset({ x: 0, y: 0 });
    setConfirmDelete(false);
    setUpscaleError(null);
  }, [currentItemId, isOpen]);

  // Default viewMode based on HD availability for the active item
  useEffect(() => {
    setViewMode(hasUpscaledImage ? 'hd' : 'crop');
  }, [currentItemId, hasUpscaledImage]);

  // Clean up clipboard feedback timer on unmount
  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  // Attach non-passive wheel listener so Ctrl/Cmd+wheel zoom can call preventDefault cleanly
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!isOpen || !currentItemId || !stageEl) return;

    const handleWheel = (e) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const delta = e.deltaY * -0.005;
        setZoomLevel((prev) => Math.min(Math.max(prev + delta, 0.5), 4));
      }
    };

    stageEl.addEventListener('wheel', handleWheel, { passive: false });
    return () => {
      stageEl.removeEventListener('wheel', handleWheel);
    };
  }, [isOpen, currentItemId]);

  const handlePrev = useCallback(() => {
    if (items.length <= 1) return;
    const prevIdx = currentIndex > 0 ? currentIndex - 1 : items.length - 1;
    setSelectedId(items[prevIdx].id);
  }, [items, currentIndex]);

  const handleNext = useCallback(() => {
    if (items.length <= 1) return;
    const nextIdx = currentIndex < items.length - 1 ? currentIndex + 1 : 0;
    setSelectedId(items[nextIdx].id);
  }, [items, currentIndex]);

  // Keyboard navigation (Escape is handled by ui/Modal)
  useEffect(() => {
    if (!isOpen || !currentItemId) return;

    const handleKeyDown = (e) => {
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.key === 'ArrowLeft') {
        handlePrev();
      } else if (e.key === 'ArrowRight') {
        handleNext();
      } else if (e.key === '+' || e.key === '=') {
        setZoomLevel((prev) => Math.min(prev + 0.25, 4));
      } else if (e.key === '-' || e.key === '_') {
        setZoomLevel((prev) => Math.max(prev - 0.25, 0.5));
      } else if (e.key === '0') {
        setZoomLevel(1);
        setPanOffset({ x: 0, y: 0 });
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, currentItemId, handlePrev, handleNext]);

  const handleMouseDown = (e) => {
    if (zoomLevel <= 1) return;
    setIsPanning(true);
    setPanStart({ x: e.clientX - panOffset.x, y: e.clientY - panOffset.y });
  };

  const handleMouseMove = (e) => {
    if (!isPanning || zoomLevel <= 1) return;
    setPanOffset({
      x: e.clientX - panStart.x,
      y: e.clientY - panStart.y,
    });
  };

  const handleMouseUp = () => {
    setIsPanning(false);
  };

  const handleCopyText = useCallback((text) => {
    if (!text) return;
    navigator.clipboard?.writeText(text);
    setCopiedText(true);
    if (copyTimerRef.current) {
      clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = setTimeout(() => setCopiedText(false), 2000);
  }, []);

  const handleManualUpscale = async () => {
    if (!currentItem || isUpscalingCurrent || !onUpscaleItem) return;
    try {
      setIsUpscalingCurrent(true);
      setUpscaleError(null);
      const res = await onUpscaleItem(currentItem.id);
      if (res && onUpdateItem) {
        onUpdateItem(res);
      }
    } catch (err) {
      setUpscaleError(err.message || upscaleErrorFallback);
    } finally {
      setIsUpscalingCurrent(false);
    }
  };

  const modalOpen = Boolean(isOpen && currentItem);

  const catColor = currentItem
    ? categoryColors[currentItem.category] || categoryColors[defaultCategory] || '#2563eb'
    : '#2563eb';
  const hdImageUrl = currentItem ? (currentItem.upscaled_image_url || currentItem.image_url) : '';
  const cropImageUrl = currentItem ? currentItem.image_url : '';
  const sourceImageUrl = currentItem ? currentItem.source_image_url : '';
  const tokenCount = currentItem
    ? (currentItem.tokens ?? currentItem.token_usage?.total_tokens ?? currentItem.token_usage?.output_tokens ?? 0)
    : 0;
  const hasCost = currentItem
    ? (Number(currentItem.cost_sgd || 0) > 0 || Number(currentItem.cost_usd || 0) > 0)
    : false;
  const resolvedDeleteLabel =
    deleteButtonLabel || `Delete ${itemTypeLabel.charAt(0).toUpperCase() + itemTypeLabel.slice(1)}`;

  return (
    <Modal
      isOpen={modalOpen}
      onClose={onClose}
      showCloseButton={false}
      rawContent
      size="full"
      className="wardrobe-preview-modal-container"
      containerStyle={{ width: '1180px', maxWidth: '95vw', height: '86vh' }}
      aria-labelledby={titleId}
    >
      {currentItem && (
        <>
          {/* Header */}
          <div className="wardrobe-preview-header">
            <div className="wardrobe-preview-title-group">
              <div className="wardrobe-preview-badge">
                {badgeIcon}
                <span>{badgeTitle}</span>
              </div>
              <span
                className="garment-cat-pill"
                style={{ color: catColor, borderColor: `${catColor}40`, backgroundColor: `${catColor}15` }}
              >
                {currentItem.category || defaultCategory}
              </span>
              {isUpscaled ? (
                <span className="garment-preview-hd-pill">
                  <Sparkles size={11} />
                  <span>4K Ultra-HD Enhanced</span>
                </span>
              ) : (
                <span className="garment-preview-raw-pill">
                  <span>Original Crop</span>
                </span>
              )}
              {hasCost && (
                <span
                  className="garment-preview-cost-pill"
                  title={`API Generation Cost: ${formatSpendSGD(currentItem.cost_sgd, currentItem.cost_usd)} (${formatTokens(tokenCount)} tokens)`}
                >
                  <Coins size={11} />
                  <span>{formatSpendSGD(currentItem.cost_sgd, currentItem.cost_usd)}</span>
                </span>
              )}
            </div>

            <div className="wardrobe-preview-nav-actions">
              {items.length > 1 && (
                <div className="wardrobe-preview-pagination">
                  <button
                    type="button"
                    className="btn-icon-subtle"
                    onClick={handlePrev}
                    title={`Previous ${itemTypeLabel} (Arrow Left)`}
                    aria-label={`Previous ${itemTypeLabel}`}
                  >
                    <ChevronLeft size={16} />
                  </button>
                  <span className="pagination-text">
                    {currentIndex + 1} / {items.length}
                  </span>
                  <button
                    type="button"
                    className="btn-icon-subtle"
                    onClick={handleNext}
                    title={`Next ${itemTypeLabel} (Arrow Right)`}
                    aria-label={`Next ${itemTypeLabel}`}
                  >
                    <ChevronRight size={16} />
                  </button>
                </div>
              )}

              <button
                type="button"
                className="modal-close-btn"
                onClick={onClose}
                title="Close preview (Esc)"
                aria-label="Close modal"
              >
                <X size={18} />
              </button>
            </div>
          </div>

          {/* Modal Main Body */}
          <div className="wardrobe-preview-body">
            {/* Left Viewport / Image Canvas */}
            <div className="wardrobe-preview-viewport-section">
              {/* View Mode Bar */}
              <div className="preview-viewmode-bar">
                <div className="viewmode-toggle-group">
                  {hasUpscaledImage && (
                    <button
                      type="button"
                      className={`viewmode-btn ${viewMode === 'hd' ? 'active' : ''}`}
                      onClick={() => setViewMode('hd')}
                      title={`View AI-upscaled high-definition ${itemTypeLabel}`}
                    >
                      <Sparkles size={13} />
                      <span>HD Enhanced</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className={`viewmode-btn ${viewMode === 'crop' ? 'active' : ''}`}
                    onClick={() => setViewMode('crop')}
                    title="View original bounding box crop"
                  >
                    <ImageIcon size={13} />
                    <span>Original Crop</span>
                  </button>
                  {hasUpscaledImage && (
                    <button
                      type="button"
                      className={`viewmode-btn ${viewMode === 'split' ? 'active' : ''}`}
                      onClick={() => setViewMode('split')}
                      title="Interactive split-slider comparison between HD and Original"
                    >
                      <Split size={13} />
                      <span>Split Compare</span>
                    </button>
                  )}
                  {hasSourceImage && (
                    <button
                      type="button"
                      className={`viewmode-btn ${viewMode === 'source' ? 'active' : ''}`}
                      onClick={() => setViewMode('source')}
                      title={`View ${itemTypeLabel} highlighted on full source sheet`}
                    >
                      <Sliders size={13} />
                      <span>Source Sheet</span>
                    </button>
                  )}
                </div>

                {/* Zoom Controls */}
                <div className="preview-zoom-controls">
                  <button
                    type="button"
                    className="btn-zoom"
                    onClick={() => setZoomLevel((prev) => Math.max(prev - 0.25, 0.5))}
                    title="Zoom Out (-)"
                    aria-label="Zoom Out"
                  >
                    <ZoomOut size={13} />
                  </button>
                  <span className="zoom-percentage">{Math.round(zoomLevel * 100)}%</span>
                  <button
                    type="button"
                    className="btn-zoom"
                    onClick={() => setZoomLevel((prev) => Math.min(prev + 0.25, 4))}
                    title="Zoom In (+)"
                    aria-label="Zoom In"
                  >
                    <ZoomIn size={13} />
                  </button>
                  <button
                    type="button"
                    className="btn-zoom"
                    onClick={() => {
                      setZoomLevel(1);
                      setPanOffset({ x: 0, y: 0 });
                    }}
                    title="Reset Zoom (0)"
                    aria-label="Reset Zoom"
                  >
                    <Maximize2 size={13} />
                  </button>
                </div>
              </div>

              {/* Canvas Stage */}
              <div
                ref={stageRef}
                className={`preview-canvas-stage ${zoomLevel > 1 ? 'is-draggable' : ''}`}
                onMouseDown={handleMouseDown}
                onMouseMove={handleMouseMove}
                onMouseUp={handleMouseUp}
                onMouseLeave={handleMouseUp}
              >
                {viewMode === 'split' && hasUpscaledImage ? (
                  <div className="preview-split-viewport">
                    <img
                      src={resolveImageUrl(cropImageUrl)}
                      alt="Original Crop"
                      className="preview-split-img preview-original-img"
                      style={{
                        transform: `translate(${panOffset.x}px, ${panOffset.y}px) scale(${zoomLevel})`,
                      }}
                      draggable={false}
                    />

                    <div
                      className="preview-split-overlay"
                      style={{ clipPath: `inset(0 ${100 - splitPos}% 0 0)` }}
                    >
                      <img
                        src={resolveImageUrl(hdImageUrl)}
                        alt="HD Enhanced"
                        className="preview-split-img preview-hd-img"
                        style={{
                          transform: `translate(${panOffset.x}px, ${panOffset.y}px) scale(${zoomLevel})`,
                        }}
                        draggable={false}
                      />
                    </div>

                    <div
                      className="preview-split-handle"
                      style={{ left: `${splitPos}%` }}
                    >
                      <div className="preview-handle-line" />
                      <div className="preview-handle-circle">
                        <Split size={12} />
                      </div>
                    </div>

                    <input
                      type="range"
                      min="0"
                      max="100"
                      value={splitPos}
                      onChange={(e) => setSplitPos(Number(e.target.value))}
                      className="preview-slider-input"
                      aria-label="Compare HD Enhanced versus Original Crop"
                    />

                    <div className="preview-split-labels">
                      <span className="split-label left">HD Enhanced</span>
                      <span className="split-label right">Original Crop</span>
                    </div>
                  </div>
                ) : viewMode === 'source' && hasSourceImage ? (
                  <div className="preview-source-wrapper">
                    <img
                      src={resolveImageUrl(sourceImageUrl)}
                      alt="Source sheet"
                      className="preview-source-img"
                      style={{
                        transform: `translate(${panOffset.x}px, ${panOffset.y}px) scale(${zoomLevel})`,
                      }}
                      draggable={false}
                    />
                    {currentItem.bbox && currentItem.bbox.length === 4 && (
                      <div
                        className="preview-source-bbox-highlight"
                        style={{
                          top: `${currentItem.bbox[0] * 100}%`,
                          left: `${currentItem.bbox[1] * 100}%`,
                          height: `${(currentItem.bbox[2] - currentItem.bbox[0]) * 100}%`,
                          width: `${(currentItem.bbox[3] - currentItem.bbox[1]) * 100}%`,
                          transform: `translate(${panOffset.x}px, ${panOffset.y}px) scale(${zoomLevel})`,
                        }}
                      >
                        <span className="bbox-tag">{currentItem.label}</span>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="preview-single-wrapper">
                    <img
                      src={resolveImageUrl(viewMode === 'crop' ? cropImageUrl : hdImageUrl)}
                      alt={currentItem.label}
                      className="preview-garment-main-img"
                      style={{
                        transform: `translate(${panOffset.x}px, ${panOffset.y}px) scale(${zoomLevel})`,
                        cursor: zoomLevel > 1 ? (isPanning ? 'grabbing' : 'grab') : 'default',
                      }}
                      draggable={false}
                    />
                  </div>
                )}
              </div>
            </div>

            {/* Right Sidebar: Quality & Feature Inspector */}
            <div className="wardrobe-preview-inspector">
              {/* Title & Meta Info */}
              <div className="inspector-card-section">
                <h2 id={titleId} className="inspector-garment-title">
                  {currentItem.label}
                </h2>
                <div className="inspector-meta-row">
                  <span className="inspector-id-code">ID: {currentItem.id}</span>
                  {currentItem.created_at && (
                    <span className="inspector-date-code">
                      {new Date(currentItem.created_at).toLocaleDateString(undefined, {
                        month: 'short',
                        day: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </span>
                  )}
                </div>
              </div>

              {/* AI Quality & Specs */}
              <div className="inspector-specs-container">
                <div className="inspector-specs-header">
                  <ShieldCheck size={14} className="text-accent" />
                  <span>{specsHeading}</span>
                </div>

                {renderSpecs?.(currentItem, {
                  copiedText,
                  handleCopyText,
                  isUpscaled,
                })}

                {/* Upscale Resolution & Quality Status */}
                <div className="inspector-spec-item">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                    <span className="spec-label">Upscale Status</span>
                    {!isUpscaled && onUpscaleItem && (
                      <Button
                        variant="accent"
                        size="xs"
                        icon={
                          <Sparkles
                            size={12}
                            className={isUpscalingCurrent || currentItem.upscale_status === 'processing' ? 'animate-spin' : ''}
                          />
                        }
                        onClick={handleManualUpscale}
                        disabled={isUpscalingCurrent || currentItem.upscale_status === 'processing'}
                        title="Generate 4K studio AI enhancement"
                      >
                        {isUpscalingCurrent || currentItem.upscale_status === 'processing'
                          ? 'Enhancing...'
                          : 'Enhance to 4K Master'}
                      </Button>
                    )}
                  </div>
                  <div className="status-indicator-row" style={{ marginTop: '6px' }}>
                    {isUpscaled ? (
                      <span className="status-badge-success">
                        <Sparkles size={12} />
                        <span>4K Ultra-HD Enhanced</span>
                      </span>
                    ) : currentItem.upscale_status === 'processing' || isUpscalingCurrent ? (
                      <span className="status-badge-pending">
                        <Sparkles size={12} className="animate-spin" />
                        <span>Enhancing Details...</span>
                      </span>
                    ) : currentItem.upscale_status === 'failed' ? (
                      <span className="status-badge-neutral text-error">
                        <span>Upscale Failed (Click Enhance to retry)</span>
                      </span>
                    ) : (
                      <span className="status-badge-neutral">
                        <span>Standard Crop Resolution</span>
                      </span>
                    )}
                  </div>
                  {upscaleError && (
                    <div className="text-error" style={{ fontSize: '0.75rem', marginTop: '4px', fontFamily: 'var(--font-mono)' }} role="alert">
                      {upscaleError}
                    </div>
                  )}
                </div>

                {/* API Cost & Token Metrics */}
                {hasCost && (
                  <div className="inspector-spec-item highlight-emerald">
                    <span className="spec-label text-success">
                      <Coins size={12} /> API Generation Cost
                    </span>
                    <span className="spec-value text-success" style={{ fontFamily: 'var(--font-mono)' }}>
                      {formatSpendSGD(currentItem.cost_sgd, currentItem.cost_usd)} ({formatTokens(tokenCount)} tokens)
                    </span>
                  </div>
                )}
              </div>

              {/* Actions Footer */}
              <div className="inspector-actions-footer">
                <button
                  type="button"
                  className="btn-primary-glow"
                  onClick={() => {
                    onAddAssignment?.(currentItem, { x: 0.5, y: 0.5 });
                    onClose?.();
                  }}
                  title={primaryActionTitle || primaryActionLabel}
                >
                  <Layers size={15} />
                  <span>{primaryActionLabel}</span>
                </button>

                {onDeleteItem && (
                  confirmDelete ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <button
                        type="button"
                        className="btn-danger-outline flex-1"
                        onClick={(e) => {
                          onDeleteItem(e, currentItem.id);
                          setConfirmDelete(false);
                          onClose?.();
                        }}
                      >
                        <Trash2 size={14} />
                        <span>Confirm Delete</span>
                      </button>
                      <button
                        type="button"
                        className="btn-text-subtle"
                        onClick={() => setConfirmDelete(false)}
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="btn-danger-outline"
                      onClick={() => setConfirmDelete(true)}
                      title={`Remove this ${itemTypeLabel} from library`}
                    >
                      <Trash2 size={14} />
                      <span>{resolvedDeleteLabel}</span>
                    </button>
                  )
                )}
              </div>
            </div>
          </div>
        </>
      )}
    </Modal>
  );
}
