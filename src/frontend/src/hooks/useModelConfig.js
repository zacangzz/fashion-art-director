import { useState, useCallback } from 'react';
import { fetchModelConfig } from '../services/apiClient';

/**
 * Hook for managing dynamic Google GenAI model configurations.
 */
export function useModelConfig() {
  const [modelConfig, setModelConfig] = useState({
    available_vision_models: ['gemini-4-hydrogen', 'gemini-3.5-flash-lite'],
    available_imagen_models: [
      'gemini-nano-banana-3',
      'gemini-nano-banana-2.1',
      'gemini-3-pro-image',
      'gemini-3.1-flash-lite-image',
    ],
    default_vision_model: 'gemini-4-hydrogen',
    default_imagen_model: 'gemini-nano-banana-3',
  });

  const [visionModel, setVisionModel] = useState(
    () => localStorage.getItem('studio_vision_model') || 'gemini-4-hydrogen'
  );
  const [imagenModel, setImagenModel] = useState(
    () => localStorage.getItem('studio_imagen_model') || 'gemini-nano-banana-3'
  );

  const loadModelConfig = useCallback(async () => {
    try {
      const cfg = await fetchModelConfig();
      if (cfg) {
        setModelConfig(cfg);
        const storedVision = localStorage.getItem('studio_vision_model');
        const storedImagen = localStorage.getItem('studio_imagen_model');
        const visionInvalid =
          !storedVision ||
          (Array.isArray(cfg.available_vision_models) &&
            !cfg.available_vision_models.includes(storedVision));
        const imagenInvalid =
          !storedImagen ||
          (Array.isArray(cfg.available_imagen_models) &&
            !cfg.available_imagen_models.includes(storedImagen));

        if (visionInvalid && cfg.default_vision_model) {
          setVisionModel(cfg.default_vision_model);
          if (storedVision) {
            localStorage.setItem('studio_vision_model', cfg.default_vision_model);
          }
        }
        if (imagenInvalid && cfg.default_imagen_model) {
          setImagenModel(cfg.default_imagen_model);
          if (storedImagen) {
            localStorage.setItem('studio_imagen_model', cfg.default_imagen_model);
          }
        }
      }
    } catch (err) {
      console.warn('Failed to load dynamic model configuration:', err);
    }
  }, []);

  const handleVisionModelChange = useCallback((model) => {
    setVisionModel(model);
    localStorage.setItem('studio_vision_model', model);
  }, []);

  const handleImagenModelChange = useCallback((model) => {
    setImagenModel(model);
    localStorage.setItem('studio_imagen_model', model);
  }, []);

  return {
    modelConfig,
    visionModel,
    imagenModel,
    loadModelConfig,
    handleVisionModelChange,
    handleImagenModelChange,
  };
}
