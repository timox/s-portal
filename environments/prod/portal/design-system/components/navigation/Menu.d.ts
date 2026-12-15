import React from 'react';

export interface MenuItem {
  label?: React.ReactNode;
  icon?: React.ReactNode;
  /** Red destructive styling. */
  danger?: boolean;
  onClick?: () => void;
  /** Renders a divider instead of an item. */
  separator?: boolean;
}

export interface MenuProps {
  /** The clickable trigger (usually an IconButton with ⋮). */
  trigger: React.ReactNode;
  items: MenuItem[];
  align?: 'left' | 'right';
  className?: string;
}

export function Menu(props: MenuProps): JSX.Element;
