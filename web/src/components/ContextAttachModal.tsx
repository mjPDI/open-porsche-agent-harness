import { useState, useEffect, useCallback, useRef } from "react";
import {
  useContextItems,
  useContextSearch,
  useCreateContextItem,
} from "../api/hooks";
import type { ContextItemSummary } from "../api/types";
import "./ContextAttachModal.css";

const KIND_ICONS: Record<string, string> = {
  transcript: "\u{1F4C4}",
  jira_ticket: "\u{1F3AB}",
  confluence_page: "\u{1F4D6}",
  text: "\u{1F4DD}",
  skill_output: "\u{2699}\uFE0F",
};

const KIND_OPTIONS = [
  { value: "transcript", label: "Transcript" },
  { value: "jira_ticket", label: "Jira Ticket" },
  { value: "confluence_page", label: "Confluence Page" },
  { value: "text", label: "Text" },
  { value: "skill_output", label: "Skill Output" },
];

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function kindIcon(kind: string): string {
  return KIND_ICONS[kind] ?? "\u{1F4CE}";
}

interface ContextAttachModalProps {
  open: boolean;
  onClose: () => void;
  onAttach: (items: ContextItemSummary[]) => void;
  /** IDs already selected (for pre-checking when reopening) */
  initialSelections?: Set<string>;
}

