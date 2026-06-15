import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { render } from '../test/test-utils';
import ThreadServersPanel from './ThreadServersPanel';

function mockServersResponse(servers = [
  { name: 'atlassian', connected: true, tool_count: 12 },
  { name: 'github', connected: true, tool_count: 5 },
  { name: 'slack', connected: false, tool_count: 0 },
]) {
  return new Response(JSON.stringify({ servers }), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ThreadServersPanel', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders all available servers with checkboxes', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse());

    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: [] }}
        onUpdate={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('atlassian')).toBeInTheDocument();
    });
    expect(screen.getByText('github')).toBeInTheDocument();
    expect(screen.getByText('slack')).toBeInTheDocument();

    const checkboxes = screen.getAllByRole('checkbox');
    expect(checkboxes).toHaveLength(3);
  });

  it('shows attached servers as checked', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse());

    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: ['atlassian'] }}
        onUpdate={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('atlassian')).toBeInTheDocument();
    });

    const checkboxes = screen.getAllByRole('checkbox');
    const atlassianCheckbox = checkboxes[0];
    expect(atlassianCheckbox).toBeChecked();

    const githubCheckbox = checkboxes[1];
    expect(githubCheckbox).not.toBeChecked();
  });

  it('calls onUpdate with added server when unchecked server is toggled', async () => {
    const onUpdate = vi.fn();
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse());

    const user = userEvent.setup();
    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: ['atlassian'] }}
        onUpdate={onUpdate}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('github')).toBeInTheDocument();
    });

    const checkboxes = screen.getAllByRole('checkbox');
    await user.click(checkboxes[1]); // toggle github on

    expect(onUpdate).toHaveBeenCalledWith(
      expect.arrayContaining(['atlassian', 'github'])
    );
  });

  it('calls onUpdate with removed server when checked server is toggled', async () => {
    const onUpdate = vi.fn();
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse());

    const user = userEvent.setup();
    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: ['atlassian', 'github'] }}
        onUpdate={onUpdate}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('atlassian')).toBeInTheDocument();
    });

    const checkboxes = screen.getAllByRole('checkbox');
    await user.click(checkboxes[0]); // toggle atlassian off

    expect(onUpdate).toHaveBeenCalledWith(['github']);
  });

  it('disables checkbox for disconnected servers', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse());

    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: [] }}
        onUpdate={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('slack')).toBeInTheDocument();
    });

    const checkboxes = screen.getAllByRole('checkbox');
    const slackCheckbox = checkboxes[2]; // slack is disconnected
    expect(slackCheckbox).toBeDisabled();
  });

  it('disables all checkboxes when isPending is true', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse());

    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: [] }}
        onUpdate={vi.fn()}
        isPending={true}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('atlassian')).toBeInTheDocument();
    });

    const checkboxes = screen.getAllByRole('checkbox');
    checkboxes.forEach((cb) => expect(cb).toBeDisabled());
  });

  it('shows tool count for each server', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse());

    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: [] }}
        onUpdate={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('12 tools')).toBeInTheDocument();
    });
    expect(screen.getByText('5 tools')).toBeInTheDocument();
    expect(screen.getByText('0 tools')).toBeInTheDocument();
  });

  it('shows empty state when no servers are configured', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockServersResponse([]));

    render(
      <ThreadServersPanel
        threadServers={{ thread_id: 't1', servers: [] }}
        onUpdate={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/no mcp servers/i)).toBeInTheDocument();
    });
  });
});
