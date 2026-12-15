import React from 'react';

export interface TabItem {
  id: string;
  label: React.ReactNode;
  icon?: React.ReactNode;
  /** Optional count pill (e.g. number of rows in the tab). */
  count?: number;
}

/**
 * @startingPoint section="Navigation" subtitle="Underline tab bar with counts" viewport="700x120"
 */
export interface TabsProps {
  items: TabItem[];
  /** Currently active tab id. */
  active: string;
  onChange?: (id: string) => void;
  className?: string;
}

export function Tabs(props: TabsProps): JSX.Element;
