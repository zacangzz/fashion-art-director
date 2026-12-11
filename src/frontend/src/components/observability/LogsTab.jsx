import React from 'react';
import { Terminal, Search, Download } from 'lucide-react';

export default function LogsTab({
  logs,
  logSearch,
  onLogSearchChange,
  logLevelFilter,
  onLogLevelFilterChange,
  autoRefreshLogs,
  onAutoRefreshLogsChange,
  onDownloadLogs,
}) {
  return (
    <div className="obs-terminal-container">
      <div className="obs-terminal-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <Terminal size={16} color="#93c5fd" aria-hidden="true" />
            <span style={{ fontSize: '0.85rem', fontWeight: 700, color: '#ffffff' }}>Structured Console Stream</span>
          </div>

          <div className="obs-search-input-wrap" style={{ width: '220px' }}>
            <Search size={13} className="obs-search-icon" />
            <input
              type="text"
              placeholder="Search logs..."
              aria-label="Search system logs"
              className="obs-search-input"
              value={logSearch}
              onChange={(e) => onLogSearchChange(e.target.value)}
            />
          </div>

          <select
            className="obs-search-input"
            aria-label="Filter log level"
            style={{ width: '120px', padding: '0.45rem 0.65rem' }}
            value={logLevelFilter}
            onChange={(e) => onLogLevelFilterChange(e.target.value)}
          >
            <option value="all">All Levels</option>
            <option value="INFO">INFO</option>
            <option value="WARNING">WARNING</option>
            <option value="ERROR">ERROR</option>
          </select>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.75rem', color: '#e4e4e7', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={autoRefreshLogs}
              onChange={(e) => onAutoRefreshLogsChange(e.target.checked)}
            />
            <span>Auto-Refresh (3s)</span>
          </label>

          <button
            type="button"
            className="obs-refresh-btn"
            onClick={onDownloadLogs}
            title="Download Log File"
          >
            <Download size={13} />
            <span>Download Log</span>
          </button>
        </div>
      </div>

      <div className="obs-terminal-body">
        {logs.length === 0 ? (
          <span className="obs-log-info">No log entries found.</span>
        ) : (
          logs
            .filter((l) => !logSearch.trim() || l.toLowerCase().includes(logSearch.toLowerCase()))
            .map((line, idx) => {
              const isError = line.includes('[ERROR]') || line.includes('CRITICAL');
              const isWarn = line.includes('[WARNING]') || line.includes('[WARN]');
              let lineClass = 'obs-log-info';
              if (isError) lineClass = 'obs-log-error';
              else if (isWarn) lineClass = 'obs-log-warn';

              return (
                <div key={idx} className={`obs-log-line ${lineClass}`}>
                  {line}
                </div>
              );
            })
        )}
      </div>
    </div>
  );
}
