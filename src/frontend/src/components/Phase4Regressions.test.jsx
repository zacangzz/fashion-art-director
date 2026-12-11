import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import ComparisonModal from './ComparisonModal';
import MoodboardUploader from './MoodboardUploader';
import ObservabilityPage from '../pages/ObservabilityPage';
import { formatSpendSGD } from '../utils/formatters';
import * as apiClient from '../services/apiClient';

const mockUseAuth = vi.fn();

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock('../services/apiClient', () => ({
  fetchGenerationRuns: vi.fn(),
  fetchTelemetryEvents: vi.fn(),
  fetchRequestTrace: vi.fn(),
  fetchTelemetryStats: vi.fn(),
  fetchSystemLogs: vi.fn(),
  fetchDatabaseSummary: vi.fn(),
  fetchDatabaseTableRecords: vi.fn(),
  resolveImageUrl: vi.fn((url) => url),
}));

describe('Phase 4 Regressions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseAuth.mockReturnValue({
      currentUser: { uid: 'user_1', email: 'user@example.com' },
      userProfile: { role: 'user', is_approved: true, is_admin: false },
      loading: false,
      isDevBypass: false,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('toggles ComparisonModal isOpen false -> true -> false without Rules of Hooks errors', () => {
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const versionA = {
      seed: 101,
      is_baseline: true,
      image_url: '/api/images/a.png',
      prompt: 'Portrait A',
      schema: { lighting: 'soft', palette: 'warm' },
    };
    const versionB = {
      seed: 102,
      is_baseline: false,
      image_url: '/api/images/b.png',
      prompt: 'Portrait B',
      schema: { lighting: 'hard', palette: 'warm' },
    };

    const { rerender } = render(
      <ComparisonModal
        isOpen={false}
        onClose={vi.fn()}
        versionA={versionA}
        versionB={versionB}
      />
    );

    expect(screen.queryByText(/Side-by-Side Split-Slider Diff/i)).not.toBeInTheDocument();

    rerender(
      <ComparisonModal
        isOpen={true}
        onClose={vi.fn()}
        versionA={versionA}
        versionB={versionB}
      />
    );

    expect(screen.getByText(/Side-by-Side Split-Slider Diff/i)).toBeInTheDocument();
    expect(screen.getByText(/lighting/i)).toBeInTheDocument();

    rerender(
      <ComparisonModal
        isOpen={false}
        onClose={vi.fn()}
        versionA={versionA}
        versionB={versionB}
      />
    );

    expect(screen.queryByText(/Side-by-Side Split-Slider Diff/i)).not.toBeInTheDocument();
    expect(consoleErrorSpy).not.toHaveBeenCalled();
  });

  it('blocks non-admin users on ObservabilityPage and makes zero telemetry API calls', () => {
    render(<ObservabilityPage />);

    expect(screen.getByText(/Access Denied — Administrator Required/i)).toBeInTheDocument();
    expect(
      screen.queryByText(/Studio Observability & System Intelligence/i)
    ).not.toBeInTheDocument();

    expect(apiClient.fetchTelemetryStats).not.toHaveBeenCalled();
    expect(apiClient.fetchGenerationRuns).not.toHaveBeenCalled();
    expect(apiClient.fetchTelemetryEvents).not.toHaveBeenCalled();
    expect(apiClient.fetchRequestTrace).not.toHaveBeenCalled();
    expect(apiClient.fetchSystemLogs).not.toHaveBeenCalled();
    expect(apiClient.fetchDatabaseSummary).not.toHaveBeenCalled();
    expect(apiClient.fetchDatabaseTableRecords).not.toHaveBeenCalled();
  });

  it('formats SGD currency cleanly for IEEE-754 boundary 0.14 and NaN', () => {
    expect(formatSpendSGD(0.14)).toBe('S$0.14');
    expect(formatSpendSGD(NaN)).toBe('S$0.00');
  });

  it('revokes MoodboardUploader object URLs on file change and unmount', () => {
    let urlSeq = 0;
    const createSpy = vi
      .spyOn(window.URL, 'createObjectURL')
      .mockImplementation(() => `blob:mock-${++urlSeq}`);
    const revokeSpy = vi
      .spyOn(window.URL, 'revokeObjectURL')
      .mockImplementation(() => {});

    const file1 = new File(['img-1'], 'ref1.png', { type: 'image/png' });
    const file2 = new File(['img-2'], 'ref2.png', { type: 'image/png' });

    const { rerender, unmount } = render(
      <MoodboardUploader
        files={[file1]}
        onFilesChange={vi.fn()}
        prompt=""
        onPromptChange={vi.fn()}
        onAnalyze={vi.fn()}
      />
    );

    expect(createSpy).toHaveBeenCalledTimes(1);
    expect(createSpy).toHaveBeenCalledWith(file1);
    expect(revokeSpy).not.toHaveBeenCalled();

    rerender(
      <MoodboardUploader
        files={[file2]}
        onFilesChange={vi.fn()}
        prompt=""
        onPromptChange={vi.fn()}
        onAnalyze={vi.fn()}
      />
    );

    expect(revokeSpy).toHaveBeenCalledWith('blob:mock-1');
    expect(createSpy).toHaveBeenCalledTimes(2);
    expect(createSpy).toHaveBeenCalledWith(file2);

    unmount();

    expect(revokeSpy).toHaveBeenCalledWith('blob:mock-2');
    expect(revokeSpy).toHaveBeenCalledTimes(2);
  });
});
