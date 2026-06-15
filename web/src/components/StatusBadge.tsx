interface StatusBadgeProps {
  status: string;
}

const labelMap: Record<string, string> = {
  pending: "Pending",
  running: "Running",
  at_gate: "At Gate",
  completed: "Completed",
};

export default function StatusBadge({ status }: StatusBadgeProps) {
  const label = labelMap[status] ?? status;
  return (
    <span
      className={`status-badge status-badge--${status}`}
      data-status={status}
    >
      {label}
    </span>
  );
}
