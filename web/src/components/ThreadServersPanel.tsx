import { useMCPServers } from '../api/hooks';
import type { ThreadServersResponse } from '../api/types';
import './ThreadServersPanel.css';

interface ThreadServersPanelProps {
  threadServers: ThreadServersResponse;
  onUpdate: (servers: string[]) => void;
  isPending?: boolean;
}

export default function ThreadServersPanel({
  threadServers,
  onUpdate,
  isPending = false,
}: ThreadServersPanelProps) {
  const { data: allServers, isLoading } = useMCPServers();
  const attached = new Set(threadServers.servers);

  const handleToggle = (serverName: string) => {
    const next = new Set(attached);
    if (next.has(serverName)) {
      next.delete(serverName);
    } else {
      next.add(serverName);
    }
    onUpdate(Array.from(next));
  };

  if (isLoading) {
    return (
      <div className="servers-panel">
        <h3 className="servers-panel-title">MCP Servers</h3>
        <p className="muted-text">Loading servers…</p>
      </div>
    );
  }

  if (!allServers || allServers.length === 0) {
    return (
      <div className="servers-panel">
        <h3 className="servers-panel-title">MCP Servers</h3>
        <p className="muted-text">No MCP servers configured.</p>
      </div>
    );
  }

  return (
    <div className="servers-panel">
      <h3 className="servers-panel-title">MCP Servers</h3>
      <p className="servers-panel-hint">
        Toggle servers to make their tools available in this thread.
      </p>
      <ul className="servers-list">
        {allServers.map((server) => {
          const isAttached = attached.has(server.name);
          return (
            <li key={server.name} className="server-item">
              <label className={`server-label${isPending ? ' server-label--disabled' : ''}`}>
                <input
                  type="checkbox"
                  checked={isAttached}
                  onChange={() => handleToggle(server.name)}
                  disabled={isPending || !server.connected}
                  className="server-checkbox"
                />
                <span className="server-info">
                  <span className="server-name">{server.name}</span>
                  <span className="server-meta">
                    {server.tool_count} tool{server.tool_count !== 1 ? 's' : ''}
                  </span>
                </span>
                <span className={`server-status server-status--${server.connected ? 'connected' : 'disconnected'}`}>
                  {server.connected ? '●' : '○'}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
