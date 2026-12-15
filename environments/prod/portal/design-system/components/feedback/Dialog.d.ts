import React from 'react';

/**
 * @startingPoint section="Feedback" subtitle="Centered modal with header / body / footer" viewport="700x420"
 */
export interface DialogProps {
  /** Controls mount. Default true. */
  open?: boolean;
  title: React.ReactNode;
  /** Called by ✕ and overlay click. Omit to make non-dismissible. */
  onClose?: () => void;
  /** Footer node — typically Cancel + confirm Buttons. */
  footer?: React.ReactNode;
  /** Override max width (default 480px). */
  width?: number | string;
  className?: string;
  children?: React.ReactNode;
}

export function Dialog(props: DialogProps): JSX.Element;
