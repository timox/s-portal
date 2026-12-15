import React from 'react';

export type BadgeTone = 'neutral' | 'accent' | 'success' | 'danger' | 'warning';

/**
 * @startingPoint section="Core" subtitle="Status / protocol / meta badge system" viewport="700x160"
 */
export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  /** Semantic color. One tone per intent. */
  tone?: BadgeTone;
  /** Filled style — use for protocol chips (RDP/SSH/VNC) and strong emphasis. */
  solid?: boolean;
  /** Fully-rounded pill shape (status pastilles). Default is 4px radius. */
  pill?: boolean;
  /** Monospace label — use for protocols, codes, sizes. */
  mono?: boolean;
  icon?: React.ReactNode;
  children?: React.ReactNode;
}

export function Badge(props: BadgeProps): JSX.Element;
