import React from 'react';

export interface FieldProps {
  label?: React.ReactNode;
  htmlFor?: string;
  required?: boolean;
  /** Help text shown under the control. */
  hint?: React.ReactNode;
  /** Error message — replaces hint and turns red. */
  error?: React.ReactNode;
  className?: string;
  children?: React.ReactNode;
}

export function Field(props: FieldProps): JSX.Element;
