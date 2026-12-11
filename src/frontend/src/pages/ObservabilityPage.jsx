import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  Activity,
  ArrowLeft,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Clock,
  Code2,
  Copy,
  Check,
  Terminal,
  Zap,
  Database,
  ShieldAlert,
  Coins,
  Cpu,
  X,
  PlayCircle,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { formatSpendSGD } from '../utils/formatters';
import {
  fetchGenerationRuns,
  fetchTelemetryEvents,
  fetchTelemetryStats,
  fetchSystemLogs,
  fetchDatabaseSummary,
  fetchDatabaseTableRecords,
  resolveImageUrl,
} from '../services/apiClient';
import RunsTab from '../components/observability/RunsTab';
import EventsTab from '../components/observability/EventsTab';
import LogsTab from '../components/observability/LogsTab';
import DatabaseTab from '../components/observability/DatabaseTab';
import Modal from '../components/ui/Modal';

const COMPONENT_TAG_CLASSES = {
  generation: 'obs-badge-generation',
  vision: 'obs-badge-vision',
  wardrobe: 'obs-badge-wardrobe',
  props: 'obs-badge-props',
  inpaint: 'obs-badge-inpaint',
  background: 'obs-badge-background',
  api: 'obs-badge-api',
};

const STAGE_COLORS = {
  vision: '#06b6d4',
  prompt: '#a855f7',
  generation: '#6366f1',
  props: '#14b8a6',
  wardrobe: '#f59e0b',
  inpaint: '#ec4899',
  background: '#10b981',
  api: '#64748b',
};

const formatDurationSec = (durationMs, digits = 2) => {
  const num = Number(durationMs);
  if (!Number.isFinite(num) || num < 0) {
    return `0.${'0'.repeat(digits)}s`;
  }
  return `${(num / 1000).toFixed(digits)}s`;
};

const formatTimestamp = (ts) => {
  if (!ts) return '—';
  try {
    const d = new Date(ts);
    return (
      d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) +
      ' ' +
      d.toLocaleDateString([], { month: 'short', day: 'numeric' })
    );
  } catch {
    return String(ts);
  }
};

