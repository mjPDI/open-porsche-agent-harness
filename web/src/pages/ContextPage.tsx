import { useState, useEffect } from "react";
import {
  useContextGroups,
  useContextGroup,
  useContextItems,
  useContextSearch,
  useCreateContextGroup,
  useUpdateContextGroup,
  useDeleteContextGroup,
  useCreateContextItem,
  useUpdateContextItem,
  useDeleteContextItem,
  useContextItem,
} from "../api/hooks";
import type { ContextItemSummary, ContextGroupSummary } from "../api/types";
import Markdown from "../components/Markdown";
import "./ContextPage.css";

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

function relativeTime(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

function sortGroups(groups: ContextGroupSummary[]): ContextGroupSummary[] {
  return [...groups].sort((a, b) => {
    // Uncategorized (id === null) always last
    if (a.id === null) return 1;
    if (b.id === null) return -1;
    // Newest updated_at first
    const aTime = a.updated_at ? new Date(a.updated_at).getTime() : 0;
    const bTime = b.updated_at ? new Date(b.updated_at).getTime() : 0;
    return bTime - aTime;
  });
}

// ── ItemDetail sub-component ──────────────────────────────────────────────

interface ItemDetailProps {
  itemId: string;
  groups: ContextGroupSummary[];
  currentGroupId: string;
}

function ItemDetail({ itemId, groups, currentGroupId }: ItemDetailProps) {
  const { data: item, isLoading } = useContextItem(itemId);
  const updateItem = useUpdateContextItem();
  const deleteItem = useDeleteContextItem();

  if (isLoading) {
    return (
      <div className="spinner" role="status" aria-busy="true">
        Loading…
      </div>
    );
  }

  if (!item) {
    return <p className="muted-text">Could not load item.</p>;
  }

  const handleMove = (newGroupId: string) => {
    const groupId = newGroupId === "uncategorized" ? null : newGroupId;
    updateItem.mutate({ id: itemId, group_id: groupId });
  };

  const handleDelete = () => {
    if (window.confirm("Delete this context item?")) {
      deleteItem.mutate(itemId);
    }
  };

  return (
    <div>
      <Markdown>{item.content}</Markdown>
      <div className="context-page-item-actions">
        <label>
          Move to:{" "}
          <select
            value={currentGroupId}
            onChange={(e) => handleMove(e.target.value)}
          >
            {groups
              .filter((g) => g.id !== null || g.item_count > 0)
              .map((g) => (
                <option
                  key={g.id ?? "uncategorized"}
                  value={g.id ?? "uncategorized"}
                >
                  {g.name}
                </option>
              ))}
          </select>
        </label>
        <button
          className="context-page-btn-danger"
          onClick={handleDelete}
          disabled={deleteItem.isPending}
        >
          Delete
        </button>
      </div>
    </div>
  );
}

// ── Main ContextPage ──────────────────────────────────────────────────────

export default function ContextPage() {
  // UI state
  const [selectedGroupId, setSelectedGroupId] = useState<string | undefined>();
  const [searchQuery, setSearchQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [expandedItemId, setExpandedItemId] = useState<string | undefined>();
  const [showNewGroupForm, setShowNewGroupForm] = useState(false);
  const [newGroupName, setNewGroupName] = useState("");
  const [newGroupDesc, setNewGroupDesc] = useState("");
  const [editingGroup, setEditingGroup] = useState(false);
  const [editGroupName, setEditGroupName] = useState("");
  const [editGroupDesc, setEditGroupDesc] = useState("");
  const [showAddItemForm, setShowAddItemForm] = useState(false);
  const [addItemKind, setAddItemKind] = useState("text");
  const [addItemLabel, setAddItemLabel] = useState("");
  const [addItemContent, setAddItemContent] = useState("");

  // Debounce search query
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(searchQuery), 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  const isSearching = debouncedQuery.length > 0;
  const isUncategorized = selectedGroupId === "uncategorized";
  const realGroupId =
    selectedGroupId && !isUncategorized ? selectedGroupId : undefined;

  // Data hooks
  const { data: groups, isLoading, error } = useContextGroups();
  const { data: groupDetail } = useContextGroup(realGroupId);
  const { data: uncategorizedItems } = useContextItems(
    isUncategorized ? { group_id: null } : null,
  );
  const { data: searchResults } = useContextSearch({ q: debouncedQuery });

  // Build a unified "active group detail" view
  const activeGroupDetail = isUncategorized
    ? {
        id: "uncategorized",
        name: "Uncategorized",
        description: null as string | null,
        items: uncategorizedItems ?? [],
        created_at: "",
        updated_at: "",
      }
    : groupDetail;

  // Mutation hooks
  const createGroup = useCreateContextGroup();
  const updateGroup = useUpdateContextGroup(realGroupId ?? "");
  const deleteGroup = useDeleteContextGroup();
  const createItem = useCreateContextItem();

  // Loading state
  if (isLoading) {
    return (
      <div className="page-center" role="status" aria-busy="true">
        <div className="spinner" aria-label="Loading context">
          Loading…
        </div>
      </div>
    );
  }

  // Error state
  if (error) {
    return (
      <div className="page-center">
        <p className="error-text">
          Failed to load context groups: {error.message}
        </p>
      </div>
    );
  }

  // Empty state: no groups at all
  if (!groups || groups.length === 0) {
    return (
      <div className="context-page-empty">
        <span className="context-page-empty-title">No context groups yet</span>
        <p className="context-page-empty-message">
          Create your first group to start organizing context items for your
          agent.
        </p>
        {showNewGroupForm ? (
          <div className="context-page-new-group-form">
            <input
              placeholder="Group name"
              value={newGroupName}
              onChange={(e) => setNewGroupName(e.target.value)}
            />
            <input
              placeholder="Description (optional)"
              value={newGroupDesc}
              onChange={(e) => setNewGroupDesc(e.target.value)}
            />
            <div className="context-page-new-group-actions">
              <button
                onClick={() => {
                  setShowNewGroupForm(false);
                  setNewGroupName("");
                  setNewGroupDesc("");
                }}
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  createGroup.mutate(
                    {
                      name: newGroupName.trim(),
                      description: newGroupDesc.trim() || undefined,
                    },
                    {
                      onSuccess: () => {
                        setShowNewGroupForm(false);
                        setNewGroupName("");
                        setNewGroupDesc("");
                      },
                    },
                  );
                }}
                disabled={!newGroupName.trim() || createGroup.isPending}
              >
                Create
              </button>
            </div>
          </div>
        ) : (
          <button
            className="context-page-add-group-btn"
            onClick={() => setShowNewGroupForm(true)}
          >
            + New Group
          </button>
        )}
      </div>
    );
  }

  // Sort and filter groups
  const sortedGroups = sortGroups(groups).filter(
    (g) => g.id !== null || g.item_count > 0,
  );

  const filteredGroups = isSearching
    ? sortedGroups.filter((g) =>
        g.name.toLowerCase().includes(debouncedQuery.toLowerCase()),
      )
    : sortedGroups;

  // Handlers
  const handleCreateGroup = () => {
    createGroup.mutate(
      {
        name: newGroupName.trim(),
        description: newGroupDesc.trim() || undefined,
      },
      {
        onSuccess: () => {
          setShowNewGroupForm(false);
          setNewGroupName("");
          setNewGroupDesc("");
        },
      },
    );
  };

  const handleStartEditing = () => {
    if (activeGroupDetail) {
      setEditGroupName(activeGroupDetail.name);
      setEditGroupDesc(activeGroupDetail.description ?? "");
      setEditingGroup(true);
    }
  };

  const handleSaveGroup = () => {
    updateGroup.mutate(
      {
        name: editGroupName.trim(),
        description: editGroupDesc.trim() || undefined,
      },
      {
        onSuccess: () => {
          setEditingGroup(false);
        },
      },
    );
  };

  const handleDeleteGroup = () => {
    if (!selectedGroupId || selectedGroupId === "uncategorized") return;
    if (window.confirm("Delete this group? Items will become uncategorized.")) {
      deleteGroup.mutate(selectedGroupId, {
        onSuccess: () => {
          setSelectedGroupId(undefined);
          setEditingGroup(false);
        },
      });
    }
  };

  const handleSubmitAddItem = () => {
    createItem.mutate(
      {
        kind: addItemKind,
        label: addItemLabel.trim(),
        content: addItemContent.trim(),
        group_id: realGroupId,
      },
      {
        onSuccess: () => {
          setShowAddItemForm(false);
          setAddItemKind("text");
          setAddItemLabel("");
          setAddItemContent("");
        },
      },
    );
  };

  const handleCancelAddItem = () => {
    setShowAddItemForm(false);
    setAddItemKind("text");
    setAddItemLabel("");
    setAddItemContent("");
  };

  return (
    <div className="context-page">
      {/* Left panel */}
      <aside className="context-page-sidebar">
        <div className="context-page-search">
          <input
            type="text"
            placeholder="Search context..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>
        <div className="context-page-group-list">
          {filteredGroups.map((group) => {
            const groupKey = group.id ?? "uncategorized";
            const isActive = selectedGroupId === groupKey;
            return (
              <div
                key={groupKey}
                className={`context-page-group-item${isActive ? " active" : ""}`}
                onClick={() => {
                  setSelectedGroupId(groupKey);
                  setExpandedItemId(undefined);
                  setEditingGroup(false);
                  setShowAddItemForm(false);
                }}
              >
                <span className="context-page-group-name">{group.name}</span>
                <span className="context-page-group-badge">
                  {group.item_count}
                </span>
              </div>
            );
          })}
        </div>
        {/* New group form or button */}
        {showNewGroupForm ? (
          <div className="context-page-new-group-form">
            <input
              placeholder="Group name"
              value={newGroupName}
              onChange={(e) => setNewGroupName(e.target.value)}
            />
            <input
              placeholder="Description (optional)"
              value={newGroupDesc}
              onChange={(e) => setNewGroupDesc(e.target.value)}
            />
            <div className="context-page-new-group-actions">
              <button
                onClick={() => {
                  setShowNewGroupForm(false);
                  setNewGroupName("");
                  setNewGroupDesc("");
                }}
              >
                Cancel
              </button>
              <button
                onClick={handleCreateGroup}
                disabled={!newGroupName.trim() || createGroup.isPending}
              >
                Create
              </button>
            </div>
          </div>
        ) : (
          <button
            className="context-page-add-group-btn"
            onClick={() => setShowNewGroupForm(true)}
          >
            + New Group
          </button>
        )}
      </aside>

      {/* Right panel */}
      <section className="context-page-detail">
        {isSearching ? (
          // Search results view
          <div className="context-page-search-results">
            <h2>Search Results</h2>
            {searchResults?.results.map((result) => (
              <div key={result.id} className="context-page-search-item">
                <span className="context-page-item-icon">
                  {KIND_ICONS[result.kind] ?? "\u{1F4CE}"}
                </span>
                <div className="context-page-search-item-info">
                  <span className="context-page-item-label">
                    {result.label}
                  </span>
                  <span className="context-page-item-meta">
                    {result.kind} · {formatSize(result.content_length)} ·{" "}
                    {relativeTime(result.created_at)}
                    {result.group_name && ` · ${result.group_name}`}
                  </span>
                  <p className="context-page-snippet">{result.snippet}</p>
                </div>
              </div>
            ))}
            {searchResults && searchResults.results.length === 0 && (
              <p className="muted-text">No results found.</p>
            )}
          </div>
        ) : !selectedGroupId ? (
          // No group selected
          <div className="context-page-empty-detail">
            <p className="muted-text">
              Select a group to view its context items.
            </p>
          </div>
        ) : (
          // Group detail view
          <div className="context-page-group-detail">
            {/* Header */}
            <div className="context-page-group-header">
              {editingGroup ? (
                <div className="context-page-group-edit">
                  <input
                    value={editGroupName}
                    onChange={(e) => setEditGroupName(e.target.value)}
                    placeholder="Group name"
                  />
                  <input
                    value={editGroupDesc}
                    onChange={(e) => setEditGroupDesc(e.target.value)}
                    placeholder="Description (optional)"
                  />
                  <div className="context-page-group-edit-actions">
                    <button onClick={() => setEditingGroup(false)}>
                      Cancel
                    </button>
                    <button
                      onClick={handleSaveGroup}
                      disabled={!editGroupName.trim() || updateGroup.isPending}
                    >
                      Save
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  <div className="context-page-group-title">
                    <h2>{activeGroupDetail?.name ?? "Loading\u2026"}</h2>
                    {activeGroupDetail?.description && (
                      <p>{activeGroupDetail.description}</p>
                    )}
                  </div>
                  <div className="context-page-group-actions">
                    <button onClick={() => setShowAddItemForm(true)}>
                      + Add Item
                    </button>
                    {selectedGroupId !== "uncategorized" && (
                      <>
                        <button onClick={handleStartEditing}>Edit</button>
                        <button
                          onClick={handleDeleteGroup}
                          className="context-page-btn-danger"
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </div>
                </>
              )}
            </div>

            {/* Add item form */}
            {showAddItemForm && (
              <div className="context-page-add-item-form">
                <input
                  placeholder="Label"
                  value={addItemLabel}
                  onChange={(e) => setAddItemLabel(e.target.value)}
                />
                <select
                  value={addItemKind}
                  onChange={(e) => setAddItemKind(e.target.value)}
                >
                  {KIND_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <textarea
                  placeholder="Content..."
                  value={addItemContent}
                  onChange={(e) => setAddItemContent(e.target.value)}
                />
                <div className="context-page-add-item-actions">
                  <button onClick={handleCancelAddItem}>Cancel</button>
                  <button
                    onClick={handleSubmitAddItem}
                    disabled={
                      !addItemLabel.trim() ||
                      !addItemContent.trim() ||
                      createItem.isPending
                    }
                  >
                    Add
                  </button>
                </div>
              </div>
            )}

            {/* Item list */}
            <div className="context-page-items">
              {activeGroupDetail?.items.map((item: ContextItemSummary) => (
                <div key={item.id} className="context-page-item">
                  <div
                    className="context-page-item-row"
                    onClick={() =>
                      setExpandedItemId(
                        expandedItemId === item.id ? undefined : item.id,
                      )
                    }
                  >
                    <span className="context-page-item-icon">
                      {KIND_ICONS[item.kind] ?? "\u{1F4CE}"}
                    </span>
                    <span className="context-page-item-label">
                      {item.label}
                    </span>
                    <span className="context-page-item-meta">
                      {item.kind} · {formatSize(item.content_length)} ·{" "}
                      {relativeTime(item.created_at)}
                    </span>
                    <span className="context-page-item-chevron">
                      {expandedItemId === item.id ? "▲" : "▼"}
                    </span>
                  </div>
                  {expandedItemId === item.id && (
                    <div className="context-page-item-expanded">
                      <ItemDetail
                        itemId={item.id}
                        groups={sortedGroups}
                        currentGroupId={selectedGroupId}
                      />
                    </div>
                  )}
                </div>
              ))}
              {activeGroupDetail && activeGroupDetail.items.length === 0 && (
                <p className="muted-text">No items in this group.</p>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
