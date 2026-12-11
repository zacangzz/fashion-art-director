import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { useModelConfig } from './useModelConfig';
import * as apiClient from '../services/apiClient';

describe('useModelConfig', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('initializes with Gemini 4 Hydrogen and Nano Banana 3 defaults', () => {
    const { result } = renderHook(() => useModelConfig());

    expect(result.current.visionModel).toBe('gemini-4-hydrogen');
    expect(result.current.imagenModel).toBe('gemini-nano-banana-3');
    expect(result.current.modelConfig.available_vision_models).toEqual([
      'gemini-4-hydrogen',
      'gemini-3.5-flash-lite',
    ]);
    expect(result.current.modelConfig.available_imagen_models).toEqual([
      'gemini-nano-banana-3',
      'gemini-nano-banana-2.1',
      'gemini-3-pro-image',
      'gemini-3.1-flash-lite-image',
    ]);
  });

  it('resets stale localStorage model selections when removed from available models', async () => {
    localStorage.setItem('studio_vision_model', 'gemini-3.7-flash');
    localStorage.setItem('studio_imagen_model', 'gemini-3.1-flash-image');

    vi.spyOn(apiClient, 'fetchModelConfig').mockResolvedValue({
      available_vision_models: ['gemini-4-hydrogen', 'gemini-3.5-flash-lite'],
      available_imagen_models: ['gemini-nano-banana-3', 'gemini-nano-banana-2.1'],
      default_vision_model: 'gemini-4-hydrogen',
      default_imagen_model: 'gemini-nano-banana-3',
    });

    const { result } = renderHook(() => useModelConfig());

    await act(async () => {
      await result.current.loadModelConfig();
    });

    await waitFor(() => {
      expect(result.current.visionModel).toBe('gemini-4-hydrogen');
      expect(result.current.imagenModel).toBe('gemini-nano-banana-3');
    });
    expect(localStorage.getItem('studio_vision_model')).toBe('gemini-4-hydrogen');
    expect(localStorage.getItem('studio_imagen_model')).toBe('gemini-nano-banana-3');
  });
});
