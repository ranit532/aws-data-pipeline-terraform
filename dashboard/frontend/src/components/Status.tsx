/** Status is never colour alone: every badge carries an icon and a label. */
const KIND: Record<string, { cls: string; icon: string; label?: string }> = {
  SUCCEEDED: { cls: "good", icon: "✓", label: "Succeeded" },
  accepted: { cls: "good", icon: "✓", label: "Accepted" },
  RUNNING: { cls: "info", icon: "◌", label: "Running" },
  queued: { cls: "info", icon: "◌", label: "Queued" },
  FAILED: { cls: "critical", icon: "✕", label: "Failed" },
  rejected: { cls: "critical", icon: "✕", label: "Rejected" },
  TIMED_OUT: { cls: "critical", icon: "✕", label: "Timed out" },
  ABORTED: { cls: "warning", icon: "!", label: "Aborted" },
};

export function Status({ value }: { value: string }) {
  const k = KIND[value] ?? { cls: "info", icon: "•" };
  return (
    <span className={`status ${k.cls}`}>
      <span aria-hidden="true">{k.icon}</span> {k.label ?? value}
    </span>
  );
}
