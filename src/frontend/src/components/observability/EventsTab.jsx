import React from 'react';
import { Search, RefreshCw, Eye, ChevronLeft, ChevronRight } from 'lucide-react';
import { formatSpendSGD } from '../../utils/formatters';

const EVENT_COMPONENTS = ['all', 'generation', 'vision', 'wardrobe', 'props', 'inpaint', 'background', 'api'];

export default function EventsTab({
  events,
  totalEvents,
  isLoadingEvents,
  selectedEvent,
  onSelectEvent,
  eventSearchQuery,
  onEventSearchChange,
  eventComponentFilter,
  onEventComponentFilterChange,
  eventStatusFilter,
  onEventStatusFilterChange,
  eventPageOffset,
  eventsPageSize,
  onPageChange,
  formatTimestamp,
  componentTagClasses,
}) {
  return (
    <div className="obs-table-wrapper">
      <div className="obs-table-toolbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
          <div className="obs-search-input-wrap" style={{ width: '280px' }}>
            <Search size={14} className="obs-search-icon" />
            <input
              type="text"
              placeholder="Search events, prompts, error..."
              className="obs-search-input"
              value={eventSearchQuery}
              onChange={(e) => onEventSearchChange(e.target.value)}
            />
          </div>

          <div className="obs-filter-pill-group">
            {EVENT_COMPONENTS.map((comp) => (
              <button
                key={comp}
                type="button"
                className={`obs-filter-pill ${eventComponentFilter === comp ? 'active' : ''}`}
                onClick={() => onEventComponentFilterChange(comp)}
              >
                {comp === 'all' ? 'All Components' : comp}
              </button>
            ))}
          </div>

          <select
            className="obs-search-input"
            style={{ width: '130px', padding: '0.45rem 0.65rem' }}
            value={eventStatusFilter}
            onChange={(e) => onEventStatusFilterChange(e.target.value)}
          >
            <option value="all">All Statuses</option>
            <option value="success">Success</option>
            <option value="error">Error</option>
          </select>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
          <span>Showing {events.length} of {totalEvents} events</span>
        </div>
      </div>

      <div className="obs-table-scroll">
        <table className="obs-data-table">
          <thead>
            <tr>
              <th>Timestamp</th>
              <th>Component</th>
              <th>Event Type</th>
              <th>Request ID</th>
              <th>Status</th>
              <th>Duration</th>
              <th>Cost</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {isLoadingEvents ? (
              <tr>
                <td colSpan={8} style={{ textAlign: 'center', padding: '2rem' }}>
                  <RefreshCw size={20} className="animate-spin" style={{ margin: '0 auto', display: 'block', color: 'var(--text-muted)' }} />
                  <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '0.5rem', display: 'block' }}>
                    Loading audit events...
                  </span>
                </td>
              </tr>
            ) : events.length === 0 ? (
              <tr>
                <td colSpan={8} style={{ textAlign: 'center', padding: '3rem', color: 'var(--text-muted)' }}>
                  No audit events match the current filters.
                </td>
              </tr>
            ) : (
              events.map((ev, idx) => {
                const isError = ev.status === 'error' || (ev.event || '').toLowerCase().includes('error');
                const isSelected = selectedEvent?.id === ev.id;
                const stableKey = ev.id || `${ev.request_id || 'ev'}-${ev.timestamp || idx}`;
                return (
                  <tr key={stableKey} className={isSelected ? 'selected' : ''}>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: '0.72rem', whiteSpace: 'nowrap' }}>
                      {formatTimestamp(ev.timestamp)}
                    </td>
                    <td>
                      <span className={`obs-badge ${componentTagClasses[ev.component] || 'obs-badge-api'}`}>
                        {ev.component || 'general'}
                      </span>
                    </td>
                    <td style={{ fontWeight: 600 }}>{ev.event || ev.event_type}</td>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: '0.72rem', color: 'var(--text-secondary)' }}>
                      {ev.request_id ? `${ev.request_id.slice(0, 16)}...` : '—'}
                    </td>
                    <td>
                      <span className={`obs-badge ${isError ? 'obs-badge-error' : 'obs-badge-success'}`}>
                        {isError ? 'Error' : 'Success'}
                      </span>
                    </td>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: '0.72rem' }}>
                      {ev.duration_ms ? `${(ev.duration_ms / 1000).toFixed(2)}s` : '—'}
                    </td>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: '0.72rem', color: '#047857' }}>
                      {(ev.cost_sgd || ev.cost_usd) ? formatSpendSGD(ev.cost_sgd, ev.cost_usd) : '—'}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="obs-copy-btn"
                        onClick={() => onSelectEvent(ev)}
                      >
                        <Eye size={12} />
                        <span>Inspect</span>
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div style={{ padding: '0.75rem 1.25rem', borderTop: '1px solid var(--border-color)', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
          Page {Math.floor(eventPageOffset / eventsPageSize) + 1} of {Math.max(1, Math.ceil(totalEvents / eventsPageSize))}
        </span>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button
            type="button"
            className="obs-refresh-btn"
            disabled={eventPageOffset === 0}
            onClick={() => onPageChange(Math.max(0, eventPageOffset - eventsPageSize))}
          >
            <ChevronLeft size={14} />
            <span>Previous</span>
          </button>
          <button
            type="button"
            className="obs-refresh-btn"
            disabled={eventPageOffset + eventsPageSize >= totalEvents}
            onClick={() => onPageChange(eventPageOffset + eventsPageSize)}
          >
            <span>Next</span>
            <ChevronRight size={14} />
          </button>
        </div>
      </div>
    </div>
  );
}
