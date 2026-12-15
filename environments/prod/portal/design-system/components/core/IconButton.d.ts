import React from 'react';

export interface IconButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  size?: 'sm' | 'md';
  /** 'danger' tints the icon red on hover; 'default' is neutral. */
  variant?: 'default' | 'danger';
  /** Adds a card surface + border (use outside table rows). */
  bordered?: boolean;
  /** Accessible label / tooltip — required since there is no visible text. */
  label: string;
  disabled?: boolean;
  children?: React.ReactNode;
}

export function IconButton(props: IconButtonProps): JSX.Element;
