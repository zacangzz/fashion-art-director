import React, { useEffect, useRef, useState } from 'react';
import {
  Upload,
  X,
  FileText,
  Sparkles,
  MessageSquareText,
  Ratio,
  Image as ImageIcon,
  ArrowRight,
  CheckCircle2,
} from 'lucide-react';

import { Button, Badge, Select } from './ui';
import {
  ASPECT_RATIO_OPTIONS,
  detectClosestRatio,
} from '../constants/aspectRatios';

export { detectClosestRatio };

export default function MoodboardUploader({
  files = [],
  onFilesChange,
  prompt = '',
  onPromptChange,
  onAnalyze,
  isAnalyzing = false,
  onDirectPhotoUpload = null,
  isDirectUploading = false,
}) {
  const fileInputRef = useRef(null);
  const [isDragOver, setIsDragOver] = useState(false);
  const [uploadError, setUploadError] = useState(null);

  // Direct Photo Ingestion (Skip Art Direction) state
  const directFileInputRef = useRef(null);
  const [isDirectDragOver, setIsDirectDragOver] = useState(false);
  const [directFile, setDirectFile] = useState(null);
  const [directPreviewUrl, setDirectPreviewUrl] = useState(null);
  const [directDimensions, setDirectDimensions] = useState(null);
  const [detectedRatio, setDetectedRatio] = useState('1:1');
  const [chosenRatio, setChosenRatio] = useState('1:1');
  const [directUploadError, setDirectUploadError] = useState(null);
  const [filePreviewUrls, setFilePreviewUrls] = useState([]);

  useEffect(() => {
    const urls = files.map((file) =>
      file?.type === 'application/pdf' ? null : URL.createObjectURL(file)
    );
    setFilePreviewUrls(urls);
    return () => {
      urls.forEach((u) => {
        if (u) URL.revokeObjectURL(u);
      });
    };
  }, [files]);

  useEffect(() => {
    return () => {
      if (directPreviewUrl) {
        URL.revokeObjectURL(directPreviewUrl);
      }
    };
  }, [directPreviewUrl]);

  const handleDirectFileSelected = (file) => {
    setDirectUploadError(null);
    if (!file) return;

    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      setDirectUploadError('Only PNG, JPEG, and WebP images are supported.');
      return;
    }

    const preview = URL.createObjectURL(file);
    setDirectFile(file);
    setDirectPreviewUrl(preview);

    const img = new Image();
    img.onload = () => {
      const w = img.naturalWidth;
      const h = img.naturalHeight;
      setDirectDimensions({ width: w, height: h });
      const matchedRatio = detectClosestRatio(w, h);
      setDetectedRatio(matchedRatio);
      setChosenRatio(matchedRatio);
    };
    img.onerror = () => {
      setDirectDimensions(null);
      setDetectedRatio('1:1');
      setChosenRatio('1:1');
    };
    img.src = preview;
  };

  const handleClearDirectFile = (e) => {
    if (e && typeof e.stopPropagation === 'function') {
      e.stopPropagation();
    }
    if (directPreviewUrl) {
      URL.revokeObjectURL(directPreviewUrl);
    }
    setDirectFile(null);
    setDirectPreviewUrl(null);
    setDirectDimensions(null);
    setDirectUploadError(null);
    if (directFileInputRef.current) {
      directFileInputRef.current.value = '';
    }
  };

  const handleProceedDirectUpload = async () => {
    if (!directFile || !onDirectPhotoUpload) return;
    try {
      await onDirectPhotoUpload(directFile, chosenRatio);
    } catch (err) {
      setDirectUploadError(err.message || 'Failed to upload photo.');
    }
  };

  const handleFilesAdded = (incomingFiles) => {
    setUploadError(null);
    const validFiles = Array.from(incomingFiles).filter((f) =>
      ['image/png', 'image/jpeg', 'image/webp', 'application/pdf'].includes(f.type)
    );

    if (validFiles.length !== incomingFiles.length) {
      setUploadError('Only PNG, JPEG, WebP, and PDF files are allowed.');
    }

    const merged = [...files, ...validFiles];
    if (merged.length > 5) {
      setUploadError('Maximum of 5 files can be analyzed at once.');
    }

    onFilesChange(merged.slice(0, 5));
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragOver(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFilesAdded(e.dataTransfer.files);
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    setIsDragOver(true);
  };

  const handleDragLeave = () => {
    setIsDragOver(false);
  };

  const handleRemoveFile = (index) => {
    const updated = files.filter((_, i) => i !== index);
    onFilesChange(updated);
  };

  const handleAnalyzeClick = () => {
    if (onAnalyze) {
      onAnalyze(prompt);
    }
  };

  return (
    <div className="step-1-uploader-column">
      {/* Primary Card: Moodboard Ingestion */}
      <div className="moodboard-uploader-card">
        <div className="card-header">
          <div className="card-title-group">
            <Upload size={16} className="text-accent" />
            <span className="card-title">Moodboard Ingestion</span>
          </div>
          <Badge variant="neutral" size="sm">{files.length}/5 files</Badge>
        </div>

        {/* Drag & Drop Zone */}
        <div
          className={`dropzone ${isDragOver ? 'dropzone-active' : ''}`}
          onDrop={handleDrop}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onClick={() => fileInputRef.current?.click()}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              fileInputRef.current?.click();
            }
          }}
          role="button"
          tabIndex={0}
          aria-label="Upload 1 to 5 moodboard reference images or PDFs"
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept="image/png,image/jpeg,image/webp,application/pdf"
            style={{ display: 'none' }}
            onChange={(e) => {
              if (e.target.files) handleFilesAdded(e.target.files);
              e.target.value = '';
            }}
          />

          <div className="dropzone-icon">
            <Upload size={28} />
          </div>
          <p className="dropzone-text">
            Drop 1–5 reference images or PDFs here, or <span>browse</span>
          </p>
          <p className="dropzone-hint">Supports PNG, JPG, WebP & PDF specifications</p>
        </div>

        {uploadError && <div className="error-chip" role="alert">{uploadError}</div>}

        {/* File Previews */}
        {files.length > 0 && (
          <div className="file-preview-grid">
            {files.map((file, idx) => {
              const isPdf = file.type === 'application/pdf';
              const previewUrl = isPdf ? null : filePreviewUrls[idx];

              return (
                <div key={`${file.name}-${idx}`} className="file-preview-item">
                  {isPdf ? (
                    <div className="pdf-preview-box">
                      <FileText size={20} />
                      <span className="file-name">{file.name}</span>
                    </div>
                  ) : previewUrl ? (
                    <img src={previewUrl} alt={file.name} className="image-preview-thumb" />
                  ) : null}

                  <button
                    type="button"
                    className="file-remove-btn"
                    onClick={(e) => {
                      e.stopPropagation();
                      handleRemoveFile(idx);
                    }}
                    title="Remove file"
                    aria-label={`Remove ${file.name}`}
                  >
                    <X size={12} />
                  </button>
                </div>
              );
            })}
          </div>
        )}

        {/* Creative Baseline & Tone Prompt (Required) */}
        <div className="baseline-prompt-section">
          <div className="baseline-prompt-header">
            <div className="baseline-prompt-title-group">
              <MessageSquareText size={14} className="text-accent" />
              <label htmlFor="baseline-prompt-input" className="baseline-prompt-label">
                Starting Scene Prompt <span style={{ color: '#ef4444' }}>*</span>
              </label>
            </div>
            <Badge variant={!prompt.trim() ? 'danger' : 'success'} size="xs">
              {!prompt.trim() ? 'Required' : 'Ready'}
            </Badge>
          </div>
          <textarea
            id="baseline-prompt-input"
            className="baseline-prompt-textarea"
            rows={3}
            value={prompt}
            onChange={(e) => onPromptChange && onPromptChange(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !e.nativeEvent?.isComposing) {
                if (files.length > 0 && prompt.trim() && !isAnalyzing) {
                  e.preventDefault();
                  handleAnalyzeClick();
                }
              }
            }}
            placeholder="Enter the required starting scene direction, characters, mood, setting, lighting, and style overrides (e.g. 'A high-fashion editorial portrait in a sunlit modernist villa with tailored neutral wardrobe and warm film tones')..."
            disabled={isAnalyzing}
            required
          />
          <div className="baseline-prompt-hint">
            {!prompt.trim() ? (
              <span className="text-warning" style={{ fontWeight: 500 }}>
                * Please provide a starting prompt. The vision model will analyze your uploaded references with this prompt to extract visual levers and synthesize the Master Prompt.
              </span>
            ) : (
              <span>
                The AI Vision Director will analyze your moodboard references together with this prompt to synthesize the Master Generation Prompt and 9-category visual levers for your review.
              </span>
            )}
          </div>
        </div>

        {/* Primary Action Button */}
        <Button
          variant="primary"
          size="md"
          fullWidth
          onClick={handleAnalyzeClick}
          disabled={files.length === 0 || !prompt.trim() || isAnalyzing}
          loading={isAnalyzing}
          icon={<Sparkles size={16} />}
          style={{ marginTop: '4px' }}
        >
          {isAnalyzing
            ? 'Analyzing Moodboard & Synthesizing Levers...'
            : files.length === 0
            ? 'Upload 1–5 Reference Files to Begin'
            : !prompt.trim()
            ? 'Enter Starting Prompt to Analyze'
            : 'Analyze Moodboard'}
        </Button>
      </div>

      {/* Secondary Card: Skip Art Direction — Direct Photo Ingestion */}
      <div className="direct-upload-card">
        <div className="card-header">
          <div className="card-title-group">
            <ImageIcon size={16} className="text-accent" />
            <span className="card-title">Direct Photo Ingestion</span>
          </div>
          <Badge variant="primary" dot>Skip Art Direction</Badge>
        </div>

        <p className="direct-upload-description">
          Already have a starting image or high-res photo? Upload it here to skip moodboard direction and jump straight into <strong>Step 2 (Adjust Studio)</strong>.
        </p>

        {!directFile ? (
          <div
            className={`dropzone direct-dropzone ${isDirectDragOver ? 'dropzone-active' : ''}`}
            onDrop={(e) => {
              e.preventDefault();
              setIsDirectDragOver(false);
              if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                handleDirectFileSelected(e.dataTransfer.files[0]);
              }
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setIsDirectDragOver(true);
            }}
            onDragLeave={() => setIsDirectDragOver(false)}
            onClick={() => directFileInputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                directFileInputRef.current?.click();
              }
            }}
            role="button"
            tabIndex={0}
            aria-label="Upload a direct photo to skip moodboard direction"
          >
            <input
              ref={directFileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              style={{ display: 'none' }}
              onChange={(e) => {
                if (e.target.files && e.target.files.length > 0) {
                  handleDirectFileSelected(e.target.files[0]);
                }
                e.target.value = '';
              }}
            />
            <div className="dropzone-icon">
              <Upload size={24} className="text-accent" />
            </div>
            <p className="dropzone-text">
              Drop 1 photo here, or <span>browse</span>
            </p>
            <p className="dropzone-hint">PNG, JPG or WebP (Full Master Resolution)</p>
          </div>
        ) : (
          <div className="direct-preview-container">
            <div className="direct-preview-card">
              <div className="direct-preview-image-box">
                <img src={directPreviewUrl} alt="Uploaded direct photo" className="direct-preview-thumb" />
                <button
                  type="button"
                  className="file-remove-btn"
                  onClick={handleClearDirectFile}
                  title="Remove uploaded image"
                  disabled={isDirectUploading}
                >
                  <X size={12} />
                </button>
              </div>

              <div className="direct-preview-meta">
                <div className="direct-meta-name" title={directFile.name}>
                  {directFile.name}
                </div>
                <div className="direct-meta-specs">
                  <span>
                    {directDimensions
                      ? `${directDimensions.width} × ${directDimensions.height} px`
                      : `${(directFile.size / (1024 * 1024)).toFixed(2)} MB`}
                  </span>
                  <span className="spec-bullet">•</span>
                  <Badge variant="primary" size="xs">
                    Detected: {detectedRatio}
                  </Badge>
                </div>

                <div className="direct-ratio-selector-row">
                  <span className="direct-ratio-label">Aspect Ratio:</span>
                  <Select
                    size="sm"
                    value={chosenRatio}
                    onChange={(e) => setChosenRatio(e.target.value)}
                    disabled={isDirectUploading}
                    options={ASPECT_RATIO_OPTIONS.map((opt) => ({
                      value: opt.id,
                      label: `${opt.name}${opt.id === detectedRatio ? ' (Auto-Detected)' : ''}`,
                    }))}
                    className="direct-ratio-select-field"
                  />
                </div>
              </div>
            </div>

            <Button
              variant="primary"
              size="md"
              fullWidth
              onClick={handleProceedDirectUpload}
              disabled={isDirectUploading}
              loading={isDirectUploading}
              iconRight={<ArrowRight size={16} />}
              className="direct-submit-btn"
            >
              {isDirectUploading
                ? 'Registering Photo & Initializing Studio...'
                : 'Skip Art Direction & Begin Refinement'}
            </Button>
          </div>
        )}

        {directUploadError && <div className="error-chip" style={{ marginTop: '8px' }}>{directUploadError}</div>}
      </div>
    </div>
  );
}


