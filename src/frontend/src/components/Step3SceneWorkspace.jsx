import React from 'react';
import WardrobePanel from './WardrobePanel';
import PropsPanel from './PropsPanel';
import CanvasViewport from './CanvasViewport';

export default function Step3SceneWorkspace({
  sceneSubMode,
  visionModel,
  refinement,
  activeBaseline,
  wardrobe,
  propsHook,
  onBackToAdjust,
  onOpenHistory,
}) {
  const activeGenerationId = refinement.generationResult?.generation_id || activeBaseline?.id;
  const activeImageUrl = refinement.generationResult?.master_image_url || activeBaseline?.image_url || null;
  const beforeImageUrl = refinement.previousGenerationResult?.master_image_url || activeBaseline?.image_url || null;
  const baselineImageUrl = activeBaseline?.image_url || null;
  const hasPreviousNonBaseline = Boolean(
    refinement.previousGenerationResult &&
    refinement.previousGenerationResult.generation_id !== activeBaseline?.id
  );
  const isPropsMode = sceneSubMode === 'props';

  return (
    <div className="workspace-grid wardrobe-workspace-grid">
      <div className="workspace-left-column">
        {isPropsMode ? (
          <PropsPanel
            isOpen={true}
            onClose={onBackToAdjust}
            assignments={propsHook.propAssignments}
            onAddAssignment={propsHook.handleAddPropAssignment}
            onRemoveAssignment={propsHook.handleRemovePropAssignment}
            onRemoveAssignmentsByItemId={propsHook.handleRemovePropAssignmentsByItemId}
            onClearAssignments={propsHook.handleClearPropAssignments}
            onUpdatePropScale={propsHook.handleUpdatePropScale}
            onUpdatePropNotes={propsHook.handleUpdatePropNotes}
            onCompose={propsHook.handleComposeProps}
            isComposing={propsHook.isComposingProps}
            activeGenerationId={activeGenerationId}
            visionModel={visionModel}
          />
        ) : (
          <WardrobePanel
            isOpen={true}
            onClose={onBackToAdjust}
            assignments={wardrobe.wardrobeAssignments}
            onAddAssignment={wardrobe.handleAddWardrobeAssignment}
            onRemoveAssignment={wardrobe.handleRemoveWardrobeAssignment}
            onRemoveAssignmentsByItemId={wardrobe.handleRemoveWardrobeAssignmentsByItemId}
            onClearAssignments={wardrobe.handleClearWardrobeAssignments}
            onCompose={wardrobe.handleComposeWardrobe}
            isComposing={wardrobe.isComposingWardrobe}
            activeGenerationId={activeGenerationId}
            visionModel={visionModel}
          />
        )}
      </div>

      <div className="workspace-right-column">
        <div className="workspace-viewport-wrapper">
          <CanvasViewport
            imageUrl={activeImageUrl}
            beforeImageUrl={beforeImageUrl}
            baselineImageUrl={baselineImageUrl}
            beforeLabel={hasPreviousNonBaseline ? 'Previous Output' : 'Baseline'}
            afterLabel={isPropsMode ? 'Prop Output' : 'Wardrobe Output'}
            isGenerating={isPropsMode ? propsHook.isComposingProps : wardrobe.isComposingWardrobe}
            generationResult={refinement.generationResult}
            previousGenerationResult={refinement.previousGenerationResult}
            activeSeed={refinement.activeSeed}
            seedMode={refinement.seedMode}
            onOpenHistory={onOpenHistory}
            canGenerate={false}
            mode={isPropsMode ? 'props' : 'wardrobe'}
            wardrobeAssignments={wardrobe.wardrobeAssignments}
            onDropGarment={wardrobe.handleAddWardrobeAssignment}
            onRemovePin={wardrobe.handleRemoveWardrobeAssignment}
            onUpdatePinPosition={wardrobe.handleUpdateWardrobePosition}
            isWardrobeMode={!isPropsMode}
            propAssignments={propsHook.propAssignments}
            onDropProp={propsHook.handleAddPropAssignment}
            onUpdatePropBox={propsHook.handleUpdatePropBox}
            onRemovePropAssignment={propsHook.handleRemovePropAssignment}
            isPropsMode={isPropsMode}
          />
        </div>
      </div>
    </div>
  );
}
