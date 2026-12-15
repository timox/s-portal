import React from 'react';

export type DotStatus = 'success' | 'danger' | 'warning' | 'neutral' | 'accent';

export interface StatusDotProps extends React.HTMLAttributes<HTMLSpanElement> {
  /** success = valide · danger = expiré · neutral = absent · warning = à renouveler. */
  status?: DotStatus;
  size?: 'sm' | 'lg';
  /** Soft halo ring around the dot for extra emphasis. */
  ring?: boolean;
  /** Optional text label after the dot. */
  label?: React.ReactNode;
}

export function StatusDot(props: StatusDotProps): JSX.Element;
