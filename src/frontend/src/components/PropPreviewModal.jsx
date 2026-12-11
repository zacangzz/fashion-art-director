import React from 'react';
import {
  Palette,
  FileText,
  Box,
  Check,
} from 'lucide-react';
import { upscaleProp } from '../services/apiClient';
import { PROP_CATEGORY_COLORS } from '../constants/propCategories';
import AssetPreviewModal from './AssetPreviewModal';

/**
 * Prop Quality Inspector modal composed on AssetPreviewModal.
 */
export default function PropPreviewModal({
  isOpen = false,
  onClose,
  items = [],
  initialItemId = null,
  onAddAssignment,
  onDeleteItem,
  onUpdateItem,
}) {
  return (
    <AssetPreviewModal
      isOpen={isOpen}
      onClose={onClose}
      items={items}
      initialItemId={initialItemId}
      badgeIcon={<Box size={16} className="text-accent" />}
      badgeTitle="Prop Quality Inspector"
      itemTypeLabel="prop"
      categoryColors={PROP_CATEGORY_COLORS}
      defaultCategory="decor"
      onAddAssignment={onAddAssignment}
      onDeleteItem={onDeleteItem}
      onUpdateItem={onUpdateItem}
      onUpscaleItem={upscaleProp}
      upscaleErrorFallback="Failed to upscale prop."
      primaryActionLabel="Place Prop in Scene"
      deleteButtonLabel="Delete Prop"
      specsHeading="Material & Scene Context"
      renderSpecs={(currentItem, { copiedText, handleCopyText, isUpscaled }) => {
        const details = currentItem.extracted_details || {};
        return (
          <>
            {/* Resolution & Enhancement */}
            <div className="inspector-spec-item">
              <span className="spec-label">Resolution & Enhancement</span>
              <span className="spec-value">
                {currentItem.resolution || (isUpscaled ? '3840 × 2160' : 'Cropped Definition')}
                {' · '}
                {isUpscaled ? 'Gemini 3.1 4K AI Upscaler' : 'Auto-Crop'}
              </span>
            </div>

            {/* Material / Finish */}
            <div className="inspector-spec-item">
              <span className="spec-label">Material / Finish</span>
              <span className="spec-value">
                {details.material_finish || details.fabric_or_material || 'Natural / Studio finish'}
              </span>
            </div>

            {/* Placement Hint */}
            <div className="inspector-spec-item">
              <span className="spec-label">Placement Hint</span>
              <span className="spec-value">
                {details.placement_hint || 'Tabletop or floor standing'}
              </span>
            </div>

            {/* Scale Preset */}
            <div className="inspector-spec-item">
              <span className="spec-label">Scale Preset</span>
              <span className="spec-value" style={{ textTransform: 'capitalize' }}>
                {currentItem.scale_preset || 'Medium (0.30)'}
              </span>
            </div>

            {/* Color Palette Swatches */}
            {Array.isArray(details.color_palette) && details.color_palette.length > 0 && (
              <div className="inspector-spec-item">
                <div className="spec-header-with-action">
                  <span className="spec-label">
                    <Palette size={12} /> Identified Colors
                  </span>
                  {copiedText && (
                    <span className="text-success" style={{ fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                      <Check size={10} /> Copied
                    </span>
                  )}
                </div>
                <div className="spec-palette-row">
                  {details.color_palette.map((colorHex, idx) => (
                    <button
                      key={idx}
                      type="button"
                      className="palette-chip"
                      title={`Copy ${colorHex}`}
                      onClick={() => handleCopyText(colorHex)}
                    >
                      <span
                        className="prop-color-swatch"
                        style={{ backgroundColor: colorHex }}
                        aria-hidden="true"
                      />
                      <span>{colorHex}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Description & Features */}
            {details.details && (
              <div className="inspector-spec-item highlight-cyan">
                <span className="spec-label text-accent">
                  <FileText size={12} /> Description & Features
                </span>
                <span className="spec-value">{details.details}</span>
              </div>
            )}
          </>
        );
      }}
    />
  );
}