export default function ContextAttachModal({
  open,
  onClose,
  onAttach,
  initialSelections,
}: ContextAttachModalProps) {
  // ── State ────────────────────────────────────────────────────────────────
  const [selections, setSelections] = useState<Set<string>>(
    () => new Set(initialSelections),
  );
  const [searchQuery, setSearchQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newLabel, setNewLabel] = useState("");
  const [newKind, setNewKind] = useState("text");
  const [newContent, setNewContent] = useState("");

  // Reset state when modal opens (React 19 "adjust state during render" pattern)
  const [prevOpen, setPrevOpen] = useState(false);
  if (open && !prevOpen) {
    setPrevOpen(true);
    setSelections(new Set(initialSelections));
    setSearchQuery("");
    setDebouncedQuery("");
    setShowCreateForm(false);
    setNewLabel("");
    setNewKind("text");
    setNewContent("");
  } else if (!open && prevOpen) {
    setPrevOpen(false);
  }

  // Map of all known items so we can pass full objects to onAttach
  const itemsMapRef = useRef<Map<string, ContextItemSummary>>(new Map());

  // ── Data fetching ────────────────────────────────────────────────────────
  const { data: allItems } = useContextItems(open ? undefined : null);
  const searchResults = useContextSearch({ q: debouncedQuery });
  const createItem = useCreateContextItem();

  // ── Debounce search query ──────────────────────────────────────────────
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedQuery(searchQuery);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  // ── Build items map ────────────────────────────────────────────────────
  useEffect(() => {
    if (allItems) {
      for (const item of allItems) {
        itemsMapRef.current.set(item.id, item);
      }
    }
  }, [allItems]);

  // Register search results in items map so we can pass full objects to onAttach
  useEffect(() => {
    if (searchResults.data?.results) {
      for (const result of searchResults.data.results) {
        if (!itemsMapRef.current.has(result.id)) {
          itemsMapRef.current.set(result.id, {
            id: result.id,
            kind: result.kind,
            label: result.label,
            content_length: result.content_length,
            group_id: null,
            group_name: result.group_name,
            source: null,
            created_at: result.created_at,
          });
        }
      }
    }
  }, [searchResults.data]);

  // ── Escape key closes modal ────────────────────────────────────────────
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  // ── Handlers ───────────────────────────────────────────────────────────
  const toggleSelection = useCallback((id: string) => {
    setSelections((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }, []);

  const handleBackdropClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (e.target === e.currentTarget) {
        onClose();
      }
    },
    [onClose],
  );

  const handleAttach = useCallback(() => {
    const selected: ContextItemSummary[] = [];
    for (const id of selections) {
      const item = itemsMapRef.current.get(id);
      if (item) {
        selected.push(item);
      }
    }
    onAttach(selected);
    onClose();
  }, [selections, onAttach, onClose]);

  const handleCreateSubmit = useCallback(() => {
    if (!newLabel.trim() || !newContent.trim()) return;
    createItem.mutate(
      {
        kind: newKind,
        label: newLabel.trim(),
        content: newContent.trim(),
        source: "manual",
      },
      {
        onSuccess: (created) => {
          // Build a ContextItemSummary from the returned ContextItem
          const summary: ContextItemSummary = {
            id: created.id,
            kind: created.kind,
            label: created.label,
            content_length: created.content.length,
            group_id: null,
            group_name: null,
            source: created.source,
            created_at: created.created_at,
          };
          itemsMapRef.current.set(created.id, summary);
          setSelections((prev) => new Set(prev).add(created.id));
          setNewLabel("");
          setNewKind("text");
          setNewContent("");
          setShowCreateForm(false);
        },
      },
    );
  }, [newLabel, newKind, newContent, createItem]);

  // ── Group items by group_name ──────────────────────────────────────────
  const groupedItems = (() => {
    if (!allItems) return [];
    const groups = new Map<string, ContextItemSummary[]>();
    for (const item of allItems) {
      const name = item.group_name ?? "Uncategorized";
      if (!groups.has(name)) {
        groups.set(name, []);
      }
      groups.get(name)!.push(item);
    }
    // Sort groups alphabetically with "Uncategorized" last
    const sorted = Array.from(groups.entries()).sort(([a], [b]) => {
      if (a === "Uncategorized") return 1;
      if (b === "Uncategorized") return -1;
      return a.localeCompare(b);
    });
    return sorted;
  })();

  const isSearching = debouncedQuery.length > 0;

  // ── Render ─────────────────────────────────────────────────────────────
  if (!open) return null;

  return (
    <div
      className="context-modal-backdrop"
      onClick={handleBackdropClick}
      data-testid="modal-backdrop"
    >
      <div
        className="context-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Attach Context"
      >
        {/* Header */}
        <div className="context-modal-header">
          <h2 className="context-modal-title">Attach Context</h2>
          <button
            className="context-modal-close"
            onClick={onClose}
            aria-label="Close"
          >
            &times;
          </button>
        </div>

        {/* Search bar */}
        <div className="context-modal-search">
          <input
            type="text"
            className="context-modal-search-input"
            placeholder="Search context items…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>

        {/* Body */}
        <div className="context-modal-body">
          {isSearching ? (
            /* Search results view */
            <div className="context-modal-results">
              {searchResults.isLoading && (
                <p className="context-modal-empty">Searching…</p>
              )}
              {searchResults.data &&
                searchResults.data.results.length === 0 && (
                  <p className="context-modal-empty">No results found.</p>
                )}
              {searchResults.data?.results.map((result) => {
                return (
                  <label
                    key={result.id}
                    className="context-modal-item context-modal-search-item"
                  >
                    <input
                      type="checkbox"
                      checked={selections.has(result.id)}
                      onChange={() => toggleSelection(result.id)}
                    />
                    <span className="context-modal-item-icon">
                      {kindIcon(result.kind)}
                    </span>
                    <span className="context-modal-item-body">
                      <span className="context-modal-item-label">
                        {result.label}
                      </span>
                      <span className="context-modal-item-snippet">
                        {result.snippet}
                      </span>
                      {result.group_name && (
                        <span className="context-modal-item-group-tag">
                          {result.group_name}
                        </span>
                      )}
                    </span>
                    <span className="context-modal-item-meta">
                      {formatSize(result.content_length)}
                    </span>
                  </label>
                );
              })}
            </div>
          ) : (
            /* Browse view — grouped */
            <div className="context-modal-browse">
              {groupedItems.length === 0 && (
                <p className="context-modal-empty">No context items yet.</p>
              )}
              {groupedItems.map(([groupName, items]) => (
                <div key={groupName} className="context-modal-group">
                  <h4 className="context-modal-group-heading">{groupName}</h4>
                  {items.map((item) => (
                    <label key={item.id} className="context-modal-item">
                      <input
                        type="checkbox"
                        checked={selections.has(item.id)}
                        onChange={() => toggleSelection(item.id)}
                      />
                      <span className="context-modal-item-icon">
                        {kindIcon(item.kind)}
                      </span>
                      <span className="context-modal-item-label">
                        {item.label}
                      </span>
                      <span className="context-modal-item-meta">
                        {formatSize(item.content_length)}
                      </span>
                    </label>
                  ))}
                </div>
              ))}
            </div>
          )}

          {/* Create new section */}
          <div className="context-modal-create">
            <button
              className="context-modal-create-toggle"
              onClick={() => setShowCreateForm((v) => !v)}
            >
              {showCreateForm ? "− cancel new" : "+ or paste new"}
            </button>
            {showCreateForm && (
              <div className="context-modal-create-form">
                <input
                  type="text"
                  className="context-modal-create-input"
                  placeholder="Label"
                  value={newLabel}
                  onChange={(e) => setNewLabel(e.target.value)}
                />
                <select
                  className="context-modal-create-select"
                  value={newKind}
                  onChange={(e) => setNewKind(e.target.value)}
                >
                  {KIND_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <textarea
                  className="context-modal-create-textarea"
                  placeholder="Paste content here…"
                  value={newContent}
                  onChange={(e) => setNewContent(e.target.value)}
                />
                <div className="context-modal-create-actions">
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={handleCreateSubmit}
                    disabled={
                      !newLabel.trim() ||
                      !newContent.trim() ||
                      createItem.isPending
                    }
                  >
                    {createItem.isPending ? "Creating…" : "Create & Select"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="context-modal-footer">
          <button className="context-modal-btn-cancel" onClick={onClose}>
            Cancel
          </button>
          <button
            className="context-modal-btn-attach"
            onClick={handleAttach}
            disabled={selections.size === 0}
          >
            Attach ({selections.size})
          </button>
        </div>
      </div>
    </div>
  );
}
