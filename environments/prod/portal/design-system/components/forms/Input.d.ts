import React from 'react';

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  /** 'password' renders a reveal toggle; 'search' pairs with leadingIcon. */
  type?: string;
  /** Monospace value (logins, keys, hosts). */
  mono?: boolean;
  /** Red error state. */
  invalid?: boolean;
  /** Icon node rendered inside the left edge (search fields). */
  leadingIcon?: React.ReactNode;
}

export function Input(props: InputProps): JSX.Element;
