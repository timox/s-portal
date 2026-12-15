import React from 'react';

export type BannerTone = 'info' | 'success' | 'warning' | 'error';

export interface BannerProps {
  tone?: BannerTone;
  title?: React.ReactNode;
  /** Override the default tone icon, or pass null to hide. */
  icon?: React.ReactNode;
  /** Renders a dismiss ✕ when provided. */
  onClose?: () => void;
  className?: string;
  children?: React.ReactNode;
}

export function Banner(props: BannerProps): JSX.Element;
