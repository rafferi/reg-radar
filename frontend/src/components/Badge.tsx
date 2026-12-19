interface BadgeProps {
  variant: 'success' | 'warning' | 'error' | 'neutral' | 'info';
  label: string;
  dot?: boolean;
}

export default function Badge({ variant, label, dot = true }: BadgeProps) {
  return (
    <span className={`badge badge-${variant}`}>
      {dot && <span className="badge-dot" />}
      {label}
    </span>
  );
}