export default function ObservabilityPage() {
  const { currentUser, userProfile, loading: isAuthLoading } = useAuth();
  const hasAdminAccess = Boolean(
    userProfile?.is_admin ||
    userProfile?.role === 'admin' ||
    userProfile?.real_user?.is_admin
  );

  const [activeTab, setActiveTab] = useState('runs');
  const [stats, setStats] = useState(null);
  const [copiedKey, setCopiedKey] = useState(null);
  const [loadError, setLoadError] = useState(null);

  // Tab 1: Generation Runs state
  const [runs, setRuns] = useState([]);
  const [totalRuns, setTotalRuns] = useState(0);
  const [selectedRun, setSelectedRun] = useState(null);
  const [isLoadingRuns, setIsLoadingRuns] = useState(false);
  const [runComponentFilter, setRunComponentFilter] = useState('all');
  const [runSearchQuery, setRunSearchQuery] = useState('');
  const [debouncedRunSearch, setDebouncedRunSearch] = useState('');
  const [runPageOffset, setRunPageOffset] = useState(0);
  const [activeTraceStep, setActiveTraceStep] = useState(null);
  const [previewImage, setPreviewImage] = useState(null);
  const runsPageSize = 30;

  // Tab 2: Audit Events state
  const [events, setEvents] = useState([]);
  const [totalEvents, setTotalEvents] = useState(0);
  const [selectedEvent, setSelectedEvent] = useState(null);
  const [isLoadingEvents, setIsLoadingEvents] = useState(false);
  const [eventComponentFilter, setEventComponentFilter] = useState('all');
  const [eventStatusFilter, setEventStatusFilter] = useState('all');
  const [eventSearchQuery, setEventSearchQuery] = useState('');
  const [debouncedEventSearch, setDebouncedEventSearch] = useState('');
  const [eventPageOffset, setEventPageOffset] = useState(0);
  const eventsPageSize = 50;

  // Tab 3: System Logs state
  const [logs, setLogs] = useState([]);
  const [logLinesCount] = useState(200);
  const [logLevelFilter, setLogLevelFilter] = useState('all');
  const [logSearch, setLogSearch] = useState('');
  const [autoRefreshLogs, setAutoRefreshLogs] = useState(false);
  const autoRefreshTimerRef = useRef(null);

  // Tab 4: Database Explorer state
  const [dbSummary, setDbSummary] = useState(null);
  const [selectedTable, setSelectedTable] = useState('generations');
  const [tableRecords, setTableRecords] = useState({ total: 0, rows: [] });
  const [dbPageOffset, setDbPageOffset] = useState(0);
  const [isLoadingDb, setIsLoadingDb] = useState(false);
  const [selectedDbRow, setSelectedDbRow] = useState(null);

  // Debounce search inputs to prevent excessive queries while typing
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedRunSearch(runSearchQuery.trim()), 250);
    return () => clearTimeout(timer);
  }, [runSearchQuery]);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedEventSearch(eventSearchQuery.trim()), 250);
    return () => clearTimeout(timer);
  }, [eventSearchQuery]);

  const loadStats = useCallback(async (signal) => {
    if (!hasAdminAccess) return;
    try {
      const statsRes = await fetchTelemetryStats({ signal });
      if (statsRes) {
        setStats(statsRes);
        setLoadError(null);
      }
    } catch (err) {
      if (err?.name === 'AbortError') return;
      console.warn('Could not load telemetry stats:', err);
      setLoadError(err.message || 'Failed to load telemetry metrics');
    }
  }, [hasAdminAccess]);

  const loadRuns = useCallback(async (signal) => {
    if (!hasAdminAccess) return;
    setIsLoadingRuns(true);
    try {
      const res = await fetchGenerationRuns({
        component: runComponentFilter !== 'all' ? runComponentFilter : undefined,
        search: debouncedRunSearch || undefined,
        limit: runsPageSize,
        offset: runPageOffset,
        signal,
      });

      const fetchedRuns = res?.runs || [];
      setRuns(fetchedRuns);
      setTotalRuns(res?.total || 0);

      if (fetchedRuns.length > 0) {
        setSelectedRun((prev) => {
          if (!prev) return fetchedRuns[0];
          const matched = fetchedRuns.find((r) => r.request_id === prev.request_id);
          return matched || fetchedRuns[0];
        });
      } else {
        setSelectedRun(null);
      }
    } catch (err) {
      if (err?.name === 'AbortError') return;
      console.error('Failed to load generation runs:', err);
      setLoadError(err.message || 'Failed to load generation runs');
    } finally {
      setIsLoadingRuns(false);
    }
  }, [hasAdminAccess, runComponentFilter, debouncedRunSearch, runPageOffset]);

  const loadEvents = useCallback(async (signal) => {
    if (!hasAdminAccess) return;
    setIsLoadingEvents(true);
    try {
      const res = await fetchTelemetryEvents({
        component: eventComponentFilter !== 'all' ? eventComponentFilter : undefined,
        status: eventStatusFilter !== 'all' ? eventStatusFilter : undefined,
        search: debouncedEventSearch || undefined,
        limit: eventsPageSize,
        offset: eventPageOffset,
        signal,
      });
      setEvents(res?.events || []);
      setTotalEvents(res?.total || 0);
    } catch (err) {
      if (err?.name === 'AbortError') return;
      console.error('Failed to load telemetry events:', err);
    } finally {
      setIsLoadingEvents(false);
    }
  }, [hasAdminAccess, eventComponentFilter, eventStatusFilter, debouncedEventSearch, eventPageOffset]);

  const loadLogs = useCallback(async (signal) => {
    if (!hasAdminAccess) return;
    try {
      const res = await fetchSystemLogs({
        lines: logLinesCount,
        level: logLevelFilter !== 'all' ? logLevelFilter : undefined,
        signal,
      });
      setLogs(res?.logs || []);
    } catch (err) {
      if (err?.name === 'AbortError') return;
      console.error('Failed to load logs:', err);
    }
  }, [hasAdminAccess, logLinesCount, logLevelFilter]);

  const loadDbSummary = useCallback(async (signal) => {
    if (!hasAdminAccess) return;
    try {
      const res = await fetchDatabaseSummary({ signal });
      setDbSummary(res?.tables || {});
    } catch (err) {
      if (err?.name === 'AbortError') return;
      console.error('Failed to load database summary:', err);
    }
  }, [hasAdminAccess]);

  const loadDbTable = useCallback(async (signal) => {
    if (!hasAdminAccess || !selectedTable) return;
    setIsLoadingDb(true);
    try {
      const res = await fetchDatabaseTableRecords(selectedTable, {
        limit: 25,
        offset: dbPageOffset,
        signal,
      });
      setTableRecords(res || { total: 0, rows: [] });
    } catch (err) {
      if (err?.name === 'AbortError') return;
      console.error(`Failed to load records for collection ${selectedTable}:`, err);
    } finally {
      setIsLoadingDb(false);
    }
  }, [hasAdminAccess, selectedTable, dbPageOffset]);

  useEffect(() => {
    if (isAuthLoading || !hasAdminAccess) return undefined;
    const controller = new AbortController();
    loadStats(controller.signal);
    return () => controller.abort();
  }, [isAuthLoading, hasAdminAccess, currentUser, loadStats]);

  useEffect(() => {
    if (isAuthLoading || !hasAdminAccess || activeTab !== 'runs') return undefined;
    const controller = new AbortController();
    loadRuns(controller.signal);
    return () => controller.abort();
  }, [isAuthLoading, hasAdminAccess, activeTab, loadRuns]);

  useEffect(() => {
    if (isAuthLoading || !hasAdminAccess || activeTab !== 'events') return undefined;
    const controller = new AbortController();
    loadEvents(controller.signal);
    return () => controller.abort();
  }, [isAuthLoading, hasAdminAccess, activeTab, loadEvents]);

  useEffect(() => {
    if (isAuthLoading || !hasAdminAccess || activeTab !== 'logs') return undefined;
    const controller = new AbortController();
    loadLogs(controller.signal);
    return () => controller.abort();
  }, [isAuthLoading, hasAdminAccess, activeTab, loadLogs]);

  useEffect(() => {
    if (isAuthLoading || !hasAdminAccess || activeTab !== 'db') return undefined;
    const controller = new AbortController();
    loadDbSummary(controller.signal);
    loadDbTable(controller.signal);
    return () => controller.abort();
  }, [isAuthLoading, hasAdminAccess, activeTab, loadDbSummary, loadDbTable]);

  useEffect(() => {
    if (activeTab === 'logs' && autoRefreshLogs) {
      autoRefreshTimerRef.current = setInterval(() => {
        loadLogs();
      }, 3000);
    } else if (autoRefreshTimerRef.current) {
      clearInterval(autoRefreshTimerRef.current);
      autoRefreshTimerRef.current = null;
    }
    return () => {
      if (autoRefreshTimerRef.current) clearInterval(autoRefreshTimerRef.current);
    };
  }, [activeTab, autoRefreshLogs, loadLogs]);

  const copyToClipboard = (text, key) => {
    const val = typeof text === 'object' ? JSON.stringify(text, null, 2) : String(text);
    navigator.clipboard.writeText(val);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const downloadLogsAsFile = () => {
    const blob = new Blob([logs.join('\n')], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `studio_system_logs_${new Date().toISOString().slice(0, 19).replace(/:/g, '-')}.log`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const refreshActiveTab = () => {
    loadStats();
    if (activeTab === 'runs') loadRuns();
    if (activeTab === 'events') loadEvents();
    if (activeTab === 'logs') loadLogs();
    if (activeTab === 'db') {
      loadDbSummary();
      loadDbTable();
    }
  };

  // Admin gate: hold loading state and block non-admins from rendering observability UI
  useEffect(() => {
    if (!selectedEvent && !selectedDbRow) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const handleEsc = (e) => {
      if (e.key === 'Escape') {
        if (selectedDbRow) setSelectedDbRow(null);
        else if (selectedEvent) setSelectedEvent(null);
      }
    };
    window.addEventListener('keydown', handleEsc);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', handleEsc);
    };
  }, [selectedEvent, selectedDbRow]);

  if (isAuthLoading) {
    return (
      <div className="app-loading-screen" role="status" aria-live="polite">
        <div className="app-loading-badge">
          <Activity size={24} className="animate-spin" aria-hidden="true" />
        </div>
        <span className="app-loading-subtitle">Verifying administrator access...</span>
      </div>
    );
  }

  if (!currentUser || !hasAdminAccess) {
    return (
      <div className="obs-page-wrapper" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '100vh', padding: '2rem' }}>
        <div style={{ maxWidth: '460px', width: '100%', padding: '2rem', background: 'var(--bg-surface)', border: '1px solid var(--border-color)', textAlign: 'center' }}>
          <ShieldAlert size={36} style={{ color: 'var(--accent-danger)', margin: '0 auto 1rem' }} />
          <h1 style={{ fontFamily: 'var(--font-serif)', fontSize: '1.25rem', fontWeight: 500, marginBottom: '0.5rem', color: 'var(--text-primary)' }}>
            Access Denied — Administrator Required
          </h1>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>
            Studio telemetry, system logs, and database inspection are restricted to approved administrators.
          </p>
          <a href="/" className="btn-primitive btn-primary btn-sm" style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
            <ArrowLeft size={14} />
            <span>Return to Studio</span>
          </a>
        </div>
      </div>
    );
  }

  return (
    <div className="obs-page-wrapper">
      <header className="obs-header">
        <div className="obs-header-container">
          <div className="obs-header-top">
            <div className="obs-header-brand">
              <a href="/" className="obs-back-btn" title="Back to Studio Pipeline">
                <ArrowLeft size={14} />
                <span>Studio Pipeline</span>
              </a>
              <div className="obs-brand-icon">
                <Activity size={20} />
              </div>
              <div className="obs-header-title-wrap">
                <h1>
                  <span>Studio Observability & System Intelligence</span>
                  <span className="obs-live-badge">
                    <span className="obs-live-dot" />
                    Live Tracing
                  </span>
                </h1>
                <p>Monitor end-to-end generation lifecycles, structured audit telemetry, and runtime intelligence</p>
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
              <nav className="obs-nav-tabs" aria-label="Observability views">
                <button
                  type="button"
                  aria-pressed={activeTab === 'runs'}
                  className={`obs-tab-btn ${activeTab === 'runs' ? 'active' : ''}`}
                  onClick={() => setActiveTab('runs')}
                >
                  <PlayCircle size={14} />
                  <span>Pipeline Traces</span>
                  {totalRuns > 0 && <span className="obs-tab-count">{totalRuns}</span>}
                </button>
                <button
                  type="button"
                  aria-pressed={activeTab === 'events'}
                  className={`obs-tab-btn ${activeTab === 'events' ? 'active' : ''}`}
                  onClick={() => setActiveTab('events')}
                >
                  <Code2 size={14} />
                  <span>Audit Events</span>
                  {totalEvents > 0 && <span className="obs-tab-count">{totalEvents}</span>}
                </button>
                <button
                  type="button"
                  aria-pressed={activeTab === 'logs'}
                  className={`obs-tab-btn ${activeTab === 'logs' ? 'active' : ''}`}
                  onClick={() => setActiveTab('logs')}
                >
                  <Terminal size={14} />
                  <span>System Logs</span>
                </button>
                <button
                  type="button"
                  aria-pressed={activeTab === 'db'}
                  className={`obs-tab-btn ${activeTab === 'db' ? 'active' : ''}`}
                  onClick={() => setActiveTab('db')}
                >
                  <Database size={14} />
                  <span>Database Explorer</span>
                </button>
              </nav>

              <button
                type="button"
                className="obs-refresh-btn"
                onClick={refreshActiveTab}
                disabled={isLoadingRuns || isLoadingEvents || isLoadingDb}
                title="Refresh View"
              >
                <RefreshCw size={13} className={isLoadingRuns || isLoadingEvents || isLoadingDb ? 'animate-spin' : ''} />
                <span>Refresh</span>
              </button>
            </div>
          </div>

          {loadError && (
            <div style={{
              margin: '0.75rem 0',
              padding: '0.6rem 0.9rem',
              backgroundColor: '#FEF2F2',
              border: '1px solid #FEE2E2',
              borderRadius: 'var(--radius-xs)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '0.75rem',
              color: '#DC2626',
              fontSize: '0.78rem',
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <AlertCircle size={15} color="#DC2626" />
                <span style={{ fontWeight: 500 }}>{loadError}</span>
              </div>
              <button
                type="button"
                className="obs-copy-btn"
                style={{ color: '#DC2626', borderColor: '#FEE2E2', background: '#FFFFFF' }}
                onClick={() => {
                  setLoadError(null);
                  refreshActiveTab();
                }}
              >
                Retry
              </button>
            </div>
          )}

          {stats && (
            <div className="obs-kpi-ribbon">
              <div className="obs-kpi-card">
                <div className="obs-kpi-icon-wrap obs-kpi-icon-indigo"><Zap size={16} /></div>
                <div className="obs-kpi-details">
                  <span className="obs-kpi-label">Total Events</span>
                  <span className="obs-kpi-val">{stats.total_events?.toLocaleString() || 0}</span>
                </div>
              </div>

              <div className="obs-kpi-card">
                <div className="obs-kpi-icon-wrap obs-kpi-icon-emerald"><CheckCircle2 size={16} /></div>
                <div className="obs-kpi-details">
                  <span className="obs-kpi-label">Success Rate</span>
                  <span className="obs-kpi-val">{stats.success_rate ?? 100}%</span>
                </div>
              </div>

              <div className="obs-kpi-card">
                <div className="obs-kpi-icon-wrap obs-kpi-icon-cyan"><Coins size={16} /></div>
                <div className="obs-kpi-details">
                  <span className="obs-kpi-label">Total Estimated Cost</span>
                  <span className="obs-kpi-val">{formatSpendSGD(stats.total_cost_sgd, stats.total_cost_usd)}</span>
                </div>
              </div>

              <div className="obs-kpi-card">
                <div className="obs-kpi-icon-wrap obs-kpi-icon-purple"><Cpu size={16} /></div>
                <div className="obs-kpi-details">
                  <span className="obs-kpi-label">Tokens Processed</span>
                  <span className="obs-kpi-val">{stats.total_tokens?.toLocaleString() || 0}</span>
                </div>
              </div>

              <div className="obs-kpi-card">
                <div className="obs-kpi-icon-wrap obs-kpi-icon-amber"><Clock size={16} /></div>
                <div className="obs-kpi-details">
                  <span className="obs-kpi-label">Average Latency</span>
                  <span className="obs-kpi-val">
                    {stats.average_latencies_ms && Object.values(stats.average_latencies_ms)[0]
                      ? `${(Object.values(stats.average_latencies_ms)[0] / 1000).toFixed(1)}s`
                      : '—'}
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>
      </header>

      <main className="obs-main-content">
        {activeTab === 'runs' && (
          <RunsTab
            runs={runs}
            isLoadingRuns={isLoadingRuns}
            selectedRun={selectedRun}
            onSelectRun={setSelectedRun}
            runSearchQuery={runSearchQuery}
            onRunSearchChange={(val) => {
              setRunSearchQuery(val);
              setRunPageOffset(0);
            }}
            runComponentFilter={runComponentFilter}
            onRunComponentFilterChange={(comp) => {
              setRunComponentFilter(comp);
              setRunPageOffset(0);
            }}
            activeTraceStep={activeTraceStep}
            onSelectTraceStep={setActiveTraceStep}
            onPreviewImage={setPreviewImage}
            copiedKey={copiedKey}
            onCopy={copyToClipboard}
            formatTimestamp={formatTimestamp}
            formatDurationSec={formatDurationSec}
            componentTagClasses={COMPONENT_TAG_CLASSES}
            stageColors={STAGE_COLORS}
          />
        )}

        {activeTab === 'events' && (
          <EventsTab
            events={events}
            totalEvents={totalEvents}
            isLoadingEvents={isLoadingEvents}
            selectedEvent={selectedEvent}
            onSelectEvent={setSelectedEvent}
            eventSearchQuery={eventSearchQuery}
            onEventSearchChange={(val) => {
              setEventSearchQuery(val);
              setEventPageOffset(0);
            }}
            eventComponentFilter={eventComponentFilter}
            onEventComponentFilterChange={(comp) => {
              setEventComponentFilter(comp);
              setEventPageOffset(0);
            }}
            eventStatusFilter={eventStatusFilter}
            onEventStatusFilterChange={(val) => {
              setEventStatusFilter(val);
              setEventPageOffset(0);
            }}
            eventPageOffset={eventPageOffset}
            eventsPageSize={eventsPageSize}
            onPageChange={setEventPageOffset}
            formatTimestamp={formatTimestamp}
            componentTagClasses={COMPONENT_TAG_CLASSES}
          />
        )}

        {activeTab === 'logs' && (
          <LogsTab
            logs={logs}
            logSearch={logSearch}
            onLogSearchChange={setLogSearch}
            logLevelFilter={logLevelFilter}
            onLogLevelFilterChange={setLogLevelFilter}
            autoRefreshLogs={autoRefreshLogs}
            onAutoRefreshLogsChange={setAutoRefreshLogs}
            onDownloadLogs={downloadLogsAsFile}
          />
        )}

        {activeTab === 'db' && (
          <DatabaseTab
            dbSummary={dbSummary}
            selectedTable={selectedTable}
            onSelectTable={(col) => {
              setSelectedTable(col);
              setDbPageOffset(0);
            }}
            tableRecords={tableRecords}
            isLoadingDb={isLoadingDb}
            onSelectDbRow={setSelectedDbRow}
            formatTimestamp={formatTimestamp}
          />
        )}
      </main>

      {selectedEvent && (
        <div
          className="obs-drawer-overlay"
          onClick={() => setSelectedEvent(null)}
          role="dialog"
          aria-modal="true"
          aria-label="Inspect Telemetry Event"
        >
          <div className="obs-drawer" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: '1px solid var(--border-color)', paddingBottom: '0.75rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <Code2 size={18} color="var(--accent-primary)" />
                <span style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                  {selectedEvent.event || selectedEvent.event_type}
                </span>
              </div>
              <button
                type="button"
                className="obs-copy-btn"
                onClick={() => setSelectedEvent(null)}
                title="Close"
                aria-label="Close event drawer"
              >
                <X size={14} />
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem' }}>
                <span style={{ color: 'var(--text-muted)' }}>Component:</span>
                <span className={`obs-badge ${COMPONENT_TAG_CLASSES[selectedEvent.component] || 'obs-badge-api'}`}>
                  {selectedEvent.component}
                </span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem' }}>
                <span style={{ color: 'var(--text-muted)' }}>Status:</span>
                <span className={`obs-badge ${selectedEvent.status === 'error' ? 'obs-badge-error' : 'obs-badge-success'}`}>
                  {selectedEvent.status}
                </span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem' }}>
                <span style={{ color: 'var(--text-muted)' }}>Request ID:</span>
                <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>
                  {selectedEvent.request_id || '—'}
                </span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem' }}>
                <span style={{ color: 'var(--text-muted)' }}>Timestamp:</span>
                <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>
                  {selectedEvent.timestamp}
                </span>
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', color: 'var(--text-muted)', fontWeight: 700 }}>
                Full JSON Document
              </span>
              <button
                type="button"
                className="obs-copy-btn"
                onClick={() => copyToClipboard(selectedEvent, 'drawer_event_json')}
              >
                {copiedKey === 'drawer_event_json' ? <Check size={12} color="#10b981" /> : <Copy size={12} />}
                <span>{copiedKey === 'drawer_event_json' ? 'Copied' : 'Copy'}</span>
              </button>
            </div>

            <div className="obs-json-box" style={{ flex: 1 }}>
              {JSON.stringify(selectedEvent, null, 2)}
            </div>
          </div>
        </div>
      )}

      {selectedDbRow && (
        <div
          className="obs-drawer-overlay"
          onClick={() => setSelectedDbRow(null)}
          role="dialog"
          aria-modal="true"
          aria-label="Inspect Database Document"
        >
          <div className="obs-drawer" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: '1px solid var(--border-color)', paddingBottom: '0.75rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <Database size={18} color="var(--accent-primary)" />
                <span style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                  Document: {selectedDbRow.id || 'Record'}
                </span>
              </div>
              <button
                type="button"
                className="obs-copy-btn"
                onClick={() => setSelectedDbRow(null)}
                title="Close"
                aria-label="Close database record drawer"
              >
                <X size={14} />
              </button>
            </div>

            <div className="obs-json-box" style={{ flex: 1 }}>
              {JSON.stringify(selectedDbRow, null, 2)}
            </div>
          </div>
        </div>
      )}

      <Modal
        isOpen={Boolean(previewImage)}
        onClose={() => setPreviewImage(null)}
        title="Asset Preview"
        size="xl"
      >
        {previewImage && (
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'var(--bg-inset)', padding: '0.5rem' }}>
            <img
              src={resolveImageUrl(previewImage)}
              alt="Asset Preview"
              style={{ maxWidth: '100%', maxHeight: '78vh', objectFit: 'contain' }}
            />
          </div>
        )}
      </Modal>
    </div>
  );
}
