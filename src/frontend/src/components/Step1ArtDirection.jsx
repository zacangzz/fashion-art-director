import React from 'react';
import { Sparkles, Layers } from 'lucide-react';
import MoodboardUploader from './MoodboardUploader';
import PromptReviewSection from './PromptReviewSection';
import BaselineSelector from './BaselineSelector';

export default function Step1ArtDirection({
  moodboard,
  activeAspectRatio,
  onAspectRatioChange,
  onProceedToStudio,
}) {
  const hasAnalysisState = Boolean(
    moodboard.moodboardId ||
    moodboard.masterPrompt ||
    (moodboard.tagState?.categories && Object.keys(moodboard.tagState.categories).length > 0)
  );

  return (
    <div className="step-1-layout">
      <MoodboardUploader
        files={moodboard.files}
        onFilesChange={moodboard.setFiles}
        prompt={moodboard.baselinePrompt}
        onPromptChange={moodboard.setBaselinePrompt}
        onAnalyze={moodboard.handleAnalyzeMoodboard}
        isAnalyzing={moodboard.isAnalyzing}
        aspectRatio={activeAspectRatio}
        onAspectRatioChange={onAspectRatioChange}
        onDirectPhotoUpload={moodboard.handleDirectPhotoUpload}
        isDirectUploading={moodboard.isDirectUploading}
      />

      <div className="step-1-right-column">
        {hasAnalysisState ? (
          <>
            <PromptReviewSection
              tagState={moodboard.tagState}
              onUpdateTagState={moodboard.setTagState}
              masterPrompt={moodboard.masterPrompt}
              onMasterPromptChange={moodboard.setMasterPrompt}
              aspectRatio={moodboard.aspectRatio}
              temperature={moodboard.temperature}
              onTemperatureChange={moodboard.setTemperature}
              conflicts={moodboard.promptConflicts}
              isCheckingConflicts={moodboard.isCheckingConflicts}
              onCheckConflicts={moodboard.handleCheckConflicts}
              isResyncing={moodboard.isResyncingPrompt || moodboard.isResyncingLevers}
              isResyncingPrompt={moodboard.isResyncingPrompt}
              onResyncPromptFromLevers={moodboard.handleResyncPromptFromLevers}
              isResyncingLevers={moodboard.isResyncingLevers}
              onResyncLeversFromPrompt={moodboard.handleResyncLeversFromPrompt}
              onResyncPrompt={moodboard.handleResyncPromptFromLevers}
              isGeneratingBaselines={moodboard.isGeneratingBaselines}
              onGenerateBaselines={moodboard.handleGenerateBaselines}
              hasBaselines={moodboard.baselines.length > 0}
            />

            {moodboard.baselines.length > 0 ? (
              <BaselineSelector
                baselines={moodboard.baselines}
                selectedBaselineId={moodboard.activeBaseline?.id}
                onSelectBaseline={moodboard.handleSelectBaseline}
                onProceedToStudio={onProceedToStudio}
                tagState={moodboard.tagState}
                aspectRatio={moodboard.aspectRatio}
              />
            ) : (
              <div className="baseline-selector-container">
                <div className="viewport-empty-placeholder" style={{ padding: '40px 20px' }}>
                  <Sparkles size={36} className="placeholder-icon text-accent" />
                  <div className="placeholder-title">Visual Direction & Levers Extracted</div>
                  <div className="placeholder-subtitle">
                    Review and customize your Master Prompt or visual levers above, then click <strong>"Generate 4 Baseline Candidates"</strong> to render candidate seeds across Google GenAI.
                  </div>
                </div>
              </div>
            )}
          </>
        ) : (
          <div className="baseline-selector-container">
            <div className="viewport-empty-placeholder" style={{ padding: '60px 20px' }}>
              <Layers size={48} className="placeholder-icon" />
              <div className="placeholder-title">Step 1: Moodboard Analysis & Foundation Setup</div>
              <div className="placeholder-subtitle">
                Upload 1–5 moodboard reference images or PDFs on the left, enter your starting scene prompt, and click <strong>"Analyze Moodboard"</strong> to synthesize your Director's Master Prompt and 9-category visual levers.
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
