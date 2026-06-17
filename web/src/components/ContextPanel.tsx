import { useState } from 'react';
import {
  useThreadContext,
  useSetThreadContext,
  useContextItems,
  useCreateContextItem,
} from '../api/hooks';
import type { ThreadContextItem, ContextItemSummary } from '../api/types';
import './ContextPanel.css';

const KIND_ICONS: Record<string, string> = {
  transcript: '\u{1F4C4}',
  jira_ticket: '\u{1F3AB}',
  confluence_page: '\u{1F4D6}',
  text: '\u{1F4DD}',
  skill_output: '\u{2699}\uFE0F',
};

const KIND_OPTIONS = [
  { value: 'transcript', label: 'Transcript' },
  { value: 'jira_ticket', label: 'Jira Ticket' },
  { value: 'confluence_page', label: 'Confluence Page' },
  { value: 'text', label: 'Text' },
  { value: 'skill_output', label: 'Skill Output' },
];

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function kindIcon(kind: string): string {
  return KIND_ICONS[kind] ?? '\u{1F4CE}';
}

interface ContextPanelProps {
  threadId: string;
}

type PanelMode = 'idle' | 'paste' | 'catalog';

export default function ContextPanel({ threadId }: ContextPanelProps) {
  const { data: attachedItems } = useThreadContext(threadId);
  const setContext = useSetThreadContext(threadId);
  const createItem = useCreateContextItem();
  const { data: catalogItems } = useContextItems();

  const [mode, setMode] = useState<PanelMode>('idle');

  // Paste form state
  const [pasteLabel, setPasteLabel] = useState('');
  const [pasteKind, setPasteKind] = useState('text');
  const [pasteContent, setPasteContent] = useState('');

  // Catalog picker state
  const [catalogSelections, setCatalogSelections] = useState<Set<string>>(
    new Set(),
  );

  const attached = attachedItems ?? [];
  const attachedIds = new Set(attached.map((item) => item.id));

  const handleRemove = (itemId: string) => {
    const remaining = attached
      .filter((item) => item.id !== itemId)
      .map((item) => item.id);
    setContext.mutate(remaining);
  };

  const handlePasteSubmit = () => {
    if (!pasteLabel.trim() || !pasteContent.trim()) return;
    createItem.mutate(
      {
        kind: pasteKind,
        label: pasteLabel.trim(),
        content: pasteContent.trim(),
        source: 'manual',
      },
      {
        onSuccess: (created) => {
          // Auto-attach the new item to the thread
          const newIds = [...attached.map((i) => i.id), created.id];
          setContext.mutate(newIds);
          setPasteLabel('');
          setPasteKind('text');
          setPasteContent('');
          setMode('idle');
        },
      },
    );
  };

  const handleCatalogApply = () => {
    if (catalogSelections.size === 0) {
      setMode('idle');
      return;
    }
    const newIds = [
      ...attached.map((i) => i.id),
      ...Array.from(catalogSelections),
    ];
    setContext.mutate(newIds);
    setCatalogSelections(new Set());
    setMode('idle');
  };

  const toggleCatalogItem = (id: string) => {
    setCatalogSelections((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  // Filter catalog to items not already attached
  const availableCatalog = (catalogItems ?? []).filter(
    (item: ContextItemSummary) => !attachedIds.has(item.id),
  );

  return (
    <div className="context-panel">
      <h3 className="context-panel-title">
        Context{attached.length > 0 ? ` (${attached.length} item${attached.length !== 1 ? 's' : ''})` : ''}
      </h3>

      {attached.length === 0 ? (
        <p className="context-empty">No context attached to this thread.</p>
      ) : (
        <ul className="context-list">
          {attached.map((item: ThreadContextItem) => (
            <li key={item.id} className="context-item">
              <span className="context-item-icon">{kindIcon(item.kind)}</span>
              <span className="context-item-info">
                <span className="context-item-label">{item.label}</span>
                <span className="context-item-meta">
                  {item.kind} &middot; {formatSize(item.content.length)}
                </span>
              </span>
              <button
                className="context-item-remove"
                onClick={() => handleRemove(item.id)}
                title="Remove from thread"
                aria-label={`Remove ${item.label}`}
              >
                &times;
              </button>
            </li>
          ))}
        </ul>
      )}

      {/* Add context controls */}
      <div className="context-add-controls">
        {mode === 'idle' && (
          <div className="context-add-row">
            <button
              className="context-add-btn"
              onClick={() => setMode('paste')}
            >
              + Paste text
            </button>
            <button
              className="context-add-btn"
              onClick={() => {
                setCatalogSelections(new Set());
                setMode('catalog');
              }}
            >
              From catalog
            </button>
          </div>
        )}

        {mode === 'paste' && (
          <div className="context-paste-form">
            <input
              className="context-paste-input"
              type="text"
              placeholder="Label (e.g. Standup 2026-06-11)"
              value={pasteLabel}
              onChange={(e) => setPasteLabel(e.target.value)}
            />
            <select
              className="context-paste-select"
              value={pasteKind}
              onChange={(e) => setPasteKind(e.target.value)}
            >
              {KIND_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <textarea
              className="context-paste-textarea"
              placeholder="Paste content here…"
              value={pasteContent}
              onChange={(e) => setPasteContent(e.target.value)}
            />
            <div className="context-paste-actions">
              <button
                className="btn btn-sm"
                onClick={() => {
                  setMode('idle');
                  setPasteLabel('');
                  setPasteKind('text');
                  setPasteContent('');
                }}
              >
                Cancel
              </button>
              <button
                className="btn btn-primary btn-sm"
                onClick={handlePasteSubmit}
                disabled={
                  !pasteLabel.trim() ||
                  !pasteContent.trim() ||
                  createItem.isPending
                }
              >
                {createItem.isPending ? 'Adding…' : 'Add'}
              </button>
            </div>
          </div>
        )}

        {mode === 'catalog' && (
          <>
            <div className="context-catalog">
              {availableCatalog.length === 0 ? (
                <div className="context-catalog-empty">
                  No items available in the catalog.
                </div>
              ) : (
                availableCatalog.map((item: ContextItemSummary) => (
                  <label key={item.id} className="context-catalog-item">
                    <input
                      type="checkbox"
                      checked={catalogSelections.has(item.id)}
                      onChange={() => toggleCatalogItem(item.id)}
                    />
                    <span className="context-catalog-info">
                      <span className="context-catalog-label">
                        {kindIcon(item.kind)} {item.label}
                      </span>
                      <span className="context-catalog-meta">
                        {item.kind} &middot;{' '}
                        {formatSize(item.content_length)}
                      </span>
                    </span>
                  </label>
                ))
              )}
            </div>
            <div className="context-catalog-actions">
              <button
                className="btn btn-sm"
                onClick={() => setMode('idle')}
              >
                Cancel
              </button>
              <button
                className="btn btn-primary btn-sm"
                onClick={handleCatalogApply}
                disabled={catalogSelections.size === 0}
              >
                Attach ({catalogSelections.size})
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
