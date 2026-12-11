import React from 'react';
import { Database, RefreshCw, Eye } from 'lucide-react';

const FALLBACK_COLLECTIONS = [
  'generations',
  'telemetry_events',
  'users',
  'moodboards',
  'sessions',
  'wardrobe_items',
  'prop_items',
  'prop_assignments',
];

export default function DatabaseTab({
  dbSummary,
  selectedTable,
  onSelectTable,
  tableRecords,
  isLoadingDb,
  onSelectDbRow,
  formatTimestamp,
}) {
  const hasSummaryEntries = Boolean(dbSummary && Object.keys(dbSummary).length > 0);

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '260px 1fr', gap: '1.25rem' }}>
      <div className="obs-panel-card" style={{ padding: '0.85rem' }}>
        <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', color: 'var(--text-muted)', fontWeight: 700, letterSpacing: '0.04em', display: 'block', marginBottom: '0.5rem' }}>
          Firestore Collections
        </span>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
          {hasSummaryEntries ? (
            Object.entries(dbSummary).map(([colName, meta]) => {
              const isSelected = selectedTable === colName;
              const docCount = typeof meta === 'object' ? meta.row_count ?? meta.count ?? meta.total ?? '—' : meta;
              return (
                <button
                  key={colName}
                  type="button"
                  className={`obs-tab-btn ${isSelected ? 'active' : ''}`}
                  style={{ justifyContent: 'space-between', width: '100%' }}
                  onClick={() => onSelectTable(colName)}
                >
                  <span style={{ fontFamily: 'var(--font-mono)' }}>{colName}</span>
                  <span className="obs-tab-count">{docCount}</span>
                </button>
              );
            })
          ) : (
            FALLBACK_COLLECTIONS.map((col) => (
              <button
                key={col}
                type="button"
                className={`obs-tab-btn ${selectedTable === col ? 'active' : ''}`}
                style={{ justifyContent: 'space-between', width: '100%' }}
                onClick={() => onSelectTable(col)}
              >
                <span style={{ fontFamily: 'var(--font-mono)' }}>{col}</span>
              </button>
            ))
          )}
        </div>
      </div>

      <div className="obs-table-wrapper">
        <div className="obs-table-toolbar">
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Database size={16} color="var(--accent-primary)" />
            <span style={{ fontWeight: 700, color: 'var(--text-primary)', fontSize: '0.85rem' }}>
              Collection: <code style={{ color: 'var(--accent-primary)' }}>{selectedTable}</code>
            </span>
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Total: {tableRecords.total || 0} documents
          </span>
        </div>

        <div className="obs-table-scroll">
          <table className="obs-data-table">
            <thead>
              <tr>
                <th>Document ID</th>
                <th>Created / Updated</th>
                <th>Summary Data</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {isLoadingDb ? (
                <tr>
                  <td colSpan={4} style={{ textAlign: 'center', padding: '2rem' }}>
                    <RefreshCw size={20} className="animate-spin" style={{ margin: '0 auto', display: 'block', color: 'var(--text-muted)' }} />
                    <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '0.5rem', display: 'block' }}>
                      Loading collection records...
                    </span>
                  </td>
                </tr>
              ) : tableRecords.rows.length === 0 ? (
                <tr>
                  <td colSpan={4} style={{ textAlign: 'center', padding: '3rem', color: 'var(--text-muted)' }}>
                    No documents found in collection <code>{selectedTable}</code>.
                  </td>
                </tr>
              ) : (
                tableRecords.rows.map((row, idx) => (
                  <tr key={row.id || idx}>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: '0.72rem', color: 'var(--accent-primary)', fontWeight: 600 }}>
                      {row.id || `doc_${idx}`}
                    </td>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: '0.72rem' }}>
                      {formatTimestamp(row.timestamp || row.created_at || row.updated_at)}
                    </td>
                    <td style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', maxWidth: '400px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {JSON.stringify(row)}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="obs-copy-btn"
                        onClick={() => onSelectDbRow(row)}
                      >
                        <Eye size={12} />
                        <span>View JSON</span>
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
