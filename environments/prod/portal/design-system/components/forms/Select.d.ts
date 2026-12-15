import React from 'react';

export interface SelectOption { value: string; label: string; }

export interface SelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  /** Convenience: pass options instead of <option> children. */
  options?: SelectOption[];
  invalid?: boolean;
}

export function Select(props: SelectProps): JSX.Element;
