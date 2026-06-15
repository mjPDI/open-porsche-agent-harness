import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useThreads, useCreateThread, useDeleteThread } from "../api/hooks";
import type { ThreadInfo } from "../api/types";
import "./ThreadListPage.css";

function truncateId(id: string): string {
  return id.length > 12 ? `${id.slice(0, 12)}…` : id;
}

function getActiveSkill(thread: ThreadInfo): string | null {
  if (!thread.metadata) return null;
  const skill = thread.metadata.skill;
  return typeof skill === "string" ? skill : null;
}

function timeAgo(isoDate: string): string {
  const diff = Date.now() - new Date(isoDate).getTime();
  const seconds = Math.floor(diff / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

export default function ThreadListPage() {
  const navigate = useNavigate();
  const { data: threads, isLoading, error } = useThreads();
  const createThread = useCreateThread();
  const deleteThread = useDeleteThread();
  const [newMessage, setNewMessage] = useState("");
  const [showCreate, setShowCreate] = useState(false);

  const handleCreate = () => {
    const content = newMessage.trim();
    if (!content) return;
    createThread.mutate(
      { content },
      {
        onSuccess: (data) => {
          setNewMessage("");
          setShowCreate(false);
          navigate(`/threads/${data.thread_id}`);
        },
      },
    );
  };

  const handleDelete = (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    if (confirm("Delete this thread?")) {
      deleteThread.mutate(id);
    }
  };

  if (isLoading) {
    return (
      <div className="page-center" role="status" aria-busy="true">
        <div className="spinner" aria-label="Loading threads">
          Loading…
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page-center">
        <p className="error-text">Failed to load threads: {error.message}</p>
      </div>
    );
  }

  return (
    <div className="thread-list-page">
      <div className="thread-list-header">
        <h1 className="page-title">Threads</h1>
        <button
          className="btn btn-primary"
          onClick={() => setShowCreate(!showCreate)}
        >
          {showCreate ? "Cancel" : "New Thread"}
        </button>
      </div>

      {showCreate && (
        <div className="thread-create-form">
          <label className="text-field-wrapper">
            <span className="text-field-label">Initial message</span>
            <input
              type="text"
              className="text-field-input"
              value={newMessage}
              onChange={(e) => setNewMessage(e.target.value)}
              placeholder="Type a message to start a new thread…"
              onKeyDown={(e) => {
                if (e.key === "Enter") handleCreate();
              }}
            />
          </label>
          <button
            className="btn btn-primary"
            onClick={handleCreate}
            disabled={!newMessage.trim() || createThread.isPending}
          >
            {createThread.isPending ? "Creating…" : "Create"}
          </button>
        </div>
      )}

      {!threads || threads.length === 0 ? (
        <div className="thread-list-empty">
          <p className="muted-text">
            No threads yet. Create one to get started.
          </p>
        </div>
      ) : (
        <div className="thread-table-wrapper">
          <table className="thread-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Channel</th>
                <th>Messages</th>
                <th>Skill</th>
                <th>Created</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {threads.map((thread) => (
                <tr
                  key={thread.id}
                  className="thread-row"
                  onClick={() => navigate(`/threads/${thread.id}`)}
                >
                  <td>
                    <code title={thread.id}>{truncateId(thread.id)}</code>
                  </td>
                  <td>{thread.channel_type}</td>
                  <td>{thread.message_count}</td>
                  <td>
                    {getActiveSkill(thread) ? (
                      <span className="status-tag status-tag--info">
                        {getActiveSkill(thread)}
                      </span>
                    ) : (
                      <span className="muted-text">—</span>
                    )}
                  </td>
                  <td>{timeAgo(thread.created_at)}</td>
                  <td>
                    <button
                      className="btn btn-icon"
                      onClick={(e) => handleDelete(e, thread.id)}
                      aria-label="Delete thread"
                    >
                      🗑
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
