import { useStatus } from "../api/hooks";
import "./DashboardPage.css";

function formatUptime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  return `${h}h ${m}m ${s}s`;
}

export default function DashboardPage() {
  const { data: status, isLoading, error } = useStatus();

  if (isLoading) {
    return (
      <div className="page-center" role="status" aria-busy="true">
        <div className="spinner" aria-label="Loading status">
          Loading…
        </div>
      </div>
    );
  }

  if (error || !status) {
    return (
      <div className="page-center">
        <p className="error-text">
          Failed to load status: {error?.message ?? "Unknown error"}
        </p>
      </div>
    );
  }

  return (
    <div className="dashboard">
      <h1 className="dashboard-title">Dashboard</h1>

      <div className="dashboard-cards">
        <div className="dashboard-card">
          <span className="card-label">System Status</span>
          <span
            className={`status-tag status-tag--${status.status === "ok" ? "success" : "error"}`}
          >
            {status.status.toUpperCase()}
          </span>
        </div>

        <div className="dashboard-card">
          <span className="card-label">Uptime</span>
          <span className="card-value">
            {formatUptime(status.uptime_seconds)}
          </span>
        </div>

        <div className="dashboard-card">
          <span className="card-label">Model</span>
          <span className="card-value">{status.model}</span>
        </div>

        <div className="dashboard-card">
          <span className="card-label">Active Threads</span>
          <span className="card-value">{status.thread_count}</span>
        </div>

        <div className="dashboard-card">
          <span className="card-label">Slack</span>
          <div className="dashboard-card-row">
            <span
              className={`status-tag status-tag--${status.slack_connected ? "success" : "error"}`}
            >
              {status.slack_connected ? "Connected" : "Disconnected"}
            </span>
            {status.channel_enabled && (
              <span className="status-tag status-tag--info">
                Channel Enabled
              </span>
            )}
          </div>
        </div>
      </div>

      <hr className="dashboard-divider" />

      <h2 className="section-title">MCP Servers</h2>
      <div className="dashboard-mcp-list">
        {status.mcp_servers.length === 0 ? (
          <p className="muted-text">No MCP servers configured.</p>
        ) : (
          status.mcp_servers.map((server) => (
            <div key={server.name} className="dashboard-mcp-item">
              <div className="dashboard-mcp-info">
                <span className="mcp-name">{server.name}</span>
                <span className="mcp-tools">
                  {server.tool_count} tool{server.tool_count !== 1 ? "s" : ""}
                </span>
              </div>
              <span
                className={`status-tag status-tag--${server.connected ? "success" : "error"}`}
              >
                {server.connected ? "Connected" : "Disconnected"}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
