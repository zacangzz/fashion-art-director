import React from 'react';
import {
  Sparkles,
  Activity,
  History as HistoryIcon,
  Eye,
  Cpu,
  LogOut,
  Users as UsersIcon,
  VenetianMask,
} from 'lucide-react';

const STUDIO_STEPS = [
  { id: 1, num: '01', label: 'Art Direction', requiresImage: false },
  { id: 2, num: '02', label: 'Adjust', requiresImage: true },
  { id: 3, num: '03', label: 'Scene', requiresImage: true },
  { id: 4, num: '04', label: 'Export', requiresImage: true },
];

export default function StudioHeader({
  currentStep,
  onSelectStep,
  hasActiveImage,
  visionModel,
  imagenModel,
  modelConfig,
  onVisionModelChange,
  onImagenModelChange,
  hasAdminAccess,
  historyCount,
  onOpenHistory,
  currentUser,
  userProfile,
  onOpenAdminModal,
  onSignOut,
}) {
  return (
    <header className="header">
      <div className="header-brand">
        <div className="header-logo" title="mise en scène">
          <Sparkles size={16} />
        </div>
        <span className="header-title">mise en scène</span>
      </div>

      {/* 4-Step Sequential Workflow Navigator */}
      <nav className="step-nav-bar" aria-label="Studio Workflow Steps">
        {STUDIO_STEPS.map((step) => (
          <button
            key={step.id}
            type="button"
            className={`step-nav-btn ${currentStep === step.id ? 'active' : ''}`}
            onClick={() => onSelectStep(step.id)}
            disabled={step.requiresImage && !hasActiveImage}
            aria-current={currentStep === step.id ? 'step' : undefined}
          >
            <span className="step-num">{step.num}</span>
            <span>{step.label}</span>
          </button>
        ))}
      </nav>

      {/* Header Model Selectors & Utilities */}
      <div className="header-actions">
        <div className="model-selectors-container">
          <div className="model-selector-chip" title="Vision Model for Analysis, Directing & Pin Grounding">
            <Eye size={13} className="text-accent shrink-0" aria-hidden="true" />
            <select
              className="model-select-input"
              value={visionModel}
              onChange={(e) => onVisionModelChange(e.target.value)}
              aria-label="Vision Model"
            >
              {modelConfig.available_vision_models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>

          <div className="model-selector-chip" title="Image Model for Baselines, Fine-Tuning, Refinement & Inpainting">
            <Cpu size={13} className="text-warning shrink-0" aria-hidden="true" />
            <select
              className="model-select-input"
              value={imagenModel}
              onChange={(e) => onImagenModelChange(e.target.value)}
              aria-label="Image Generation Model"
            >
              {modelConfig.available_imagen_models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="nav-utilities-container">
          {hasAdminAccess && (
            <a
              href="/telemetry"
              target="_blank"
              rel="noopener noreferrer"
              className="nav-utility-btn"
              title="Studio Observability, Telemetry & Logs"
              aria-label="Observability & Logs"
            >
              <Activity size={16} className="text-accent" aria-hidden="true" />
            </a>
          )}

          <button
            type="button"
            className="nav-utility-btn"
            onClick={onOpenHistory}
            title={`Lineage History (${historyCount})`}
            aria-label="Lineage History"
          >
            <HistoryIcon size={16} aria-hidden="true" />
          </button>

          {currentUser && (
            <div className="user-nav-group">
              {hasAdminAccess && (
                <button
                  type="button"
                  onClick={onOpenAdminModal}
                  className="admin-nav-btn"
                  title="Studio Whitelist & Team Management"
                  aria-label="Studio Whitelist"
                >
                  <UsersIcon size={13} />
                  <span>Admin</span>
                </button>
              )}

              <div
                className={`user-profile-chip ${userProfile?.is_proxy ? 'user-profile-chip-proxy' : ''}`}
                title={
                  userProfile?.is_proxy
                    ? `Acting as ${userProfile.display_name || userProfile.email} (Proxied by ${userProfile.proxied_by?.email || 'Admin'})`
                    : `Signed in as ${currentUser.email || currentUser.displayName || 'User'}`
                }
              >
                <div className="user-profile-avatar">
                  {userProfile?.is_proxy ? (
                    <VenetianMask size={13} className="text-warning" aria-hidden="true" />
                  ) : (
                    (currentUser.email || currentUser.displayName || 'U')[0]
                  )}
                </div>
                <span className="user-profile-name">
                  {userProfile?.display_name || currentUser.displayName || currentUser.email?.split('@')[0]}
                </span>
                {userProfile?.is_proxy && (
                  <span className="proxy-pill-tag">Proxy</span>
                )}
              </div>

              <button
                type="button"
                onClick={onSignOut}
                className="nav-utility-btn text-error"
                title="Sign Out"
                aria-label="Sign Out"
              >
                <LogOut size={14} />
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
