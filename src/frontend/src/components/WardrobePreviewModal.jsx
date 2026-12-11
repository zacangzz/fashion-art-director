import React from 'react';
import {
  Tag,
  Palette,
  FileText,
  Check,
  Eye,
} from 'lucide-react';
import { upscaleGarment } from '../services/apiClient';
import AssetPreviewModal from './AssetPreviewModal';

const CATEGORY_COLORS = {
  outerwear: '#6d28d9',
  tops: '#0284c7',
  bottoms: '#c2410c',
  footwear: '#047857',
  accessories: '#be185d',
};

/**
 * Garment Quality Inspector modal composed on AssetPreviewModal.
 */
export default function WardrobePreviewModal({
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
      badgeIcon={<Eye size={16} className="text-accent" />}
      badgeTitle="Garment Quality Inspector"
      itemTypeLabel="garment"
      categoryColors={CATEGORY_COLORS}
      defaultCategory="tops"
      onAddAssignment={onAddAssignment}
      onDeleteItem={onDeleteItem}
      onUpdateItem={onUpdateItem}
      onUpscaleItem={upscaleGarment}
      upscaleErrorFallback="Failed to upscale garment."
      primaryActionLabel="Pin & Swap onto Subject"
      primaryActionTitle="Add garment to composition queue"
      deleteButtonLabel="Delete Garment"
      specsHeading="AI Material & Quality Specs"
      renderSpecs={(currentItem, { copiedText, handleCopyText }) => {
        const details = currentItem.extracted_details || {};
        return (
          <>
            {/* Fabric & Material */}
            <div className="inspector-spec-item">
              <span className="spec-label">Fabric / Texture</span>
              <span className="spec-value">
                {details.fabric_texture || 'Standard garment weave'}
              </span>
            </div>

            {/* Garment Silhouette */}
            {details.garment_type && (
              <div className="inspector-spec-item">
                <span className="spec-label">Silhouette / Type</span>
                <span className="spec-value">{details.garment_type}</span>
              </div>
            )}

            {/* Color Palette */}
            <div className="inspector-spec-item">
              <span className="spec-label">Palette</span>
              <div className="spec-palette-row">
                {details.primary_color ? (
                  <div className="palette-chip" title={`Primary: ${details.primary_color}`}>
                    <Palette size={12} className="text-muted" />
                    <span>{details.primary_color}</span>
                  </div>
                ) : (
                  <span className="spec-value-muted">Auto-detected</span>
                )}
                {Array.isArray(details.secondary_colors) && details.secondary_colors.length > 0 && (
                  <div className="secondary-colors-wrap">
                    {details.secondary_colors.map((c, i) => (
                      <span key={i} className="palette-secondary-tag">
                        {c}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Hardware / Trims */}
            {details.hardware_and_details && (
              <div className="inspector-spec-item">
                <span className="spec-label">Hardware & Details</span>
                <span className="spec-value">{details.hardware_and_details}</span>
              </div>
            )}

            {/* Text / Typography Lock */}
            {details.has_text_or_logo && details.exact_text_content?.length > 0 && (
              <div className="inspector-spec-item highlight-cyan">
                <div className="spec-header-with-action">
                  <span className="spec-label text-cyan-400">
                    <FileText size={12} /> Exact Text Lock
                  </span>
                  <button
                    type="button"
                    className="btn-copy-tiny"
                    onClick={() => handleCopyText(details.exact_text_content.join(' '))}
                    title="Copy text to clipboard"
                  >
                    {copiedText ? <Check size={10} className="text-green-400" /> : 'Copy'}
                  </button>
                </div>
                <div className="exact-text-chips">
                  {details.exact_text_content.map((txt, i) => (
                    <span key={i} className="exact-text-tag">
                      {txt}
                    </span>
                  ))}
                </div>
                {details.logo_and_print_placement && (
                  <span className="placement-hint">
                    Placement: {details.logo_and_print_placement}
                  </span>
                )}
              </div>
            )}

            {/* Graphic Print & Motif */}
            {details.has_graphic_or_print && details.graphic_description && (
              <div className="inspector-spec-item highlight-purple">
                <span className="spec-label text-purple-400">
                  <Tag size={12} /> Graphic Artwork Lock
                </span>
                <span className="spec-value text-purple-200">
                  {details.graphic_description}
                </span>
                {details.logo_and_print_placement && (
                  <span className="placement-hint">
                    Placement: {details.logo_and_print_placement}
                  </span>
                )}
              </div>
            )}
          </>
        );
      }}
    />
  );
}
