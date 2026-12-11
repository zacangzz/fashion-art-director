import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Sparkles, AlertCircle, X } from 'lucide-react';

import { getBaseResolution } from './components/BaselineSelector';
import StudioHeader from './components/StudioHeader';
import Step1ArtDirection from './components/Step1ArtDirection';
import Step2AdjustWorkspace from './components/Step2AdjustWorkspace';
import Step3SceneWorkspace from './components/Step3SceneWorkspace';
import ExportStudio from './components/ExportStudio';
import HistoryDrawer from './components/HistoryDrawer';
import ComparisonModal from './components/ComparisonModal';
import AuthPortal from './components/AuthPortal';
import AdminPortalModal from './components/AdminPortalModal';
import ProxyBanner from './components/ProxyBanner';
import WorkflowToolbar from './components/WorkflowToolbar';
import { useAuth } from './contexts/AuthContext';
import { compileModularPrompt } from './utils/promptCompiler';

import { useModelConfig } from './hooks/useModelConfig';
import { useMoodboardAnalysis } from './hooks/useMoodboardAnalysis';
import { useRefinementStudio } from './hooks/useRefinementStudio';
import { useWardrobeComposer } from './hooks/useWardrobeComposer';
import { usePropComposer } from './hooks/usePropComposer';
import { useLineageHistory } from './hooks/useLineageHistory';

