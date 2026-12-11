import React from 'react';
import CanvasStudio from './CanvasStudio';
import CanvasViewport from './CanvasViewport';
import RefinementChat from './RefinementChat';

export default function Step2AdjustWorkspace({
  adjustSubMode,
  onAdjustSubModeChange,
  activeAspectRatio,
  imagenModel,
  refinement,
  activeBaseline,
  wardrobe,
  propAssignmentCount,
  sceneSubMode,
  onOpenHistory,
  onSwitchToScene,
  onError,
}) {
  const activeImageUrl = refinement.generationResult?.master_image_url || activeBaseline?.image_url || null;
  const beforeImageUrl = refinement.previousGenerationResult?.master_image_url || activeBaseline?.image_url || null;
  const baselineImageUrl = activeBaseline?.image_url || null;
  const hasPreviousNonBaseline = Boolean(
    refinement.previousGenerationResult &&
    refinement.previousGenerationResult.generation_id !== activeBaseline?.id
  );

  if (adjustSubMode === 'canvas_inpaint' || adjustSubMode === 'adjust') {
    return (
      <div className="workspace-grid inpaint-workspace-grid">
        <div className="workspace-left-column">
          <CanvasStudio
            imageUrl={activeImageUrl}
            generationId={refinement.generationResult?.generation_id || activeBaseline?.id}
            activeSeed={refinement.activeSeed}
            aspectRatio={activeAspectRatio}
            imagenModel={imagenModel}
            onEditComplete={refinement.handleInpaintComplete}
            onSwitchToGraph={() => onAdjustSubModeChange('refinement')}
            onOpenHistory={onOpenHistory}
            isInpainting={refinement.isInpainting}
            setIsInpainting={refinement.setIsInpainting}
          />
        </div>

        <div className="workspace-right-column">
          <div className="workspace-viewport-wrapper">
            <CanvasViewport
              imageUrl={activeImageUrl}
              beforeImageUrl={beforeImageUrl}
              baselineImageUrl={baselineImageUrl}
              beforeLabel={hasPreviousNonBaseline ? 'Before Inpaint' : 'Baseline'}
              afterLabel="Inpainted Output"
              isGenerating={refinement.isInpainting}
              isInpaintMode={true}
              generationResult={refinement.generationResult}
              previousGenerationResult={refinement.previousGenerationResult}
              activeSeed={refinement.activeSeed}
              seedMode={refinement.seedMode}
              onOpenHistory={onOpenHistory}
              canGenerate={false}
              mode="canvas"
            />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="workspace-grid">
      <div className="workspace-left-column">
        <RefinementChat
          conversationMessages={refinement.conversationMessages}
          onSendRefinement={refinement.handleSendRefinement}
          isGenerating={refinement.isGenerating}
          activeSeed={refinement.activeSeed}
          seedMode={refinement.seedMode}
          onSeedModeChange={refinement.setSeedMode}
          onSeedChange={refinement.setActiveSeed}
          activeGenerationId={refinement.generationResult?.generation_id}
          onSelectMessage={refinement.handleSelectMessage}
          onToggleWardrobe={onSwitchToScene}
          isWardrobeOpen={false}
          assignmentCount={wardrobe.wardrobeAssignments.length + propAssignmentCount}
          sceneLabel={sceneSubMode === 'props' ? 'Props' : 'Wardrobe'}
          onError={onError}
        />
      </div>

      <div className="workspace-right-column">
        <div className="workspace-viewport-wrapper">
          <CanvasViewport
            imageUrl={activeImageUrl}
            beforeImageUrl={beforeImageUrl}
            baselineImageUrl={baselineImageUrl}
            beforeLabel={hasPreviousNonBaseline ? 'Previous Iteration' : 'Baseline'}
            afterLabel="Refined Output"
            isGenerating={refinement.isGenerating}
            generationResult={refinement.generationResult}
            previousGenerationResult={refinement.previousGenerationResult}
            activeSeed={refinement.activeSeed}
            seedMode={refinement.seedMode}
            onOpenHistory={onOpenHistory}
            canGenerate={false}
            mode="refinement"
            wardrobeAssignments={wardrobe.wardrobeAssignments}
            onDropGarment={wardrobe.handleAddWardrobeAssignment}
            onRemovePin={wardrobe.handleRemoveWardrobeAssignment}
            onUpdatePinPosition={wardrobe.handleUpdateWardrobePosition}
            isWardrobeMode={false}
          />
        </div>
      </div>
    </div>
  );
}
