import React from 'react';

export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost' | 'link';
export type ButtonSize = 'sm' | 'md';

/**
 * @startingPoint section="Core" subtitle="Primary / secondary / danger / ghost / link buttons" viewport="700x200"
 */
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  /** Visual intent. Use 'primary' for the single main action; 'danger' only for destructive. */
  variant?: ButtonVariant;
  /** Control height. 'sm' (28px) for dense table rows, 'md' (34px) default. */
  size?: ButtonSize;
  /** Leading icon node (e.g. a Lucide <i> or inline SVG). Sized to 1em. */
  icon?: React.ReactNode;
  /** Trailing icon node. */
  iconRight?: React.ReactNode;
  disabled?: boolean;
  children?: React.ReactNode;
}

export function Button(props: ButtonProps): JSX.Element;