export default function App() {
  const { currentUser, userProfile, loading, signOutUser } = useAuth();
  const [isAdminModalOpen, setIsAdminModalOpen] = useState(false);
  const [currentStep, setCurrentStep] = useState(1);
  const [adjustSubMode, setAdjustSubMode] = useState('refinement');
  const [sceneSubMode, setSceneSubMode] = useState('wardrobe');
  const [errorMessage, setErrorMessage] = useState(null);
  const [activeAspectRatio, setActiveAspectRatio] = useState('1:1');
  const [sharedBaseline, setSharedBaseline] = useState(null);
  const loadedIdentityRef = useRef(null);

  const { modelConfig, visionModel, imagenModel, loadModelConfig, handleVisionModelChange, handleImagenModelChange } = useModelConfig();

  const refinement = useRefinementStudio({
    imagenModel,
    aspectRatio: activeAspectRatio,
    onAspectRatioChange: setActiveAspectRatio,
    activeBaseline: sharedBaseline,
    onError: setErrorMessage,
    onHistoryRefresh: () => historyHook.loadHistoryList(),
  });

  const activateStudioBaseline = useCallback(({ generationId, imageUrl, seed, compiledPrompt, aspectRatio, resolution, createdAt }) => {
    setActiveAspectRatio(aspectRatio);
    refinement.setActiveSeed(seed);
    refinement.setPreviousGenerationResult(null);
    refinement.setGenerationResult({
      generation_id: generationId,
      master_image_url: imageUrl,
      seed,
      compiled_prompt: compiledPrompt,
      aspect_ratio: aspectRatio,
      resolution: resolution || getBaseResolution(aspectRatio),
    });
    refinement.setConversationMessages([{
      role: 'baseline',
      prompt: compiledPrompt,
      generation_id: generationId,
      image_url: imageUrl,
      seed,
      created_at: createdAt || new Date().toISOString(),
      aspect_ratio: aspectRatio,
    }]);
    refinement.setConversationId(`conv_${generationId}`);
    setCurrentStep(2);
  }, [refinement.setActiveSeed, refinement.setPreviousGenerationResult, refinement.setGenerationResult, refinement.setConversationMessages, refinement.setConversationId]);

  const handleDirectPhotoReady = useCallback((response, effRatio) => {
    activateStudioBaseline({
      generationId: response.generation_id,
      imageUrl: response.image_url,
      seed: response.seed,
      compiledPrompt: response.compiled_prompt,
      aspectRatio: effRatio || response.aspect_ratio || activeAspectRatio || '1:1',
      resolution: response.resolution,
      createdAt: response.created_at,
    });
  }, [activeAspectRatio, activateStudioBaseline]);

  const moodboard = useMoodboardAnalysis({
    visionModel,
    imagenModel,
    aspectRatio: activeAspectRatio,
    onAspectRatioChange: setActiveAspectRatio,
    onError: setErrorMessage,
    onBaselineReady: (baseline) => {
      setSharedBaseline(baseline || null);
      if (baseline) {
        refinement.setActiveSeed(baseline.seed);
        if (baseline.aspect_ratio) setActiveAspectRatio(baseline.aspect_ratio);
      }
    },
    onDirectPhotoReady: handleDirectPhotoReady,
    onHistoryRefresh: () => historyHook.loadHistoryList(),
  });

  const historyHook = useLineageHistory({
    aspectRatio: activeAspectRatio,
    onAspectRatioChange: setActiveAspectRatio,
    setActiveSeed: refinement.setActiveSeed,
    setActiveBaseline: (baseline) => {
      moodboard.setActiveBaseline(baseline);
      setSharedBaseline(baseline || null);
    },
    setPreviousGenerationResult: refinement.setPreviousGenerationResult,
    setGenerationResult: refinement.setGenerationResult,
    setConversationId: refinement.setConversationId,
    setConversationMessages: refinement.setConversationMessages,
    setCurrentStep,
  });

  const handleProceedToStudio = useCallback((baseline) => {
    if (!baseline) {
      setCurrentStep(2);
      return;
    }
    moodboard.setActiveBaseline(baseline);
    setSharedBaseline(baseline);
    activateStudioBaseline({
      generationId: baseline.id,
      imageUrl: baseline.image_url,
      seed: baseline.seed,
      compiledPrompt: baseline.compiled_prompt || moodboard.masterPrompt || compileModularPrompt(moodboard.tagState.categories),
      aspectRatio: baseline.aspect_ratio || activeAspectRatio || '1:1',
      resolution: baseline.resolution,
      createdAt: baseline.created_at,
    });
  }, [activeAspectRatio, moodboard.setActiveBaseline, moodboard.masterPrompt, moodboard.tagState.categories, activateStudioBaseline]);

  const composerSharedDeps = {
    visionModel, imagenModel,
    aspectRatio: activeAspectRatio, onAspectRatioChange: setActiveAspectRatio,
    generationResult: refinement.generationResult, activeBaseline: moodboard.activeBaseline,
    activeSeed: refinement.activeSeed, seedMode: refinement.seedMode, conversationId: refinement.conversationId,
    setPreviousGenerationResult: refinement.setPreviousGenerationResult, setGenerationResult: refinement.setGenerationResult,
    setActiveSeed: refinement.setActiveSeed, setConversationId: refinement.setConversationId,
    setConversationMessages: refinement.setConversationMessages,
    onError: setErrorMessage, onHistoryRefresh: () => historyHook.loadHistoryList(),
  };

  const wardrobe = useWardrobeComposer(composerSharedDeps);
  const propsHook = usePropComposer(composerSharedDeps);

  // Load session data once per identity and reset transient studio state on proxy switch
  const activeIdentityKey = userProfile?.id || userProfile?.uid || currentUser?.uid || null;
  useEffect(() => {
    if (!currentUser || userProfile?.status !== 'approved' || !activeIdentityKey) {
      return;
    }
    const prevKey = loadedIdentityRef.current;
    if (prevKey && prevKey !== activeIdentityKey) {
      setCurrentStep(1);
      setAdjustSubMode('refinement');
      setSceneSubMode('wardrobe');
      setSharedBaseline(null);
      moodboard.setActiveBaseline(null);
      moodboard.setBaselines([]);
      moodboard.setMoodboardId(null);
      refinement.setGenerationResult(null);
      refinement.setPreviousGenerationResult(null);
      refinement.setConversationMessages([]);
      refinement.setConversationId(null);
      wardrobe.handleClearWardrobeAssignments();
      propsHook.handleClearPropAssignments();
    }
    loadedIdentityRef.current = activeIdentityKey;
    historyHook.loadHistoryList();
    if (!prevKey) {
      loadModelConfig();
    }
  }, [currentUser, userProfile?.status, activeIdentityKey]);

  const hasActiveImage = Boolean(
    refinement.generationResult?.master_image_url || moodboard.activeBaseline?.image_url
  );

  if (loading) {
    return (
      <div className="min-h-screen w-full flex flex-col items-center justify-center bg-[#07090e] text-slate-100 gap-4 font-sans select-none">
        <div className="p-4 rounded-3xl bg-gradient-to-tr from-cyan-500/20 via-slate-800 to-purple-500/20 border border-cyan-500/30 text-cyan-400 shadow-xl shadow-cyan-500/10">
          <Sparkles size={32} className="animate-spin" />
        </div>
        <div className="flex flex-col items-center gap-1">
          <span className="text-xs font-mono uppercase tracking-[0.25em] text-cyan-400 font-semibold">
            Fashion Art Director Studio
          </span>
          <span className="text-[11px] font-mono text-slate-500">
            Verifying security credentials & whitelist...
          </span>
        </div>
      </div>
    );
  }

  if (!currentUser || !userProfile || userProfile.status !== 'approved') {
    return <AuthPortal />;
  }

  const hasAdminAccess = Boolean(
    userProfile?.is_admin || userProfile?.is_proxy || userProfile?.real_user?.is_admin
  );

  const isToolbarDisabled = (
    refinement.isGenerating ||
    moodboard.isGeneratingBaselines ||
    moodboard.isAnalyzing ||
    wardrobe.isComposingWardrobe ||
    propsHook.isComposingProps ||
    refinement.isInpainting
  );

  return (
    <div className="app-container">
      <ProxyBanner onOpenAdminModal={() => setIsAdminModalOpen(true)} />

      <StudioHeader
        currentStep={currentStep} onSelectStep={setCurrentStep} hasActiveImage={hasActiveImage}
        visionModel={visionModel} imagenModel={imagenModel} modelConfig={modelConfig}
        onVisionModelChange={handleVisionModelChange} onImagenModelChange={handleImagenModelChange}
        hasAdminAccess={hasAdminAccess} historyCount={historyHook.history.length}
        onOpenHistory={() => historyHook.setIsHistoryOpen(true)}
        currentUser={currentUser} userProfile={userProfile}
        onOpenAdminModal={() => setIsAdminModalOpen(true)} onSignOut={signOutUser}
      />

      {errorMessage && (
        <div className="error-banner" role="alert">
          <div className="error-banner-content">
            <AlertCircle size={16} />
            <span>{errorMessage}</span>
          </div>
          <button type="button" className="error-banner-close" onClick={() => setErrorMessage(null)} aria-label="Close error alert">
            <X size={16} />
          </button>
        </div>
      )}

      <main className="studio-main-container">
        <WorkflowToolbar
          aspectRatio={activeAspectRatio} onAspectRatioChange={setActiveAspectRatio}
          showAdjustSubMode={currentStep === 2} adjustSubMode={adjustSubMode} onAdjustSubModeChange={setAdjustSubMode}
          showSceneSubMode={currentStep === 3} sceneSubMode={sceneSubMode} onSceneSubModeChange={setSceneSubMode}
          activeSeed={refinement.activeSeed} seedMode={refinement.seedMode} onSeedModeChange={refinement.setSeedMode}
          disabled={isToolbarDisabled}
        />

        {currentStep === 1 && (
          <Step1ArtDirection
            moodboard={moodboard}
            activeAspectRatio={activeAspectRatio}
            onAspectRatioChange={setActiveAspectRatio}
            onProceedToStudio={handleProceedToStudio}
          />
        )}

        {currentStep === 2 && (
          <Step2AdjustWorkspace
            adjustSubMode={adjustSubMode} onAdjustSubModeChange={setAdjustSubMode}
            activeAspectRatio={activeAspectRatio} imagenModel={imagenModel}
            refinement={refinement} activeBaseline={moodboard.activeBaseline}
            wardrobe={wardrobe} propAssignmentCount={propsHook.propAssignments.length}
            sceneSubMode={sceneSubMode}
            onOpenHistory={() => historyHook.setIsHistoryOpen(true)}
            onSwitchToScene={() => setCurrentStep(3)}
            onError={setErrorMessage}
          />
        )}

        {currentStep === 3 && (
          <Step3SceneWorkspace
            sceneSubMode={sceneSubMode} visionModel={visionModel}
            refinement={refinement} activeBaseline={moodboard.activeBaseline}
            wardrobe={wardrobe} propsHook={propsHook}
            onBackToAdjust={() => setCurrentStep(2)}
            onOpenHistory={() => historyHook.setIsHistoryOpen(true)}
          />
        )}

        {currentStep === 4 && (
          <ExportStudio
            generationResult={refinement.generationResult}
            activeBaseline={moodboard.activeBaseline}
            globalAspectRatio={activeAspectRatio}
            history={historyHook.history}
            onExportMasterPrepared={(result) => {
              refinement.setGenerationResult(result);
              historyHook.loadHistoryList();
            }}
          />
        )}
      </main>

      <HistoryDrawer
        isOpen={historyHook.isHistoryOpen} onClose={() => historyHook.setIsHistoryOpen(false)}
        history={historyHook.history} activeGenerationId={refinement.generationResult?.generation_id}
        onRestoreGeneration={historyHook.handleRestoreState}
        selectedForCompare={historyHook.selectedForCompare} onToggleCompare={historyHook.handleToggleCompare}
        onOpenCompareModal={() => historyHook.setIsCompareOpen(true)}
      />

      {historyHook.isCompareOpen && historyHook.compareVersionA && historyHook.compareVersionB && (
        <ComparisonModal
          isOpen={historyHook.isCompareOpen}
          onClose={() => historyHook.setIsCompareOpen(false)}
          versionA={historyHook.compareVersionA}
          versionB={historyHook.compareVersionB}
        />
      )}

      {isAdminModalOpen && (
        <AdminPortalModal isOpen={isAdminModalOpen} onClose={() => setIsAdminModalOpen(false)} />
      )}
    </div>
  );
}
