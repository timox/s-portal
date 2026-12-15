import React from 'react';

/**
 * @startingPoint section="Core" subtitle="Surface for app / service / summary cards" viewport="700x200"
 */
export interface CardProps extends React.HTMLAttributes<HTMLElement> {
  /** Adds hover lift + pointer + focus ring (app/service cards). */
  interactive?: boolean;
  /** Removes the shadow (use inside already-elevated containers). */
  flat?: boolean;
  /** Default 16px padding; set false for tables/custom layouts. */
  padded?: boolean;
  as?: keyof JSX.IntrinsicElements;
  children?: React.ReactNode;
}

export function Card(props: CardProps): JSX.Element;
