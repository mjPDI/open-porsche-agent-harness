import { useState } from 'react';
import {
  PHeading,
  PText,
  PTag,
  PSpinner,
  PDivider,
  PButtonPure,
} from '@porsche-design-system/components-react';
import { useMCPServers, useMCPTools } from '../api/hooks';
import './MCPPage.css';

export default function MCPPage() {
  const { data: servers, isLoading, error } = useMCPServers();
  const [expandedServer, setExpandedServer] = useState<string | undefined>();
  const { data: tools, isLoading: toolsLoading } = useMCPTools(expandedServer);

  if (isLoading) {
    return (
      <div className="page-center">
        <PSpinner size="medium" aria-label="Loading MCP servers" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="page-center">
        <PText color="notification-error">
          Failed to load MCP servers: {error.message}
        </PText>
      </div>
    );
  }

  return (
    <div className="mcp-page">
      <PHeading tag="h1" size="large">
        MCP Inspector
      </PHeading>

      {!servers || servers.length === 0 ? (
        <PText color="contrast-medium">No MCP servers configured.</PText>
      ) : (
        <div className="mcp-list">
          {servers.map((server) => {
            const isExpanded = expandedServer === server.name;
            return (
              <div key={server.name} className="mcp-card">
                <div
                  className="mcp-card-header"
                  onClick={() =>
                    setExpandedServer(isExpanded ? undefined : server.name)
                  }
                >
                  <div className="mcp-card-info">
                    <PText weight="bold">{server.name}</PText>
                    <PText size="x-small" color="contrast-medium">
                      {server.tool_count} tool{server.tool_count !== 1 ? 's' : ''}
                    </PText>
                  </div>
                  <div className="mcp-card-badges">
                    <PTag
                      color={
                        server.connected
                          ? 'notification-success-soft'
                          : 'notification-error-soft'
                      }
                    >
                      {server.connected ? 'Connected' : 'Disconnected'}
                    </PTag>
                    <PButtonPure
                      icon={isExpanded ? 'arrow-head-up' : 'arrow-head-down'}
                      hideLabel
                      aria-label={isExpanded ? 'Collapse' : 'Expand'}
                    >
                      Toggle
                    </PButtonPure>
                  </div>
                </div>

                {isExpanded && (
                  <div className="mcp-card-detail">
                    <PDivider />
                    {toolsLoading ? (
                      <PSpinner size="small" aria-label="Loading tools" />
                    ) : tools && tools.length > 0 ? (
                      <div className="mcp-tools-list">
                        {tools.map((tool) => (
                          <div key={tool.name} className="mcp-tool">
                            <PText size="small" weight="bold">
                              {tool.name}
                            </PText>
                            <PText size="x-small" color="contrast-medium">
                              {tool.description}
                            </PText>
                            <details className="mcp-tool-schema">
                              <summary>
                                <PText size="x-small" color="contrast-medium">
                                  Input Schema
                                </PText>
                              </summary>
                              <pre className="mcp-schema-json">
                                {JSON.stringify(tool.input_schema, null, 2)}
                              </pre>
                            </details>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <PText color="contrast-medium" size="small">
                        No tools available.
                      </PText>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
